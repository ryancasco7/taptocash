"""Daily missions and achievements models."""

import uuid
from datetime import date, datetime
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.extensions import db
from app.models.base import GUID, TimestampMixin, UUIDMixin


class Mission(UUIDMixin, TimestampMixin, db.Model):
    __tablename__ = "missions"
    __table_args__ = (
        CheckConstraint("reward_units >= 0", name="mission_reward_non_negative"),
        CheckConstraint("budget_units >= 0", name="mission_budget_non_negative"),
    )

    code: Mapped[str] = mapped_column(String(48), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    mission_type: Mapped[str] = mapped_column(String(32), nullable=False)  # daily_taps, login, streak
    target_value: Mapped[int] = mapped_column(Integer, nullable=False)
    reward_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    budget_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    spent_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    max_claims_total: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    claims_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    is_repeatable_daily: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class UserMission(UUIDMixin, TimestampMixin, db.Model):
    __tablename__ = "user_missions"
    __table_args__ = (
        UniqueConstraint("user_id", "mission_id", "period_date", name="uq_user_mission_period"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    mission_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("missions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    period_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    progress_value: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_claimed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    claimed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    transaction_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )

    mission: Mapped["Mission"] = relationship()


class Achievement(UUIDMixin, TimestampMixin, db.Model):
    __tablename__ = "achievements"

    code: Mapped[str] = mapped_column(String(48), unique=True, nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(32), default="taps", nullable=False)
    criteria_type: Mapped[str] = mapped_column(String(32), nullable=False)  # lifetime_taps, withdrawal, referral
    criteria_value: Mapped[int] = mapped_column(Integer, nullable=False)
    badge_icon: Mapped[str] = mapped_column(String(48), default="award", nullable=False)
    badge_color: Mapped[str] = mapped_column(String(32), default="gold", nullable=False)
    xp_reward: Mapped[int] = mapped_column(Integer, default=50, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class UserAchievement(UUIDMixin, TimestampMixin, db.Model):
    __tablename__ = "user_achievements"
    __table_args__ = (
        UniqueConstraint("user_id", "achievement_id", name="uq_user_achievement"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    achievement_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("achievements.id", ondelete="CASCADE"), nullable=False, index=True
    )
    unlocked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    achievement: Mapped["Achievement"] = relationship()
