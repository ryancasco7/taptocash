"""Withdrawal requests, payout attempts, and saved payment method models."""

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

from app.constants import WithdrawalStatus
from app.extensions import db
from app.models.base import GUID, TimestampMixin, UUIDMixin


class PaymentMethod(UUIDMixin, TimestampMixin, db.Model):
    __tablename__ = "payment_methods"

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    method_code: Mapped[str] = mapped_column(String(24), nullable=False)  # gcash, maya
    account_name: Mapped[str] = mapped_column(String(120), nullable=False)
    account_number: Mapped[str] = mapped_column(String(64), nullable=False)
    account_number_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class Withdrawal(UUIDMixin, TimestampMixin, db.Model):
    __tablename__ = "withdrawals"
    __table_args__ = (
        CheckConstraint("amount_units > 0", name="withdrawal_amount_positive"),
        CheckConstraint("fee_units >= 0", name="withdrawal_fee_non_negative"),
    )

    reference_no: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    payment_method_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("payment_methods.id", ondelete="SET NULL"), nullable=True
    )
    method_code: Mapped[str] = mapped_column(String(24), nullable=False)  # gcash, maya
    account_name: Mapped[str] = mapped_column(String(120), nullable=False)
    account_number: Mapped[str] = mapped_column(String(64), nullable=False)
    account_number_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)

    amount_units: Mapped[int] = mapped_column(BigInteger, nullable=False)
    fee_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    net_amount_units: Mapped[int] = mapped_column(BigInteger, nullable=False)

    status: Mapped[str] = mapped_column(
        String(24), default=WithdrawalStatus.PENDING.value, nullable=False, index=True
    )
    reserve_transaction_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    settlement_transaction_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )

    user_confirmed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    reviewed_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    paid_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    provider_reference: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    rejection_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    processing_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    user: Mapped["User"] = relationship(foreign_keys=[user_id])
    payout_attempts: Mapped[list["PayoutAttempt"]] = relationship(
        back_populates="withdrawal", cascade="all, delete-orphan"
    )


class PayoutAttempt(UUIDMixin, TimestampMixin, db.Model):
    __tablename__ = "payout_attempts"

    withdrawal_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("withdrawals.id", ondelete="CASCADE"), nullable=False, index=True
    )
    attempt_number: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    provider_name: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_reference: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    request_payload_masked: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    response_summary: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    initiated_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    withdrawal: Mapped["Withdrawal"] = relationship(back_populates="payout_attempts")
