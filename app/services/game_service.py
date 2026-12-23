"""Tap-to-earn game engine service with session auth, HMAC signatures, and daily caps."""

import uuid
from datetime import timedelta
from typing import Any

from app.constants import (
    AccountStatus,
    FraudSeverity,
    NotificationType,
    TapSource,
    TransactionType,
)
from app.extensions import db
from app.models.game import DailyTapUsage, TapRecord, TapSession
from app.models.user import User, UserProfile
from app.services.fraud_service import flag_user
from app.services.ledger_service import (
    DuplicateTransactionError,
    RewardsPausedError,
    credit_user_reward,
    ensure_user_wallet,
)
from app.services.mission_service import check_and_award_achievements, update_daily_login_streak
from app.services.notification_service import create_notification
from app.services.referral_service import evaluate_referral_milestones
from app.services.settings_service import get_int
from app.utils.currency import format_php_exact
from app.utils.security import generate_hex_secret, sign_tap_batch, verify_hmac_signature
from app.utils.time_utils import ensure_utc, manila_today, next_manila_reset_utc, utcnow


class TapEngineError(Exception):
    """Raised on invalid tap sessions or submissions."""


def get_or_create_daily_usage(user_id: uuid.UUID, usage_date=None) -> DailyTapUsage:
    d = usage_date or manila_today()
    query = db.session.query(DailyTapUsage).filter_by(user_id=user_id, usage_date=d)
    if db.engine.dialect.name == "postgresql":
        query = query.with_for_update()
    usage = query.first()
    if not usage:
        usage = DailyTapUsage(user_id=user_id, usage_date=d)
        db.session.add(usage)
        db.session.flush()
    return usage


def create_tap_session(
    user: User,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> TapSession:
    """Issue a new authenticated, expiring tap session bound to the user."""
    if user.status in {AccountStatus.SUSPENDED.value, AccountStatus.CLOSED.value}:
        raise TapEngineError("Account is suspended and cannot start a tap session.")

    # Deactivate old active sessions for cleanliness
    db.session.query(TapSession).filter_by(user_id=user.id, is_active=True).update(
        {"is_active": False}
    )

    ttl = get_int("tap_session_ttl_seconds", 1800)
    session = TapSession(
        user_id=user.id,
        session_secret=generate_hex_secret(24),
        expires_at=utcnow() + timedelta(seconds=ttl),
        ip_address=ip_address,
        user_agent=(user_agent or "")[:255],
        is_active=True,
    )
    db.session.add(session)
    db.session.commit()
    return session


def get_game_state(user_id: uuid.UUID) -> dict[str, Any]:
    """Return authoritative server-side game dashboard state."""
    from app.services.bot_service import get_active_bot_for_user

    wallet = ensure_user_wallet(user_id)
    profile = db.session.query(UserProfile).filter_by(user_id=user_id).first()
    today = manila_today()
    usage = db.session.query(DailyTapUsage).filter_by(user_id=user_id, usage_date=today).first()
    daily_limit = get_int("daily_tap_limit", 10_000)
    reward_per_tap = get_int("tap_reward_units", 1)

    valid_today = usage.valid_taps if usage else 0
    manual_today = usage.manual_taps if usage else 0
    bot_today = usage.bot_taps if usage else 0
    earned_today = usage.earned_units if usage else 0
    remaining = max(0, daily_limit - valid_today)
    progress_pct = min(100.0, round((valid_today / daily_limit) * 100, 1)) if daily_limit > 0 else 0.0
    active_bot = get_active_bot_for_user(user_id)

    return {
        "wallet_available_units": wallet.available_balance_units,
        "wallet_reserved_units": wallet.reserved_balance_units,
        "lifetime_earnings_units": wallet.lifetime_earnings_units,
        "lifetime_taps": profile.lifetime_taps if profile else 0,
        "manual_taps_lifetime": profile.manual_taps if profile else 0,
        "bot_taps_lifetime": profile.bot_taps if profile else 0,
        "level": profile.level if profile else 1,
        "xp": profile.xp if profile else 0,
        "streak_days": profile.current_streak_days if profile else 0,
        "today_date": today.isoformat(),
        "today_valid_taps": valid_today,
        "today_manual_taps": manual_today,
        "today_bot_taps": bot_today,
        "daily_tap_limit": daily_limit,
        "remaining_daily_allowance": remaining,
        "today_earnings_units": earned_today,
        "reward_per_tap_units": reward_per_tap,
        "daily_progress_pct": progress_pct,
        "next_reset_utc": next_manila_reset_utc().isoformat(),
        "active_bot": {
            "id": str(active_bot.id),
            "name": active_bot.bot.name,
            "taps_per_second": active_bot.taps_per_second_snapshot,
            "is_permanent": active_bot.is_permanent,
            "expires_at": active_bot.expires_at.isoformat() if active_bot.expires_at else None,
            "total_bot_taps": active_bot.total_bot_taps,
        } if active_bot else None,
    }


def _apply_accepted_taps(
    *,
    user: User,
    accepted_taps: int,
    rejected_taps: int,
    submitted_taps: int,
    source: TapSource,
    idempotency_key: str,
    tap_session: TapSession | None = None,
    sequence_number: int = 0,
    bot_purchase_id: uuid.UUID | None = None,
    rejection_reason: str | None = None,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Persist aggregated tap batch, credit ledger atomically, evaluate referrals & achievements."""
    reward_per_tap = get_int("tap_reward_units", 1)
    usage = get_or_create_daily_usage(user.id)
    daily_limit = get_int("daily_tap_limit", 10_000)

    remaining = max(0, daily_limit - usage.valid_taps)
    actual_accepted = min(max(0, accepted_taps), remaining)
    overflow_rejected = max(0, accepted_taps - actual_accepted)
    total_rejected = rejected_taps + overflow_rejected

    if overflow_rejected > 0 and not rejection_reason:
        rejection_reason = "daily_limit_reached"

    reward_units = actual_accepted * reward_per_tap
    tx_id = None
    rewards_paused_msg = None

    if actual_accepted > 0 and reward_units > 0:
        try:
            tx = credit_user_reward(
                user_id=user.id,
                amount_units=reward_units,
                tx_type=TransactionType.TAP_REWARD,
                description=f"{source.value.title()} tap reward ({actual_accepted:,} valid taps)",
                idempotency_key=f"tap:{idempotency_key}",
                metadata={
                    "source": source.value,
                    "accepted_taps": actual_accepted,
                    "usage_date": usage.usage_date.isoformat(),
                },
                commit=False,
            )
            tx_id = tx.id
        except RewardsPausedError as exc:
            rewards_paused_msg = str(exc)
            actual_accepted = 0
            total_rejected = submitted_taps
            reward_units = 0
            rejection_reason = "rewards_paused"

    record = TapRecord(
        user_id=user.id,
        tap_session_id=tap_session.id if tap_session else None,
        transaction_id=tx_id,
        idempotency_key=idempotency_key,
        source=source.value,
        bot_purchase_id=bot_purchase_id,
        usage_date=usage.usage_date,
        sequence_number=sequence_number,
        submitted_taps=submitted_taps,
        accepted_taps=actual_accepted,
        rejected_taps=total_rejected,
        reward_per_tap_units=reward_per_tap,
        reward_units=reward_units,
        rejection_reason=rejection_reason,
        ip_address=ip_address,
    )
    db.session.add(record)

    usage.valid_taps += actual_accepted
    usage.rejected_taps += total_rejected
    usage.earned_units += reward_units
    if source == TapSource.MANUAL:
        usage.manual_taps += actual_accepted
    else:
        usage.bot_taps += actual_accepted

    profile = db.session.query(UserProfile).filter_by(user_id=user.id).first()
    if profile and actual_accepted > 0:
        old_lifetime = profile.lifetime_taps
        profile.lifetime_taps += actual_accepted
        if source == TapSource.MANUAL:
            profile.manual_taps += actual_accepted
        else:
            profile.bot_taps += actual_accepted
        # XP progression: 1 XP per 25 valid taps (rounded)
        profile.xp += max(1, actual_accepted // 25) if actual_accepted >= 25 else 0
        profile.level = max(1, 1 + (profile.xp // 500))

        # Milestone notifications
        for milestone in (1_000, 10_000, 100_000, 500_000):
            if old_lifetime < milestone <= profile.lifetime_taps:
                create_notification(
                    user_id=user.id,
                    notif_type=NotificationType.TAP_MILESTONE,
                    title=f"Tap Milestone: {milestone:,} Taps!",
                    message=f"Awesome work! You've reached {milestone:,} cumulative valid taps on TapCash.",
                    link_url="/achievements",
                )

    if tap_session:
        tap_session.last_sequence = sequence_number
        tap_session.last_batch_at = utcnow()
        tap_session.accepted_taps_total += actual_accepted
        tap_session.rejected_taps_total += total_rejected

    update_daily_login_streak(user.id)

    newly_unlocked = []
    if actual_accepted > 0:
        evaluate_referral_milestones(user.id)
        newly_unlocked = check_and_award_achievements(user.id)

    db.session.commit()

    state = get_game_state(user.id)
    return {
        "ok": True,
        "submitted_taps": submitted_taps,
        "accepted_taps": actual_accepted,
        "rejected_taps": total_rejected,
        "earned_units": reward_units,
        "earned_php": format_php_exact(reward_units),
        "rejection_reason": rejection_reason,
        "message": rewards_paused_msg,
        "newly_unlocked_achievements": [a.title for a in newly_unlocked],
        "state": state,
    }


def submit_manual_tap_batch(
    *,
    user: User,
    session_id: str,
    sequence_number: int,
    tap_count: int,
    idempotency_key: str,
    signature: str,
    ip_address: str | None = None,
) -> dict[str, Any]:
    """Validate and process an authenticated, signed manual tap batch."""
    if user.status in {AccountStatus.SUSPENDED.value, AccountStatus.CLOSED.value}:
        raise TapEngineError("Account is suspended and cannot earn rewards.")

    if not idempotency_key or len(idempotency_key) < 6:
        raise TapEngineError("A valid idempotency key is required.")

    # Duplicate check (return cleanly without double-crediting)
    existing = db.session.query(TapRecord).filter_by(idempotency_key=idempotency_key).first()
    if existing:
        return {
            "ok": True,
            "duplicate": True,
            "submitted_taps": existing.submitted_taps,
            "accepted_taps": existing.accepted_taps,
            "rejected_taps": existing.rejected_taps,
            "earned_units": existing.reward_units,
            "earned_php": format_php_exact(existing.reward_units),
            "rejection_reason": "duplicate_request",
            "state": get_game_state(user.id),
        }

    try:
        sess_uuid = uuid.UUID(str(session_id))
    except ValueError as exc:
        raise TapEngineError("Invalid tap session identifier.") from exc

    tap_session = (
        db.session.query(TapSession)
        .filter_by(id=sess_uuid, user_id=user.id, is_active=True)
        .first()
    )
    if not tap_session:
        raise TapEngineError("Tap session not found or no longer active.")

    if tap_session.is_expired:
        tap_session.is_active = False
        db.session.commit()
        raise TapEngineError("Tap session has expired. Please start a new session.")

    if sequence_number <= tap_session.last_sequence:
        raise TapEngineError("Invalid or replayed sequence number.")

    if not verify_hmac_signature(
        tap_session.session_secret,
        f"{session_id}:{sequence_number}:{tap_count}:{idempotency_key}",
        signature,
    ):
        flag_user(
            user_id=user.id,
            flag_type="invalid_tap_signature",
            details=f"Invalid HMAC signature on tap batch (session {session_id}).",
            severity=FraudSeverity.HIGH,
            score_delta=20,
            commit=True,
        )
        raise TapEngineError("Invalid request signature.")

    if tap_count <= 0:
        raise TapEngineError("Tap count must be a positive integer.")

    max_batch = get_int("max_taps_per_batch", 50)
    accepted_cap = min(tap_count, max_batch)
    rejected = max(0, tap_count - accepted_cap)
    rejection_reason = "batch_limit_exceeded" if rejected > 0 else None

    # Rate sanity check: cap burst rate vs elapsed time since previous batch
    max_tps = get_int("max_taps_per_second_manual", 20)
    if tap_session.last_batch_at:
        elapsed = max(0.5, (utcnow() - ensure_utc(tap_session.last_batch_at)).total_seconds())
        max_allowed_elapsed = int(elapsed * max_tps) + 5  # small jitter allowance
        if accepted_cap > max_allowed_elapsed:
            overflow = accepted_cap - max_allowed_elapsed
            accepted_cap = max_allowed_elapsed
            rejected += overflow
            rejection_reason = "abnormal_tap_rate"
            flag_user(
                user_id=user.id,
                flag_type="abnormal_tap_rate",
                details=f"Submitted {tap_count} taps in {elapsed:.2f}s (max allowed ~{max_allowed_elapsed}).",
                severity=FraudSeverity.MEDIUM,
                score_delta=10,
            )

    try:
        return _apply_accepted_taps(
            user=user,
            accepted_taps=accepted_cap,
            rejected_taps=rejected,
            submitted_taps=tap_count,
            source=TapSource.MANUAL,
            idempotency_key=idempotency_key,
            tap_session=tap_session,
            sequence_number=sequence_number,
            rejection_reason=rejection_reason,
            ip_address=ip_address,
        )
    except DuplicateTransactionError:
        db.session.rollback()
        return {
            "ok": True,
            "duplicate": True,
            "accepted_taps": 0,
            "rejected_taps": tap_count,
            "earned_units": 0,
            "earned_php": format_php_exact(0),
            "rejection_reason": "duplicate_request",
            "state": get_game_state(user.id),
        }


def compute_client_signature(tap_session: TapSession, sequence_number: int, tap_count: int, idempotency_key: str) -> str:
    """Helper used in tests and signed session verification."""
    return sign_tap_batch(
        tap_session.session_secret,
        str(tap_session.id),
        sequence_number,
        tap_count,
        idempotency_key,
    )
