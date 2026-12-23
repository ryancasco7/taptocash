"""Policy-gated advertising provider, placement, and revenue reporting models."""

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
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.constants import AdApprovalStatus, AdRevenuePaymentStatus
from app.extensions import db
from app.models.base import GUID, TimestampMixin, UUIDMixin


class AdvertisingProvider(UUIDMixin, TimestampMixin, db.Model):
    __tablename__ = "advertising_providers"

    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    code: Mapped[str] = mapped_column(String(48), unique=True, nullable=False, index=True)
    approval_status: Mapped[str] = mapped_column(
        String(24), default=AdApprovalStatus.PENDING_REVIEW.value, nullable=False, index=True
    )
    written_policy_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    policy_reference_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    policy_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    approved_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    placements: Mapped[list["AdvertisingPlacement"]] = relationship(
        back_populates="provider", cascade="all, delete-orphan"
    )


class AdvertisingPlacement(UUIDMixin, TimestampMixin, db.Model):
    __tablename__ = "advertising_placements"

    provider_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("advertising_providers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    placement_id: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    placement_type: Mapped[str] = mapped_column(String(48), nullable=False)  # banner, native, interstitial, rewarded_approved
    screen_location: Mapped[str] = mapped_column(String(64), default="non_incentivized", nullable=False)
    start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    policy_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    provider: Mapped["AdvertisingProvider"] = relationship(back_populates="placements")


class AdvertisingRevenue(UUIDMixin, TimestampMixin, db.Model):
    """Distinguishes estimated, finalized, and actually received ad revenue."""

    __tablename__ = "advertising_revenue"
    __table_args__ = (
        CheckConstraint("estimated_units >= 0", name="ad_est_non_negative"),
        CheckConstraint("finalized_units >= 0", name="ad_fin_non_negative"),
        CheckConstraint("received_units >= 0", name="ad_rec_non_negative"),
    )

    provider_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("advertising_providers.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    placement_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("advertising_placements.id", ondelete="SET NULL"), nullable=True, index=True
    )
    report_month: Mapped[str] = mapped_column(String(7), nullable=False, index=True)  # YYYY-MM
    report_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    impressions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    estimated_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    finalized_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    received_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    payment_status: Mapped[str] = mapped_column(
        String(24), default=AdRevenuePaymentStatus.ESTIMATED.value, nullable=False, index=True
    )
    received_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    reference_no: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ledger_transaction_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    recorded_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    provider: Mapped["AdvertisingProvider"] = relationship()
    placement: Mapped[Optional["AdvertisingPlacement"]] = relationship()
