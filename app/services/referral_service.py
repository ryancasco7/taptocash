"""One-level fixed referral system service.

Milestones:
    1. Referred user reaches 1,000 cumulative valid taps -> Referrer earns ₱1.00 (10,000 units)
    2. Referred user reaches 10,000 cumulative valid taps -> Referrer earns ₱2.00 (20,000 units)
Max referral reward per qualified user: ₱3.00 (30,000 units).
Processed strictly once via idempotency keys and unique database constraints.
"""

import uuid

from app.constants import (
    NotificationType,
    ReferralMilestoneStatus,
    TransactionType,
)
from app.extensions import db
from app.models.referrals import Referral, ReferralMilestone
from app.models.user import User, UserProfile
from app.services.ledger_service import (
    DuplicateTransactionError,
    RewardsPausedError,
    credit_user_reward,
)
from app.services.notification_service import create_notification
from app.services.settings_service import get_int
from app.utils.currency import format_php
from app.utils.time_utils import utcnow


def create_referral_relationship(
    *,
    referrer: User,
    referred_user: User,
    referral_code_used: str,
    signup_ip: str | None = None,
) -> Referral | None:
    """Attach a single one-level referral relationship with two pending milestones."""
    if referrer.id == referred_user.id:
        return None
    if db.session.query(Referral).filter_by(referred_user_id=referred_user.id).first():
        return None

    ref = Referral(
        referrer_id=referrer.id,
        referred_user_id=referred_user.id,
        referral_code_used=referral_code_used.upper(),
        status="pending",
        signup_ip=signup_ip,
    )
    db.session.add(ref)
    db.session.flush()

    m1_taps = get_int("referral_m1_taps", 1_000)
    m1_reward = get_int("referral_m1_reward_units", 10_000)
    m2_taps = get_int("referral_m2_taps", 10_000)
    m2_reward = get_int("referral_m2_reward_units", 20_000)

    db.session.add(
        ReferralMilestone(
            referral_id=ref.id,
            milestone_number=1,
            required_taps=m1_taps,
            reward_units=m1_reward,
            status=ReferralMilestoneStatus.PENDING.value,
        )
    )
    db.session.add(
        ReferralMilestone(
            referral_id=ref.id,
            milestone_number=2,
            required_taps=m2_taps,
            reward_units=m2_reward,
            status=ReferralMilestoneStatus.PENDING.value,
        )
    )
    db.session.flush()
    return ref


def evaluate_referral_milestones(referred_user_id: uuid.UUID) -> list[ReferralMilestone]:
    """Check and award referral milestones once when referred user crosses valid tap thresholds."""
    referral = db.session.query(Referral).filter_by(referred_user_id=referred_user_id).first()
    if not referral:
        return []
    if referral.referrer_id == referral.referred_user_id:
        return []

    profile = db.session.query(UserProfile).filter_by(user_id=referred_user_id).first()
    if not profile:
        return []

    cumulative_taps = profile.lifetime_taps
    awarded: list[ReferralMilestone] = []

    for ms in referral.milestones:
        if ms.status == ReferralMilestoneStatus.PAID.value:
            continue
        if ms.status == ReferralMilestoneStatus.BLOCKED.value:
            continue
        if cumulative_taps < ms.required_taps:
            continue

        if ms.qualified_at is None:
            ms.qualified_at = utcnow()
            ms.status = ReferralMilestoneStatus.QUALIFIED.value

        if ms.reward_units <= 0:
            ms.status = ReferralMilestoneStatus.PAID.value
            ms.paid_at = utcnow()
            continue

        idem_key = f"referral:{referral.id}:m{ms.milestone_number}"
        try:
            tx = credit_user_reward(
                user_id=referral.referrer_id,
                amount_units=ms.reward_units,
                tx_type=TransactionType.REFERRAL_REWARD,
                description=(
                    f"Referral milestone {ms.milestone_number} bonus "
                    f"({ms.required_taps:,} valid taps completed)"
                ),
                idempotency_key=idem_key,
                metadata={
                    "referral_id": str(referral.id),
                    "milestone_number": ms.milestone_number,
                    "referred_user_id": str(referred_user_id),
                },
                commit=False,
            )
            ms.status = ReferralMilestoneStatus.PAID.value
            ms.paid_at = utcnow()
            ms.transaction_id = tx.id
            referral.total_rewarded_units += ms.reward_units
            referral.status = "qualified"
            awarded.append(ms)

            create_notification(
                user_id=referral.referrer_id,
                notif_type=NotificationType.REFERRAL_BONUS,
                title=f"Referral Bonus Earned: {format_php(ms.reward_units)}",
                message=(
                    f"Your referred friend reached {ms.required_taps:,} valid taps! "
                    f"Milestone {ms.milestone_number} reward of {format_php(ms.reward_units)} "
                    f"has been credited to your wallet."
                ),
                link_url="/referrals",
            )
        except DuplicateTransactionError:
            ms.status = ReferralMilestoneStatus.PAID.value
        except RewardsPausedError:
            # Leave milestone as QUALIFIED so it can be paid once budget/reserve resumes
            ms.status = ReferralMilestoneStatus.QUALIFIED.value

    if awarded:
        from app.services.mission_service import check_and_award_achievements
        check_and_award_achievements(referral.referrer_id)

    return awarded


def get_referral_summary(user_id: uuid.UUID) -> dict:
    refs = (
        db.session.query(Referral)
        .filter_by(referrer_id=user_id)
        .order_by(Referral.created_at.desc())
        .all()
    )
    qualified_count = 0
    pending_units = 0
    confirmed_units = 0
    for r in refs:
        if r.status == "qualified":
            qualified_count += 1
        for ms in r.milestones:
            if ms.status == ReferralMilestoneStatus.PAID.value:
                confirmed_units += ms.reward_units
            elif ms.status in {
                ReferralMilestoneStatus.PENDING.value,
                ReferralMilestoneStatus.QUALIFIED.value,
            }:
                pending_units += ms.reward_units
    return {
        "total_invited": len(refs),
        "qualified_users": qualified_count,
        "pending_units": pending_units,
        "confirmed_units": confirmed_units,
        "referrals": refs,
    }
