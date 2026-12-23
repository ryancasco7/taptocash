"""Financial wallet, immutable double-entry ledger, transactions, and reward budgets."""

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
    String,
    Text,
    UniqueConstraint,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.constants import TransactionStatus
from app.extensions import db
from app.models.base import GUID, TimestampMixin, UUIDMixin


class Wallet(UUIDMixin, TimestampMixin, db.Model):
    __tablename__ = "wallets"
    __table_args__ = (
        CheckConstraint("available_balance_units >= 0", name="available_non_negative"),
        CheckConstraint("pending_balance_units >= 0", name="pending_non_negative"),
        CheckConstraint("reserved_balance_units >= 0", name="reserved_non_negative"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True
    )
    available_balance_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    pending_balance_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    reserved_balance_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)

    lifetime_earnings_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    tap_earnings_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    referral_earnings_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    mission_earnings_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    total_withdrawn_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    total_bot_spent_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)

    user: Mapped["User"] = relationship(back_populates="wallet")


class LedgerAccount(UUIDMixin, TimestampMixin, db.Model):
    __tablename__ = "ledger_accounts"
    __table_args__ = (
        UniqueConstraint("code", name="uq_ledger_account_code"),
    )

    code: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    account_type: Mapped[str] = mapped_column(String(48), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class Transaction(UUIDMixin, TimestampMixin, db.Model):
    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint("amount_units > 0", name="amount_positive"),
        Index("ix_transactions_user_created", "user_id", "created_at"),
    )

    reference_no: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(
        String(128), unique=True, nullable=True, index=True
    )
    user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    tx_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    status: Mapped[str] = mapped_column(
        String(24), default=TransactionStatus.COMPLETED.value, nullable=False, index=True
    )
    amount_units: Mapped[int] = mapped_column(BigInteger, nullable=False)
    balance_after_units: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    description: Mapped[str] = mapped_column(String(255), nullable=False)
    metadata_json: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    ledger_entries: Mapped[list["LedgerEntry"]] = relationship(
        back_populates="transaction", lazy="selectin"
    )


class LedgerEntry(UUIDMixin, TimestampMixin, db.Model):
    """Immutable double-entry ledger line.

    Updates and deletes are blocked at the ORM event layer to preserve auditability.
    """

    __tablename__ = "ledger_entries"
    __table_args__ = (
        CheckConstraint("amount_units > 0", name="entry_amount_positive"),
        CheckConstraint("direction IN ('DEBIT', 'CREDIT')", name="valid_direction"),
        Index("ix_ledger_entries_account_created", "account_id", "created_at"),
        Index("ix_ledger_entries_group", "entry_group_id"),
    )

    entry_group_id: Mapped[uuid.UUID] = mapped_column(GUID(), nullable=False)
    transaction_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("transactions.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    account_id: Mapped[uuid.UUID] = mapped_column(
        GUID(), ForeignKey("ledger_accounts.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    direction: Mapped[str] = mapped_column(String(6), nullable=False)
    amount_units: Mapped[int] = mapped_column(BigInteger, nullable=False)
    memo: Mapped[str] = mapped_column(String(255), nullable=False)

    transaction: Mapped["Transaction"] = relationship(back_populates="ledger_entries")
    account: Mapped["LedgerAccount"] = relationship()


@event.listens_for(LedgerEntry, "before_update")
def _prevent_ledger_update(mapper, connection, target):
    raise ValueError("Ledger entries are immutable and cannot be updated.")


@event.listens_for(LedgerEntry, "before_delete")
def _prevent_ledger_delete(mapper, connection, target):
    raise ValueError("Ledger entries are immutable and cannot be deleted.")


class RewardBudget(UUIDMixin, TimestampMixin, db.Model):
    """Tracks approved reward funding budgets and reserve thresholds."""

    __tablename__ = "reward_budgets"
    __table_args__ = (
        CheckConstraint("allocated_units >= 0", name="budget_allocated_non_negative"),
        CheckConstraint("spent_units >= 0", name="budget_spent_non_negative"),
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    budget_type: Mapped[str] = mapped_column(String(32), default="global", nullable=False, index=True)
    allocated_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    spent_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    reserve_floor_units: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    start_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    updated_by_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        GUID(), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    @property
    def remaining_units(self) -> int:
        return max(0, self.allocated_units - self.spent_units)
