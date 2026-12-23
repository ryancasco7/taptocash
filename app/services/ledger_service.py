"""Immutable double-entry financial ledger and wallet accounting service.

Source of financial truth:
    Every movement writes a ``Transaction`` and balanced ``LedgerEntry`` lines
    sharing an ``entry_group_id`` where SUM(DEBIT) == SUM(CREDIT).

Account sign conventions:
    - User liability accounts (USER_AVAILABLE, USER_PENDING, USER_RESERVED):
      CREDIT increases balance; DEBIT decreases balance.
    - Revenue accounts (SYSTEM_BOT_REVENUE, SYSTEM_AD_REVENUE):
      CREDIT increases revenue.
    - Expense accounts (SYSTEM_REWARD_EXPENSE, SYSTEM_REFERRAL_EXPENSE,
      SYSTEM_MISSION_EXPENSE, SYSTEM_FEE_EXPENSE, SYSTEM_OPERATING_EXPENSE):
      DEBIT increases expense.
    - SYSTEM_CASH_RESERVE:
      DEBIT increases cash reserve; CREDIT decreases cash reserve.
"""

import json
import uuid
from typing import Any

from sqlalchemy import case, func
from sqlalchemy.exc import IntegrityError

from app.constants import (
    LedgerAccountType,
    LedgerDirection,
    TransactionStatus,
    TransactionType,
)
from app.extensions import db
from app.models.finance import (
    LedgerAccount,
    LedgerEntry,
    RewardBudget,
    Transaction,
    Wallet,
)
from app.utils.security import generate_reference


class LedgerError(Exception):
    """Base error for ledger operations."""


class InsufficientBalanceError(LedgerError):
    """Raised when a debit would cause a negative wallet balance."""


class DuplicateTransactionError(LedgerError):
    """Raised when an idempotency key has already been processed."""


class RewardsPausedError(LedgerError):
    """Raised when reward credits are paused due to budget or reserve controls."""


SYSTEM_ACCOUNT_DEFS = {
    LedgerAccountType.SYSTEM_REWARD_EXPENSE.value: "Tap Rewards Expense",
    LedgerAccountType.SYSTEM_REFERRAL_EXPENSE.value: "Referral Rewards Expense",
    LedgerAccountType.SYSTEM_MISSION_EXPENSE.value: "Mission Rewards Expense",
    LedgerAccountType.SYSTEM_BOT_REVENUE.value: "ClickerBot Sales Revenue",
    LedgerAccountType.SYSTEM_AD_REVENUE.value: "Received Advertising Revenue",
    LedgerAccountType.SYSTEM_PAYOUT_CLEARING.value: "External Payout Clearing",
    LedgerAccountType.SYSTEM_FEE_EXPENSE.value: "Payment Processing Fee Expense",
    LedgerAccountType.SYSTEM_OPERATING_EXPENSE.value: "Operating Expense",
    LedgerAccountType.SYSTEM_ADJUSTMENT_OFFSET.value: "Admin Adjustment Offset",
    LedgerAccountType.SYSTEM_CASH_RESERVE.value: "Cash Payout Reserve",
}


def ensure_system_accounts() -> None:
    """Create all required system-level ledger accounts if missing."""
    existing = {row[0] for row in db.session.query(LedgerAccount.code).filter_by(is_system=True).all()}
    added = False
    for code, name in SYSTEM_ACCOUNT_DEFS.items():
        if code not in existing:
            db.session.add(
                LedgerAccount(
                    code=code,
                    account_type=code,
                    name=name,
                    user_id=None,
                    is_system=True,
                )
            )
            added = True
    if added:
        db.session.commit()


def get_system_account(account_type: LedgerAccountType | str) -> LedgerAccount:
    code = account_type.value if isinstance(account_type, LedgerAccountType) else account_type
    acc = db.session.query(LedgerAccount).filter_by(code=code).first()
    if not acc:
        acc = LedgerAccount(
            code=code,
            account_type=code,
            name=SYSTEM_ACCOUNT_DEFS.get(code, code),
            is_system=True,
        )
        db.session.add(acc)
        db.session.flush()
    return acc


def get_or_create_user_account(user_id: uuid.UUID, account_type: LedgerAccountType | str) -> LedgerAccount:
    atype = account_type.value if isinstance(account_type, LedgerAccountType) else account_type
    code = f"{atype}:{user_id}"
    acc = db.session.query(LedgerAccount).filter_by(code=code).first()
    if not acc:
        acc = LedgerAccount(
            code=code,
            account_type=atype,
            name=f"{atype} ({str(user_id)[:8]})",
            user_id=user_id,
            is_system=False,
        )
        db.session.add(acc)
        db.session.flush()
    return acc


def ensure_user_wallet(user_id: uuid.UUID) -> Wallet:
    """Ensure a wallet and all user ledger sub-accounts exist."""
    wallet = db.session.query(Wallet).filter_by(user_id=user_id).first()
    if not wallet:
        wallet = Wallet(user_id=user_id)
        db.session.add(wallet)
        db.session.flush()
    for atype in (
        LedgerAccountType.USER_AVAILABLE,
        LedgerAccountType.USER_PENDING,
        LedgerAccountType.USER_RESERVED,
    ):
        get_or_create_user_account(user_id, atype)
    return wallet


def lock_wallet(user_id: uuid.UUID) -> Wallet:
    """Lock the user's wallet row for atomic updates (SELECT ... FOR UPDATE on PostgreSQL)."""
    ensure_user_wallet(user_id)
    query = db.session.query(Wallet).filter_by(user_id=user_id)
    if db.engine.dialect.name == "postgresql":
        query = query.with_for_update()
    return query.one()


def _record_journal(
    *,
    user_id: uuid.UUID | None,
    tx_type: TransactionType | str,
    amount_units: int,
    lines: list[tuple[LedgerAccount, LedgerDirection, int, str]],
    description: str,
    idempotency_key: str | None = None,
    status: TransactionStatus | str = TransactionStatus.COMPLETED,
    balance_after_units: int | None = None,
    metadata: dict[str, Any] | None = None,
    created_by_id: uuid.UUID | None = None,
    ref_prefix: str = "TX",
) -> Transaction:
    """Write a balanced double-entry journal atomically inside the current DB session."""
    if amount_units <= 0:
        raise LedgerError("Transaction amount must be strictly positive.")

    total_debits = sum(amt for _, direction, amt, _ in lines if direction == LedgerDirection.DEBIT)
    total_credits = sum(amt for _, direction, amt, _ in lines if direction == LedgerDirection.CREDIT)
    if total_debits != total_credits or total_debits <= 0:
        raise LedgerError(
            f"Unbalanced ledger entry: debits={total_debits}, credits={total_credits}"
        )

    if idempotency_key:
        existing = db.session.query(Transaction).filter_by(idempotency_key=idempotency_key).first()
        if existing:
            raise DuplicateTransactionError(f"Duplicate idempotency key: {idempotency_key}")

    tx = Transaction(
        reference_no=generate_reference(ref_prefix),
        idempotency_key=idempotency_key,
        user_id=user_id,
        tx_type=tx_type.value if isinstance(tx_type, TransactionType) else tx_type,
        status=status.value if isinstance(status, TransactionStatus) else status,
        amount_units=int(amount_units),
        balance_after_units=balance_after_units,
        description=description[:255],
        metadata_json=json.dumps(metadata, default=str) if metadata else None,
        created_by_id=created_by_id,
    )
    db.session.add(tx)
    db.session.flush()

    group_id = uuid.uuid4()
    for account, direction, amt, memo in lines:
        if amt <= 0:
            raise LedgerError("Ledger line amount must be positive.")
        db.session.add(
            LedgerEntry(
                entry_group_id=group_id,
                transaction_id=tx.id,
                account_id=account.id,
                direction=direction.value,
                amount_units=int(amt),
                memo=memo[:255],
            )
        )
    db.session.flush()
    return tx


def check_reward_funding_available(amount_units: int) -> tuple[bool, str]:
    """Verify rewards are not paused and optional budget/reserve floor allows credit."""
    from app.services.settings_service import get_bool, get_int

    if get_bool("rewards_paused", False):
        return False, "Reward credits are temporarily paused by administrator."

    if get_bool("enforce_reward_budget", False):
        active_budgets = (
            db.session.query(RewardBudget)
            .filter_by(is_active=True, budget_type="global")
            .all()
        )
        if active_budgets:
            total_remaining = sum(b.remaining_units for b in active_budgets)
            if total_remaining < amount_units:
                return False, "Active reward budget is exhausted."
        reserve_floor = get_int("reserve_floor_units", 0)
        cash_reserve = get_account_balance(get_system_account(LedgerAccountType.SYSTEM_CASH_RESERVE), normal="DEBIT")
        if cash_reserve - amount_units < reserve_floor:
            return False, "Available rewards funding reserve is below the configured floor."

    return True, ""


def _consume_reward_budget(amount_units: int) -> None:
    budget = (
        db.session.query(RewardBudget)
        .filter_by(is_active=True, budget_type="global")
        .order_by(RewardBudget.created_at.asc())
        .first()
    )
    if budget:
        budget.spent_units += int(amount_units)


def credit_user_reward(
    *,
    user_id: uuid.UUID,
    amount_units: int,
    tx_type: TransactionType,
    description: str,
    idempotency_key: str | None = None,
    metadata: dict[str, Any] | None = None,
    commit: bool = False,
) -> Transaction:
    """Credit a tap, referral, or mission reward to a user's available wallet."""
    allowed, reason = check_reward_funding_available(amount_units)
    if not allowed:
        raise RewardsPausedError(reason)

    expense_map = {
        TransactionType.TAP_REWARD: LedgerAccountType.SYSTEM_REWARD_EXPENSE,
        TransactionType.REFERRAL_REWARD: LedgerAccountType.SYSTEM_REFERRAL_EXPENSE,
        TransactionType.MISSION_REWARD: LedgerAccountType.SYSTEM_MISSION_EXPENSE,
    }
    expense_type = expense_map.get(tx_type, LedgerAccountType.SYSTEM_REWARD_EXPENSE)

    wallet = lock_wallet(user_id)
    user_acc = get_or_create_user_account(user_id, LedgerAccountType.USER_AVAILABLE)
    sys_acc = get_system_account(expense_type)

    new_balance = wallet.available_balance_units + int(amount_units)
    tx = _record_journal(
        user_id=user_id,
        tx_type=tx_type,
        amount_units=amount_units,
        lines=[
            (sys_acc, LedgerDirection.DEBIT, amount_units, description),
            (user_acc, LedgerDirection.CREDIT, amount_units, description),
        ],
        description=description,
        idempotency_key=idempotency_key,
        balance_after_units=new_balance,
        metadata=metadata,
        ref_prefix="RW",
    )

    wallet.available_balance_units = new_balance
    wallet.lifetime_earnings_units += int(amount_units)
    if tx_type == TransactionType.TAP_REWARD:
        wallet.tap_earnings_units += int(amount_units)
    elif tx_type == TransactionType.REFERRAL_REWARD:
        wallet.referral_earnings_units += int(amount_units)
    elif tx_type == TransactionType.MISSION_REWARD:
        wallet.mission_earnings_units += int(amount_units)

    _consume_reward_budget(amount_units)
    if commit:
        db.session.commit()
    return tx


def debit_user_for_bot_purchase(
    *,
    user_id: uuid.UUID,
    amount_units: int,
    description: str,
    idempotency_key: str,
    metadata: dict[str, Any] | None = None,
    commit: bool = False,
) -> Transaction:
    """Atomically debit a user's available wallet for a ClickerBot purchase."""
    wallet = lock_wallet(user_id)
    if wallet.available_balance_units < amount_units:
        raise InsufficientBalanceError("Insufficient available wallet balance for this purchase.")

    user_acc = get_or_create_user_account(user_id, LedgerAccountType.USER_AVAILABLE)
    bot_rev_acc = get_system_account(LedgerAccountType.SYSTEM_BOT_REVENUE)
    new_balance = wallet.available_balance_units - int(amount_units)

    tx = _record_journal(
        user_id=user_id,
        tx_type=TransactionType.BOT_PURCHASE,
        amount_units=amount_units,
        lines=[
            (user_acc, LedgerDirection.DEBIT, amount_units, description),
            (bot_rev_acc, LedgerDirection.CREDIT, amount_units, description),
        ],
        description=description,
        idempotency_key=idempotency_key,
        balance_after_units=new_balance,
        metadata=metadata,
        ref_prefix="BOT",
    )
    wallet.available_balance_units = new_balance
    wallet.total_bot_spent_units += int(amount_units)
    if commit:
        db.session.commit()
    return tx


def reserve_withdrawal_funds(
    *,
    user_id: uuid.UUID,
    amount_units: int,
    description: str,
    idempotency_key: str,
    metadata: dict[str, Any] | None = None,
    commit: bool = False,
) -> Transaction:
    """Move funds from USER_AVAILABLE to USER_RESERVED when a withdrawal is requested."""
    wallet = lock_wallet(user_id)
    if wallet.available_balance_units < amount_units:
        raise InsufficientBalanceError("Insufficient available balance for withdrawal.")

    avail_acc = get_or_create_user_account(user_id, LedgerAccountType.USER_AVAILABLE)
    res_acc = get_or_create_user_account(user_id, LedgerAccountType.USER_RESERVED)
    new_avail = wallet.available_balance_units - int(amount_units)

    tx = _record_journal(
        user_id=user_id,
        tx_type=TransactionType.WITHDRAWAL_REQUEST,
        amount_units=amount_units,
        lines=[
            (avail_acc, LedgerDirection.DEBIT, amount_units, description),
            (res_acc, LedgerDirection.CREDIT, amount_units, description),
        ],
        description=description,
        idempotency_key=idempotency_key,
        status=TransactionStatus.PENDING,
        balance_after_units=new_avail,
        metadata=metadata,
        ref_prefix="WD",
    )
    wallet.available_balance_units = new_avail
    wallet.reserved_balance_units += int(amount_units)
    if commit:
        db.session.commit()
    return tx


def release_reserved_withdrawal(
    *,
    user_id: uuid.UUID,
    amount_units: int,
    tx_type: TransactionType,
    description: str,
    idempotency_key: str,
    admin_id: uuid.UUID | None = None,
    metadata: dict[str, Any] | None = None,
    commit: bool = False,
) -> Transaction:
    """Return reserved funds back to USER_AVAILABLE on rejection or definitive payout failure."""
    wallet = lock_wallet(user_id)
    if wallet.reserved_balance_units < amount_units:
        raise LedgerError("Reserved balance is less than the reversal amount.")

    avail_acc = get_or_create_user_account(user_id, LedgerAccountType.USER_AVAILABLE)
    res_acc = get_or_create_user_account(user_id, LedgerAccountType.USER_RESERVED)
    new_avail = wallet.available_balance_units + int(amount_units)

    tx = _record_journal(
        user_id=user_id,
        tx_type=tx_type,
        amount_units=amount_units,
        lines=[
            (res_acc, LedgerDirection.DEBIT, amount_units, description),
            (avail_acc, LedgerDirection.CREDIT, amount_units, description),
        ],
        description=description,
        idempotency_key=idempotency_key,
        status=TransactionStatus.REVERSED,
        balance_after_units=new_avail,
        metadata=metadata,
        created_by_id=admin_id,
        ref_prefix="WR",
    )
    wallet.reserved_balance_units -= int(amount_units)
    wallet.available_balance_units = new_avail
    if commit:
        db.session.commit()
    return tx


def finalize_withdrawal_paid(
    *,
    user_id: uuid.UUID,
    amount_units: int,
    fee_units: int,
    description: str,
    idempotency_key: str,
    admin_id: uuid.UUID | None = None,
    metadata: dict[str, Any] | None = None,
    commit: bool = False,
) -> Transaction:
    """Settle a verified paid withdrawal from USER_RESERVED to SYSTEM_PAYOUT_CLEARING."""
    wallet = lock_wallet(user_id)
    if wallet.reserved_balance_units < amount_units:
        raise LedgerError("Reserved balance is less than the settlement amount.")

    res_acc = get_or_create_user_account(user_id, LedgerAccountType.USER_RESERVED)
    clearing_acc = get_system_account(LedgerAccountType.SYSTEM_PAYOUT_CLEARING)
    lines = [
        (res_acc, LedgerDirection.DEBIT, amount_units, description),
        (clearing_acc, LedgerDirection.CREDIT, amount_units, description),
    ]
    if fee_units > 0:
        fee_acc = get_system_account(LedgerAccountType.SYSTEM_FEE_EXPENSE)
        cash_acc = get_system_account(LedgerAccountType.SYSTEM_CASH_RESERVE)
        lines.append((fee_acc, LedgerDirection.DEBIT, fee_units, f"Payout processing fee: {description}"))
        lines.append((cash_acc, LedgerDirection.CREDIT, fee_units, f"Payout processing fee: {description}"))

    tx = _record_journal(
        user_id=user_id,
        tx_type=TransactionType.WITHDRAWAL_PAID,
        amount_units=amount_units,
        lines=lines,
        description=description,
        idempotency_key=idempotency_key,
        status=TransactionStatus.COMPLETED,
        balance_after_units=wallet.available_balance_units,
        metadata=metadata,
        created_by_id=admin_id,
        ref_prefix="PO",
    )
    wallet.reserved_balance_units -= int(amount_units)
    wallet.total_withdrawn_units += int(amount_units)
    if commit:
        db.session.commit()
    return tx


def record_received_ad_revenue(
    *,
    amount_units: int,
    description: str,
    idempotency_key: str,
    admin_id: uuid.UUID | None = None,
    metadata: dict[str, Any] | None = None,
    commit: bool = False,
) -> Transaction:
    """Record confirmed, actually received advertising payment into the ledger."""
    cash_acc = get_system_account(LedgerAccountType.SYSTEM_CASH_RESERVE)
    ad_rev_acc = get_system_account(LedgerAccountType.SYSTEM_AD_REVENUE)
    tx = _record_journal(
        user_id=None,
        tx_type=TransactionType.AD_REVENUE,
        amount_units=amount_units,
        lines=[
            (cash_acc, LedgerDirection.DEBIT, amount_units, description),
            (ad_rev_acc, LedgerDirection.CREDIT, amount_units, description),
        ],
        description=description,
        idempotency_key=idempotency_key,
        created_by_id=admin_id,
        metadata=metadata,
        ref_prefix="AD",
    )
    if commit:
        db.session.commit()
    return tx


def admin_adjust_wallet(
    *,
    user_id: uuid.UUID,
    signed_amount_units: int,
    reason: str,
    admin_id: uuid.UUID,
    idempotency_key: str | None = None,
    commit: bool = False,
) -> Transaction:
    """Audited administrator wallet credit/debit adjustment (never alters past entries)."""
    if signed_amount_units == 0:
        raise LedgerError("Adjustment amount cannot be zero.")
    if not reason or len(reason.strip()) < 5:
        raise LedgerError("A clear audit reason (min 5 characters) is required.")

    wallet = lock_wallet(user_id)
    abs_amount = abs(int(signed_amount_units))
    user_acc = get_or_create_user_account(user_id, LedgerAccountType.USER_AVAILABLE)
    offset_acc = get_system_account(LedgerAccountType.SYSTEM_ADJUSTMENT_OFFSET)

    if signed_amount_units > 0:
        new_balance = wallet.available_balance_units + abs_amount
        lines = [
            (offset_acc, LedgerDirection.DEBIT, abs_amount, f"Admin adjustment (+): {reason}"),
            (user_acc, LedgerDirection.CREDIT, abs_amount, f"Admin adjustment (+): {reason}"),
        ]
    else:
        if wallet.available_balance_units < abs_amount:
            raise InsufficientBalanceError("Debit adjustment exceeds user's available balance.")
        new_balance = wallet.available_balance_units - abs_amount
        lines = [
            (user_acc, LedgerDirection.DEBIT, abs_amount, f"Admin adjustment (-): {reason}"),
            (offset_acc, LedgerDirection.CREDIT, abs_amount, f"Admin adjustment (-): {reason}"),
        ]

    tx = _record_journal(
        user_id=user_id,
        tx_type=TransactionType.ADMIN_ADJUSTMENT,
        amount_units=abs_amount,
        lines=lines,
        description=f"Admin adjustment: {reason}"[:255],
        idempotency_key=idempotency_key or f"adj:{uuid.uuid4()}",
        balance_after_units=new_balance,
        metadata={"direction": "credit" if signed_amount_units > 0 else "debit", "reason": reason},
        created_by_id=admin_id,
        ref_prefix="ADJ",
    )
    wallet.available_balance_units = new_balance
    if commit:
        db.session.commit()
    return tx


def get_account_balance(account: LedgerAccount, normal: str = "CREDIT") -> int:
    """Calculate true balance from immutable ledger_entries."""
    credit_sum = func.coalesce(
        func.sum(case((LedgerEntry.direction == "CREDIT", LedgerEntry.amount_units), else_=0)),
        0,
    )
    debit_sum = func.coalesce(
        func.sum(case((LedgerEntry.direction == "DEBIT", LedgerEntry.amount_units), else_=0)),
        0,
    )
    credits, debits = (
        db.session.query(credit_sum, debit_sum)
        .filter(LedgerEntry.account_id == account.id)
        .one()
    )
    if normal == "CREDIT":
        return int(credits) - int(debits)
    return int(debits) - int(credits)


def reconcile_wallet(user_id: uuid.UUID) -> dict[str, Any]:
    """Compare cached wallet balances against immutable ledger entries."""
    wallet = ensure_user_wallet(user_id)
    avail_acc = get_or_create_user_account(user_id, LedgerAccountType.USER_AVAILABLE)
    pend_acc = get_or_create_user_account(user_id, LedgerAccountType.USER_PENDING)
    res_acc = get_or_create_user_account(user_id, LedgerAccountType.USER_RESERVED)

    ledger_avail = get_account_balance(avail_acc, normal="CREDIT")
    ledger_pend = get_account_balance(pend_acc, normal="CREDIT")
    ledger_res = get_account_balance(res_acc, normal="CREDIT")

    is_balanced = (
        wallet.available_balance_units == ledger_avail
        and wallet.pending_balance_units == ledger_pend
        and wallet.reserved_balance_units == ledger_res
    )
    return {
        "user_id": str(user_id),
        "is_balanced": is_balanced,
        "wallet": {
            "available": wallet.available_balance_units,
            "pending": wallet.pending_balance_units,
            "reserved": wallet.reserved_balance_units,
        },
        "ledger": {
            "available": ledger_avail,
            "pending": ledger_pend,
            "reserved": ledger_res,
        },
        "diff": {
            "available": wallet.available_balance_units - ledger_avail,
            "pending": wallet.pending_balance_units - ledger_pend,
            "reserved": wallet.reserved_balance_units - ledger_res,
        },
    }


def verify_global_ledger_balance() -> dict[str, Any]:
    """Verify SUM(DEBIT) == SUM(CREDIT) across the entire immutable ledger."""
    credit_sum = func.coalesce(
        func.sum(case((LedgerEntry.direction == "CREDIT", LedgerEntry.amount_units), else_=0)),
        0,
    )
    debit_sum = func.coalesce(
        func.sum(case((LedgerEntry.direction == "DEBIT", LedgerEntry.amount_units), else_=0)),
        0,
    )
    credits, debits = db.session.query(credit_sum, debit_sum).one()
    total_entries = db.session.query(func.count(LedgerEntry.id)).scalar() or 0
    return {
        "total_entries": int(total_entries),
        "total_debits_units": int(debits),
        "total_credits_units": int(credits),
        "difference_units": int(debits) - int(credits),
        "is_balanced": int(debits) == int(credits),
    }
