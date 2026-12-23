"""Tap-to-earn game engine models: sessions, aggregated tap batches, daily usage."""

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
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.constants import TapSource
from app.extensions import db
from app.models.base import GUID, TimestampMixin, UUIDMixin
from app.utils.time_utils import ensure_utc, utcnow


class TapSession(UUIDMixin, TimestampMixin, db.Model):
    __tablename__ = "tap_sessions"
    __table_args__ = (
        Index("ix_tap_sessions_user_active", "user_id", "is_active"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    session_secret: Mapped[str] = mapped_column(String(64), nullable=False)
    last_sequence: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    accepted_taps_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rejected_taps_total: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_batch_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    @property
    def is_expired(self) -> bool:
        return ensure_utc(self.expires_at) <= utcnow()


class TapRecord(UUIDMixin, TimestampMixin, db.Model):
    """Aggregated tap batch record (never one database row per single tap)."""

    __tablename__ = "tap_records"
    __table_args__ = (
        CheckConstraint("submitted_taps >= 0", name="submitted_non_negative"),
        CheckConstraint("accepted_taps >= 0", name="accepted_non_negative"),
        CheckConstraint("rejected_taps >= 0", name="rejected_non_negative"),
        CheckConstraint("reward_units >= 0", name="reward_non_negative"),
        Index("ix_tap_records_user_date", "user_id", "usage_date"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tap_session_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("tap_sessions.id", ondelete="SET NULL"), nullable=True, index=True
    )
    transaction_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    source: Mapped[str] = mapped_column(String(16), default=TapSource.MANUAL.value, nullable=False, index=True)
    bot_purchase_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("bot_purchases.id", ondelete="SET NULL"), nullable=True
    )
    usage_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    sequence_number: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    submitted_taps: Mapped[int] = mapped_column(Integer, nullable=False)
    accepted_taps: Mapped[int] = mapped_column(Integer, nullable=False)
    rejected_taps: Mapped[int] = mapped_column(Integer, nullable=False)
    reward_per_tap_units: Mapped[int] = mapped_column(Integer, nullable=False)
    reward_units: Mapped[int] = mapped_column(BigInteger, nullable=False)
    rejection_reason: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)


class DailyTapUsage(UUIDMixin, TimestampMixin, db.Model):
    """Per-user, per-Asia/Manila-date tap allowance accumulator."""

    __tablename__ = "daily_tap_usage"
    __table_args__ = (
        UniqueConstraint("user_id", "usage_date", name="uq_daily_tap_user_date"),
        CheckConstraint("valid_taps >= 0", name="daily_valid_non_negative"),
        CheckConstraint("manual_taps >= 0", name="daily_manual_non_negative"),
        CheckConstraint("bot_taps >= 0", name="daily_bot_non_negative"),
        CheckConstraint("rejected_taps >= 0", name="daily_rejected_non_negative"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    usage_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    valid_taps: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    manual_taps: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    bot_taps: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    rejected_taps: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    earned_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
