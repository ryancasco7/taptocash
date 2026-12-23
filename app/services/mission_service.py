"""Missions (with budget caps) and badge-based Achievements service."""

import uuid
from datetime import timedelta

from sqlalchemy import func

from app.constants import NotificationType, TransactionType, WithdrawalStatus
from app.extensions import db
from app.models.engagement import Achievement, Mission, UserAchievement, UserMission
from app.models.game import DailyTapUsage
from app.models.referrals import Referral
from app.models.user import UserProfile
from app.models.withdrawals import Withdrawal
from app.services.ledger_service import (
    DuplicateTransactionError,
    RewardsPausedError,
    credit_user_reward,
)
from app.services.notification_service import create_notification
from app.utils.currency import format_php
from app.utils.time_utils import manila_today, utcnow


def ensure_default_missions_and_achievements() -> None:
    """Seed default missions (disabled/0-budget by default for safety) and achievements."""
    default_missions = [
        ("DAILY_LOGIN", "Daily Check-In", "Log in to TapCash today and keep your streak alive.", "login", 1, 0, 0, True, True),
        ("TAPS_500", "Warm-Up Tapper", "Complete 500 valid taps today.", "daily_taps", 500, 100, 100_000, True, False),
        ("TAPS_1000", "Rising Star", "Complete 1,000 valid taps today.", "daily_taps", 1_000, 200, 100_000, True, False),
        ("TAPS_5000", "Dedicated Grinder", "Complete 5,000 valid taps today.", "daily_taps", 5_000, 500, 100_000, True, False),
        ("STREAK_7", "7-Day Streak", "Maintain a 7-day daily activity streak.", "streak", 7, 1_000, 100_000, False, False),
    ]
    existing_m = {r[0] for r in db.session.query(Mission.code).all()}
    for code, title, desc, mtype, target, reward, budget, daily, active in default_missions:
        if code not in existing_m:
            db.session.add(
                Mission(
                    code=code,
                    title=title,
                    description=desc,
                    mission_type=mtype,
                    target_value=target,
                    reward_units=reward,
                    budget_units=budget,
                    is_repeatable_daily=daily,
                    is_active=active,
                )
            )

    default_achievements = [
        ("FIRST_TAP", "First Tap", "Complete your very first valid tap.", "taps", "lifetime_taps", 1, "sparkles", "gold", 25),
        ("TAPS_1K", "1,000 Taps", "Reach 1,000 cumulative valid taps.", "taps", "lifetime_taps", 1_000, "zap", "blue", 100),
        ("TAPS_10K", "10,000 Taps", "Reach 10,000 cumulative valid taps.", "taps", "lifetime_taps", 10_000, "flame", "violet", 250),
        ("TAPS_100K", "100,000 Taps", "Reach 100,000 cumulative valid taps.", "taps", "lifetime_taps", 100_000, "crown", "gold", 1000),
        ("FIRST_WITHDRAWAL", "First Withdrawal", "Complete your first verified withdrawal.", "finance", "paid_withdrawals", 1, "wallet", "emerald", 300),
        ("FIRST_REFERRAL", "First Qualified Referral", "Help a referred friend qualify for a milestone.", "social", "qualified_referrals", 1, "users", "cyan", 200),
    ]
    existing_a = {r[0] for r in db.session.query(Achievement.code).all()}
    for code, title, desc, cat, ctype, cval, icon, color, xp in default_achievements:
        if code not in existing_a:
            db.session.add(
                Achievement(
                    code=code,
                    title=title,
                    description=desc,
                    category=cat,
                    criteria_type=ctype,
                    criteria_value=cval,
                    badge_icon=icon,
                    badge_color=color,
                    xp_reward=xp,
                    is_active=True,
                )
            )
    db.session.commit()


def update_daily_login_streak(user_id: uuid.UUID) -> UserProfile | None:
    profile = db.session.query(UserProfile).filter_by(user_id=user_id).first()
    if not profile:
        return None
    today = manila_today()
    today_str = today.isoformat()
    if profile.last_active_date == today_str:
        return profile

    yesterday_str = (today - timedelta(days=1)).isoformat()
    if profile.last_active_date == yesterday_str:
        profile.current_streak_days += 1
    else:
        profile.current_streak_days = 1

    profile.longest_streak_days = max(profile.longest_streak_days, profile.current_streak_days)
    profile.last_active_date = today_str
    db.session.flush()
    return profile


def sync_user_missions(user_id: uuid.UUID) -> list[tuple[Mission, UserMission]]:
    """Sync active mission progress for the current Asia/Manila date."""
    today = manila_today()
    profile = update_daily_login_streak(user_id)
    usage = db.session.query(DailyTapUsage).filter_by(user_id=user_id, usage_date=today).first()
    today_taps = usage.valid_taps if usage else 0
    streak = profile.current_streak_days if profile else 0

    missions = db.session.query(Mission).filter_by(is_active=True).order_by(Mission.target_value.asc()).all()
    results: list[tuple[Mission, UserMission]] = []

    for m in missions:
        if m.start_date and today < m.start_date:
            continue
        if m.end_date and today > m.end_date:
            continue

        period = today if m.is_repeatable_daily else (m.start_date or today.replace(month=1, day=1))
        um = (
            db.session.query(UserMission)
            .filter_by(user_id=user_id, mission_id=m.id, period_date=period)
            .first()
        )
        if not um:
            um = UserMission(user_id=user_id, mission_id=m.id, period_date=period)
            db.session.add(um)
            db.session.flush()

        if m.mission_type == "daily_taps":
            um.progress_value = min(m.target_value, today_taps)
        elif m.mission_type == "login":
            um.progress_value = 1
        elif m.mission_type == "streak":
            um.progress_value = min(m.target_value, streak)

        if not um.is_completed and um.progress_value >= m.target_value:
            um.is_completed = True
            um.completed_at = utcnow()
        results.append((m, um))

    db.session.commit()
    return results


def claim_mission_reward(user_id: uuid.UUID, mission_id: uuid.UUID) -> tuple[bool, str]:
    """Claim a completed mission reward respecting budget and max claim caps."""
    mission = db.session.get(Mission, mission_id)
    if not mission or not mission.is_active:
        return False, "Mission is not active."

    today = manila_today()
    if mission.start_date and today < mission.start_date:
        return False, "Mission has not started yet."
    if mission.end_date and today > mission.end_date:
        return False, "Mission has ended."

    sync_user_missions(user_id)
    period = today if mission.is_repeatable_daily else (mission.start_date or today.replace(month=1, day=1))
    um = (
        db.session.query(UserMission)
        .filter_by(user_id=user_id, mission_id=mission.id, period_date=period)
        .first()
    )
    if not um or not um.is_completed:
        return False, "Mission requirements are not completed yet."
    if um.is_claimed:
        return False, "Mission reward has already been claimed."

    if mission.max_claims_total is not None and mission.claims_count >= mission.max_claims_total:
        return False, "Maximum total claims for this mission have been reached."

    if mission.reward_units > 0:
        if mission.budget_units > 0 and mission.spent_units + mission.reward_units > mission.budget_units:
            return False, "Mission reward budget has been exhausted."
        idem_key = f"mission:{user_id}:{mission.id}:{period.isoformat()}"
        try:
            tx = credit_user_reward(
                user_id=user_id,
                amount_units=mission.reward_units,
                tx_type=TransactionType.MISSION_REWARD,
                description=f"Mission reward: {mission.title}",
                idempotency_key=idem_key,
                metadata={"mission_id": str(mission.id), "period": period.isoformat()},
                commit=False,
            )
            um.transaction_id = tx.id
            mission.spent_units += mission.reward_units
        except DuplicateTransactionError:
            return False, "Mission reward has already been claimed."
        except RewardsPausedError as exc:
            return False, str(exc)

    um.is_claimed = True
    um.claimed_at = utcnow()
    mission.claims_count += 1

    # Grant XP for completing mission
    profile = db.session.query(UserProfile).filter_by(user_id=user_id).first()
    if profile:
        profile.xp += 25
        profile.level = max(1, 1 + (profile.xp // 500))

    reward_text = format_php(mission.reward_units) if mission.reward_units > 0 else "25 XP"
    create_notification(
        user_id=user_id,
        notif_type=NotificationType.MISSION_COMPLETED,
        title=f"Mission Claimed: {mission.title}",
        message=f"You completed '{mission.title}' and earned {reward_text}.",
        link_url="/missions",
    )
    db.session.commit()
    return True, f"Claimed {reward_text}!"


def check_and_award_achievements(user_id: uuid.UUID) -> list[Achievement]:
    """Award badge/XP achievements without extra cash liability."""
    profile = db.session.query(UserProfile).filter_by(user_id=user_id).first()
    if not profile:
        return []

    paid_withdrawals = (
        db.session.query(func.count(Withdrawal.id))
        .filter_by(user_id=user_id, status=WithdrawalStatus.PAID.value)
        .scalar()
        or 0
    )
    qualified_referrals = (
        db.session.query(func.count(Referral.id))
        .filter_by(referrer_id=user_id, status="qualified")
        .scalar()
        or 0
    )

    unlocked_ids = {
        row[0]
        for row in db.session.query(UserAchievement.achievement_id).filter_by(user_id=user_id).all()
    }
    achievements = db.session.query(Achievement).filter_by(is_active=True).all()
    newly_unlocked: list[Achievement] = []

    for ach in achievements:
        if ach.id in unlocked_ids:
            continue
        qualifies = False
        if ach.criteria_type == "lifetime_taps" and profile.lifetime_taps >= ach.criteria_value:
            qualifies = True
        elif ach.criteria_type == "paid_withdrawals" and paid_withdrawals >= ach.criteria_value:
            qualifies = True
        elif ach.criteria_type == "qualified_referrals" and qualified_referrals >= ach.criteria_value:
            qualifies = True

        if qualifies:
            db.session.add(
                UserAchievement(
                    user_id=user_id,
                    achievement_id=ach.id,
                    unlocked_at=utcnow(),
                )
            )
            profile.xp += ach.xp_reward
            profile.level = max(1, 1 + (profile.xp // 500))
            newly_unlocked.append(ach)

    return newly_unlocked
