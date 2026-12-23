"""Withdrawal threshold, reservation, duplicate guard, approval, payout, and reversal tests."""

import pytest

from app.constants import TransactionType, UserRole, WithdrawalStatus
from app.services.ledger_service import (
    credit_user_reward,
    ensure_user_wallet,
    reconcile_wallet,
    verify_global_ledger_balance,
)
from app.services.withdrawal_service import (
    WithdrawalError,
    approve_withdrawal,
    confirm_withdrawal_paid,
    mark_withdrawal_processing,
    reject_or_fail_withdrawal,
    submit_withdrawal_request,
)


def test_withdrawal_lifecycle_approve_and_paid(app, make_user):
    user, _ = make_user(username="wduser", email="wd@example.com")
    admin, _ = make_user(username="finadmin", email="fin@example.com", role=UserRole.FINANCE_ADMIN.value)

    credit_user_reward(
        user_id=user.id, amount_units=600_000, tx_type=TransactionType.TAP_REWARD,
        description="Earn", idempotency_key="wd-earn-1", commit=True,
    )

    # Below minimum ₱50 fails
    with pytest.raises(WithdrawalError, match="Minimum"):
        submit_withdrawal_request(
            user=user, amount_units=100_000, method_code="gcash",
            account_name="Juan Dela Cruz", account_number="09171234567", confirmed=True,
        )

    wd = submit_withdrawal_request(
        user=user, amount_units=500_000, method_code="gcash",
        account_name="Juan Dela Cruz", account_number="09171234567",
        confirmed=True, idempotency_key="wd-idem-1",
    )
    w = ensure_user_wallet(user.id)
    assert w.available_balance_units == 100_000
    assert w.reserved_balance_units == 500_000

    # Duplicate active withdrawal blocked (using valid >= ₱50 amount)
    with pytest.raises(WithdrawalError, match="active withdrawal"):
        submit_withdrawal_request(
            user=user, amount_units=500_000, method_code="gcash",
            account_name="Juan Dela Cruz", account_number="09171234567", confirmed=True,
        )

    approve_withdrawal(wd.id, admin.id, "Looks good")
    mark_withdrawal_processing(wd.id, admin.id)

    # Cannot mark paid without official reference
    with pytest.raises(WithdrawalError, match="reference"):
        confirm_withdrawal_paid(wd.id, admin.id, "")

    confirm_withdrawal_paid(wd.id, admin.id, "GCASH-99887766")
    assert wd.status == WithdrawalStatus.PAID.value
    w = ensure_user_wallet(user.id)
    assert w.reserved_balance_units == 0
    assert w.total_withdrawn_units == 500_000
    assert reconcile_wallet(user.id)["is_balanced"] is True
    assert verify_global_ledger_balance()["is_balanced"] is True


def test_withdrawal_rejection_refunds_reserved_funds(app, make_user):
    user, _ = make_user(username="wdrej", email="wdrej@example.com")
    admin, _ = make_user(username="fin2", email="fin2@example.com", role=UserRole.FINANCE_ADMIN.value)

    credit_user_reward(
        user_id=user.id, amount_units=500_000, tx_type=TransactionType.TAP_REWARD,
        description="Earn", idempotency_key="wd-rej-1", commit=True,
    )
    wd = submit_withdrawal_request(
        user=user, amount_units=500_000, method_code="maya",
        account_name="Maria Santos", account_number="09181234567",
        confirmed=True, idempotency_key="wd-rej-req",
    )
    assert ensure_user_wallet(user.id).available_balance_units == 0
    reject_or_fail_withdrawal(wd.id, admin.id, "Name mismatch on e-wallet", mark_failed=False)
    assert wd.status == WithdrawalStatus.REJECTED.value
    w = ensure_user_wallet(user.id)
    assert w.available_balance_units == 500_000
    assert w.reserved_balance_units == 0
    assert reconcile_wallet(user.id)["is_balanced"] is True
