"""Double-entry ledger, wallet conversion, immutability, and negative balance tests."""

import pytest

from app.constants import TransactionType
from app.extensions import db
from app.models.finance import LedgerEntry
from app.services.ledger_service import (
    DuplicateTransactionError,
    InsufficientBalanceError,
    credit_user_reward,
    debit_user_for_bot_purchase,
    reconcile_wallet,
    verify_global_ledger_balance,
)
from app.utils.currency import format_php, php_to_units


def test_currency_conversion_precision():
    assert php_to_units("50.00") == 500_000
    assert php_to_units("1.00") == 10_000
    assert php_to_units("0.0001") == 1
    assert format_php(500_000) == "₱50.00"
    assert format_php(10_000) == "₱1.00"


def test_double_entry_credit_and_reconciliation(app, make_user):
    user, _ = make_user()
    credit_user_reward(
        user_id=user.id,
        amount_units=50_000,
        tx_type=TransactionType.TAP_REWARD,
        description="Test credit",
        idempotency_key="ledger-test-1",
        commit=True,
    )
    assert reconcile_wallet(user.id)["is_balanced"] is True
    assert verify_global_ledger_balance()["is_balanced"] is True

    # Duplicate idempotency key prevented
    with pytest.raises(DuplicateTransactionError):
        credit_user_reward(
            user_id=user.id,
            amount_units=50_000,
            tx_type=TransactionType.TAP_REWARD,
            description="Duplicate",
            idempotency_key="ledger-test-1",
            commit=True,
        )


def test_negative_balance_prevented(app, make_user):
    user, _ = make_user()
    with pytest.raises(InsufficientBalanceError):
        debit_user_for_bot_purchase(
            user_id=user.id,
            amount_units=10_000,
            description="Too expensive",
            idempotency_key="neg-bal-1",
            commit=True,
        )


def test_ledger_entries_are_immutable(app, make_user):
    user, _ = make_user()
    credit_user_reward(
        user_id=user.id,
        amount_units=1_000,
        tx_type=TransactionType.TAP_REWARD,
        description="Immutability check",
        idempotency_key="imm-1",
        commit=True,
    )
    entry = db.session.query(LedgerEntry).first()
    entry.amount_units = 999_999
    with pytest.raises(ValueError, match="immutable"):
        db.session.commit()
    db.session.rollback()

    entry = db.session.query(LedgerEntry).first()
    db.session.delete(entry)
    with pytest.raises(ValueError, match="immutable"):
        db.session.commit()
    db.session.rollback()
