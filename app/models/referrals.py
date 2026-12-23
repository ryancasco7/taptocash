"""One-level referral and milestone tracking models."""

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.constants import ReferralMilestoneStatus
from app.extensions import db
from app.models.base import GUID, TimestampMixin, UUIDMixin


class Referral(UUIDMixin, TimestampMixin, db.Model):
    """Strict one-level referral relationship: one referrer per referred user."""

    __tablename__ = "referrals"
    __table_args__ = (
        CheckConstraint("referrer_id != referred_user_id", name="no_self_referral"),
    )

    referrer_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    referred_user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    referral_code_used: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False, index=True)
    total_rewarded_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    signup_ip: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    referrer: Mapped["User"] = relationship(foreign_keys=[referrer_id])
    referred_user: Mapped["User"] = relationship(foreign_keys=[referred_user_id])
    milestones: Mapped[list["ReferralMilestone"]] = relationship(
        back_populates="referral", cascade="all, delete-orphan", order_by="ReferralMilestone.milestone_number"
    )


class ReferralMilestone(UUIDMixin, TimestampMixin, db.Model):
    """Tracks each referral milestone payout (exactly once per referral+milestone)."""

    __tablename__ = "referral_milestones"
    __table_args__ = (
        UniqueConstraint("referral_id", "milestone_number", name="uq_referral_milestone_num"),
        CheckConstraint("reward_units >= 0", name="milestone_reward_non_negative"),
    )

    referral_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("referrals.id", ondelete="CASCADE"), nullable=False, index=True
    )
    milestone_number: Mapped[int] = mapped_column(Integer, nullable=False)  # 1 or 2
    required_taps: Mapped[int] = mapped_column(Integer, nullable=False)
    reward_units: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default=ReferralMilestoneStatus.PENDING.value, nullable=False, index=True
    )
    qualified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    transaction_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )

    referral: Mapped["Referral"] = relationship(back_populates="milestones")
