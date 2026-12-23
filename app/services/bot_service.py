"""Official ClickerBot marketplace and authorized backend runner service.

Rules:
    - Purchasing a bot is optional.
    - Bot taps share the exact same daily tap allowance as manual taps.
    - Bot activity is tracked separately in DailyTapUsage.bot_taps and TapRecord.source='bot'.
    - Expired subscriptions automatically stop.
    - Bots NEVER interact with advertising placements or third-party sites.
"""

import uuid
from datetime import timedelta
from typing import Any

from app.constants import (
    AccountStatus,
    BotLicenseType,
    BotPurchaseStatus,
    NotificationType,
    TapSource,
)
from app.extensions import db
from app.models.bots import BotPurchase, ClickerBot
from app.models.user import User
from app.services.game_service import _apply_accepted_taps, get_or_create_daily_usage
from app.services.ledger_service import (
    InsufficientBalanceError,
    debit_user_for_bot_purchase,
)
from app.services.notification_service import create_notification
from app.services.settings_service import get_int
from app.utils.currency import format_php
from app.utils.security import generate_reference
from app.utils.time_utils import ensure_utc, utcnow


class BotError(Exception):
    """Raised on ClickerBot marketplace or activation errors."""


def ensure_default_bots() -> None:
    """Seed the four official ClickerBot tiers if missing (prices configurable by admin)."""
    defaults = [
        (
            "BOT_STARTER",
            "Bot Starter",
            "Authorized in-game auto-tapper at 1 tap per second for 30 days. Respects your daily allowance.",
            1,
            30,
            BotLicenseType.SUBSCRIPTION.value,
            150_000,   # ₱15.00
            False,
            1,
            "blue",
        ),
        (
            "BOT_PRO",
            "Bot Pro",
            "Authorized in-game auto-tapper at 3 taps per second for 30 days. Reaches daily cap 3x faster.",
            3,
            30,
            BotLicenseType.SUBSCRIPTION.value,
            350_000,   # ₱35.00
            False,
            2,
            "violet",
        ),
        (
            "BOT_ULTRA",
            "Bot Ultra",
            "Authorized in-game auto-tapper at 5 taps per second for 30 days. Maximum official speed.",
            5,
            30,
            BotLicenseType.SUBSCRIPTION.value,
            600_000,   # ₱60.00
            False,
            3,
            "gold",
        ),
        (
            "BOT_PERMANENT",
            "Permanent Bot",
            "One-time permanent license for 1 tap per second authorized backend auto-tapping.",
            1,
            None,
            BotLicenseType.PERMANENT.value,
            1_000_000, # ₱100.00
            True,
            4,
            "emerald",
        ),
    ]
    existing = {r[0] for r in db.session.query(ClickerBot.code).all()}
    added = False
    for code, name, desc, tps, days, ltype, price, perm, order, color in defaults:
        if code not in existing:
            db.session.add(
                ClickerBot(
                    code=code,
                    name=name,
                    description=desc,
                    taps_per_second=tps,
                    duration_days=days,
                    license_type=ltype,
                    price_units=price,
                    is_enabled=True,
                    is_permanent=perm,
                    sort_order=order,
                    badge_color=color,
                )
            )
            added = True
    if added:
        db.session.commit()


def expire_outdated_bots() -> int:
    """Transition expired non-permanent bot subscriptions to EXPIRED status."""
    now = utcnow()
    expired = (
        db.session.query(BotPurchase)
        .filter(
            BotPurchase.status == BotPurchaseStatus.ACTIVE.value,
            BotPurchase.is_permanent.is_(False),
            BotPurchase.expires_at.isnot(None),
            BotPurchase.expires_at <= now,
        )
        .all()
    )
    for purchase in expired:
        purchase.status = BotPurchaseStatus.EXPIRED.value
        create_notification(
            user_id=purchase.user_id,
            notif_type=NotificationType.BOT_EXPIRING,
            title=f"{purchase.bot.name} Expired",
            message="Your ClickerBot subscription has ended and automated tapping has stopped. You can still earn manually or renew anytime.",
            link_url="/bots",
        )
    if expired:
        db.session.commit()
    return len(expired)


def get_active_bot_for_user(user_id: uuid.UUID) -> BotPurchase | None:
    """Return the fastest currently active bot for the user after expiring outdated ones."""
    now = utcnow()
    purchases = (
        db.session.query(BotPurchase)
        .filter_by(user_id=user_id, status=BotPurchaseStatus.ACTIVE.value)
        .order_by(BotPurchase.taps_per_second_snapshot.desc(), BotPurchase.created_at.desc())
        .all()
    )
    active = None
    dirty = False
    for p in purchases:
        if not p.is_permanent and p.expires_at and ensure_utc(p.expires_at) <= now:
            p.status = BotPurchaseStatus.EXPIRED.value
            dirty = True
            continue
        if active is None:
            active = p
    if dirty:
        db.session.commit()
    return active


def purchase_bot(
    *,
    user: User,
    bot_id: uuid.UUID,
    idempotency_key: str | None = None,
    payment_source: str = "wallet",
    purchase_type_override: str | None = None,
) -> BotPurchase:
    """Purchase a ClickerBot using available wallet balance (atomic double-entry debit)."""
    if user.status in {AccountStatus.SUSPENDED.value, AccountStatus.CLOSED.value}:
        raise BotError("Suspended accounts cannot purchase ClickerBots.")

    bot = db.session.get(ClickerBot, bot_id)
    if not bot or not bot.is_enabled:
        raise BotError("Selected ClickerBot package is not available.")

    # Prevent duplicate permanent license purchases
    if bot.is_permanent:
        existing_perm = (
            db.session.query(BotPurchase)
            .filter_by(user_id=user.id, bot_id=bot.id, is_permanent=True, status=BotPurchaseStatus.ACTIVE.value)
            .first()
        )
        if existing_perm:
            raise BotError("You already own an active permanent license for this bot.")

    idem_key = idempotency_key or f"botbuy:{user.id}:{bot.id}:{uuid.uuid4()}"
    tx = None
    if bot.price_units > 0 and payment_source == "wallet":
        try:
            tx = debit_user_for_bot_purchase(
                user_id=user.id,
                amount_units=bot.price_units,
                description=f"ClickerBot purchase: {bot.name}",
                idempotency_key=idem_key,
                metadata={"bot_id": str(bot.id), "bot_code": bot.code},
                commit=False,
            )
        except InsufficientBalanceError as exc:
            raise BotError(
                f"Insufficient available wallet balance. {bot.name} costs {format_php(bot.price_units)}."
            ) from exc

    now = utcnow()
    expires_at = None if bot.is_permanent or not bot.duration_days else now + timedelta(days=bot.duration_days)
    ptype = purchase_type_override or bot.license_type

    purchase = BotPurchase(
        user_id=user.id,
        bot_id=bot.id,
        transaction_id=tx.id if tx else None,
        reference_no=generate_reference("BP"),
        purchase_type=ptype,
        payment_source=payment_source,
        price_paid_units=bot.price_units,
        taps_per_second_snapshot=bot.taps_per_second,
        is_permanent=bot.is_permanent,
        status=BotPurchaseStatus.ACTIVE.value,
        activated_at=now,
        expires_at=expires_at,
        last_tick_at=now,
    )
    db.session.add(purchase)

    duration_label = "Permanent" if bot.is_permanent else f"{bot.duration_days} days"
    create_notification(
        user_id=user.id,
        notif_type=NotificationType.BOT_PURCHASED,
        title=f"{bot.name} Activated!",
        message=(
            f"Your {bot.name} ({bot.taps_per_second} tap/sec, {duration_label}) is now active. "
            "It shares your daily tap allowance and never interacts with ads."
        ),
        link_url="/my-bots",
    )
    db.session.commit()
    return purchase


def toggle_bot_pause(user_id: uuid.UUID, purchase_id: uuid.UUID) -> BotPurchase:
    purchase = db.session.query(BotPurchase).filter_by(id=purchase_id, user_id=user_id).first()
    if not purchase:
        raise BotError("Bot purchase not found.")
    if purchase.status == BotPurchaseStatus.EXPIRED.value:
        raise BotError("Cannot resume an expired bot subscription.")
    if purchase.status == BotPurchaseStatus.ACTIVE.value:
        purchase.status = BotPurchaseStatus.PAUSED.value
    elif purchase.status == BotPurchaseStatus.PAUSED.value:
        if not purchase.is_permanent and purchase.expires_at and ensure_utc(purchase.expires_at) <= utcnow():
            purchase.status = BotPurchaseStatus.EXPIRED.value
            db.session.commit()
            raise BotError("This bot subscription has already expired.")
        purchase.status = BotPurchaseStatus.ACTIVE.value
        purchase.last_tick_at = utcnow()
    db.session.commit()
    return purchase


def run_bot_tick_for_user(user: User, max_elapsed_seconds: int = 300) -> dict[str, Any]:
    """Execute authorized backend ClickerBot taps based on real elapsed time.

    Strictly capped by daily tap allowance and bot speed.
    """
    active = get_active_bot_for_user(user.id)
    if not active:
        return {"ok": False, "reason": "no_active_bot", "accepted_taps": 0}

    now = utcnow()
    anchor = ensure_utc(active.last_tick_at or active.activated_at)
    elapsed = min(max_elapsed_seconds, max(0, (now - anchor).total_seconds()))
    due_taps = int(elapsed * active.taps_per_second_snapshot)
    if due_taps <= 0:
        return {"ok": True, "reason": "nothing_due", "accepted_taps": 0}

    usage = get_or_create_daily_usage(user.id)
    daily_limit = get_int("daily_tap_limit", 10_000)
    remaining = max(0, daily_limit - usage.valid_taps)
    if remaining <= 0:
        active.last_tick_at = now
        db.session.commit()
        return {"ok": True, "reason": "daily_limit_reached", "accepted_taps": 0}

    batch_taps = min(due_taps, remaining)
    active.last_tick_at = now
    idem_key = f"bot:{active.id}:{int(now.timestamp())}:{batch_taps}"
    result = _apply_accepted_taps(
        user=user,
        accepted_taps=batch_taps,
        rejected_taps=0,
        submitted_taps=batch_taps,
        source=TapSource.BOT,
        idempotency_key=idem_key,
        bot_purchase_id=active.id,
    )
    active.total_bot_taps += result["accepted_taps"]
    active.total_bot_earned_units += result["earned_units"]
    db.session.commit()
    return result
