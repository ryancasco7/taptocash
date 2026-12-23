"""Official ClickerBot marketplace catalog and purchase/license models."""

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.constants import BotLicenseType, BotPurchaseStatus
from app.extensions import db
from app.models.base import GUID, TimestampMixin, UUIDMixin
from app.utils.time_utils import ensure_utc, utcnow


class ClickerBot(UUIDMixin, TimestampMixin, db.Model):
    __tablename__ = "clicker_bots"
    __table_args__ = (
        CheckConstraint("taps_per_second >= 1", name="bot_tps_positive"),
        CheckConstraint("price_units >= 0", name="bot_price_non_negative"),
    )

    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    taps_per_second: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # None = permanent
    license_type: Mapped[str] = mapped_column(
        String(24), default=BotLicenseType.SUBSCRIPTION.value, nullable=False
    )
    price_units: Mapped[int] = mapped_column(BigInteger, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_permanent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    badge_color: Mapped[str] = mapped_column(String(32), default="violet", nullable=False)

    purchases: Mapped[list["BotPurchase"]] = relationship(back_populates="bot")


class BotPurchase(UUIDMixin, TimestampMixin, db.Model):
    __tablename__ = "bot_purchases"

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    bot_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("clicker_bots.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    transaction_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    reference_no: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    purchase_type: Mapped[str] = mapped_column(String(24), nullable=False)
    payment_source: Mapped[str] = mapped_column(String(32), default="wallet", nullable=False)
    price_paid_units: Mapped[int] = mapped_column(BigInteger, nullable=False)
    taps_per_second_snapshot: Mapped[int] = mapped_column(Integer, nullable=False)
    is_permanent: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default=BotPurchaseStatus.ACTIVE.value, nullable=False, index=True
    )
    activated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    last_tick_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    total_bot_taps: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    total_bot_earned_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    auto_renew: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    bot: Mapped["ClickerBot"] = relationship(back_populates="purchases")

    @property
    def is_currently_active(self) -> bool:
        if self.status != BotPurchaseStatus.ACTIVE.value:
            return False
        if self.is_permanent or self.expires_at is None:
            return True
        return ensure_utc(self.expires_at) > utcnow()
