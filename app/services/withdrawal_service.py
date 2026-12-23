"""Withdrawal request, reservation, approval, rejection, and verified payout service."""

import re
import uuid

from app.constants import (
    AccountStatus,
    FraudSeverity,
    NotificationType,
    PaymentMethodCode,
    TransactionType,
    WithdrawalStatus,
)
from app.extensions import db
from app.models.user import User
from app.models.withdrawals import PaymentMethod, PayoutAttempt, Withdrawal
from app.services.audit_service import log_admin_action
from app.services.fraud_service import flag_user
from app.services.ledger_service import (
    InsufficientBalanceError,
    finalize_withdrawal_paid,
    release_reserved_withdrawal,
    reserve_withdrawal_funds,
)
from app.services.mission_service import check_and_award_achievements
from app.services.notification_service import create_notification
from app.services.payment_adapters import get_payout_adapter
from app.services.settings_service import get_bool, get_int
from app.utils.currency import format_php
from app.utils.security import generate_reference, hash_token, mask_account_number
from app.utils.time_utils import utcnow

PH_MOBILE_RE = re.compile(r"^(09|\+?639)\d{9}$")


class WithdrawalError(Exception):
    """Raised on withdrawal validation or state-transition errors."""


def normalize_ph_mobile(number: str) -> str:
    cleaned = re.sub(r"[\s\-()]", "", number or "")
    if cleaned.startswith("+63"):
        cleaned = "0" + cleaned[3:]
    elif cleaned.startswith("63") and len(cleaned) == 12:
        cleaned = "0" + cleaned[2:]
    return cleaned


def submit_withdrawal_request(
    *,
    user: User,
    amount_units: int,
    method_code: str,
    account_name: str,
    account_number: str,
    confirmed: bool,
    idempotency_key: str | None = None,
    ip_address: str | None = None,
) -> Withdrawal:
    """Validate and submit a withdrawal request, atomically reserving wallet funds."""
    if user.status in {AccountStatus.SUSPENDED.value, AccountStatus.CLOSED.value}:
        raise WithdrawalError("Suspended accounts cannot submit withdrawal requests.")
    if not confirmed:
        raise WithdrawalError("Please confirm that your payout details are accurate.")

    if get_bool("require_verified_for_withdrawal", True) and not user.email_verified:
        raise WithdrawalError("Please verify your email address before requesting a withdrawal.")

    method_code = (method_code or "").strip().lower()
    if method_code not in {PaymentMethodCode.GCASH.value, PaymentMethodCode.MAYA.value}:
        raise WithdrawalError("Unsupported payment method. Choose GCash or Maya.")

    account_name = (account_name or "").strip()
    if len(account_name) < 2 or len(account_name) > 120:
        raise WithdrawalError("Please provide the valid account holder name.")

    norm_number = normalize_ph_mobile(account_number)
    if not PH_MOBILE_RE.match(norm_number):
        raise WithdrawalError("Please enter a valid Philippine mobile number (e.g., 09171234567).")

    min_units = get_int("min_withdrawal_units", 500_000)
    if amount_units < min_units:
        raise WithdrawalError(f"Minimum withdrawal amount is {format_php(min_units)}.")

    fee_units = get_int("withdrawal_fee_units", 0)
    if amount_units <= fee_units:
        raise WithdrawalError("Withdrawal amount must exceed the processing fee.")
    net_units = amount_units - fee_units

    # Idempotency check
    idem_key = idempotency_key or f"wdreq:{user.id}:{uuid.uuid4()}"
    existing = db.session.query(Withdrawal).filter_by(idempotency_key=idem_key).first()
    if existing:
        raise WithdrawalError("This withdrawal request has already been submitted.")

    # Duplicate open request guard (prevent double-submit spam)
    open_same = (
        db.session.query(Withdrawal)
        .filter(
            Withdrawal.user_id == user.id,
            Withdrawal.status.in_([
                WithdrawalStatus.PENDING.value,
                WithdrawalStatus.APPROVED.value,
                WithdrawalStatus.PROCESSING.value,
            ]),
        )
        .first()
    )
    if open_same:
        raise WithdrawalError(
            f"You already have an active withdrawal request ({open_same.reference_no}) awaiting completion."
        )

    acc_hash = hash_token(f"{method_code}:{norm_number}")

    # Flag duplicate payout account used by another user for manual review
    shared_count = (
        db.session.query(Withdrawal.user_id)
        .filter(Withdrawal.account_number_hash == acc_hash, Withdrawal.user_id != user.id)
        .distinct()
        .count()
    )
    if shared_count > 0:
        flag_user(
            user_id=user.id,
            flag_type="shared_payout_account",
            details=f"Payout account ({method_code.upper()} {mask_account_number(norm_number)}) previously used by {shared_count} other account(s).",
            severity=FraudSeverity.HIGH,
            score_delta=25,
        )

    try:
        reserve_tx = reserve_withdrawal_funds(
            user_id=user.id,
            amount_units=amount_units,
            description=f"Withdrawal reservation ({method_code.upper()} {mask_account_number(norm_number)})",
            idempotency_key=f"tx:{idem_key}",
            metadata={"method": method_code},
            commit=False,
        )
    except InsufficientBalanceError as exc:
        raise WithdrawalError("Insufficient available wallet balance for this withdrawal.") from exc

    # Save/reuse payment method record
    pm = (
        db.session.query(PaymentMethod)
        .filter_by(user_id=user.id, method_code=method_code, account_number_hash=acc_hash)
        .first()
    )
    if not pm:
        pm = PaymentMethod(
            user_id=user.id,
            method_code=method_code,
            account_name=account_name,
            account_number=norm_number,
            account_number_hash=acc_hash,
        )
        db.session.add(pm)
        db.session.flush()

    wd = Withdrawal(
        reference_no=generate_reference("WD"),
        idempotency_key=idem_key,
        user_id=user.id,
        payment_method_id=pm.id,
        method_code=method_code,
        account_name=account_name,
        account_number=norm_number,
        account_number_hash=acc_hash,
        amount_units=amount_units,
        fee_units=fee_units,
        net_amount_units=net_units,
        status=WithdrawalStatus.PENDING.value,
        reserve_transaction_id=reserve_tx.id,
        user_confirmed=True,
        ip_address=ip_address,
    )
    db.session.add(wd)
    create_notification(
        user_id=user.id,
        notif_type=NotificationType.WITHDRAWAL_REQUESTED,
        title=f"Withdrawal Requested: {format_php(amount_units)}",
        message=(
            f"Your request {wd.reference_no} via {method_code.upper()} "
            f"({mask_account_number(norm_number)}) is pending administrator review. "
            "Funds are safely reserved in your wallet."
        ),
        link_url="/withdraw",
    )
    db.session.commit()
    return wd


def approve_withdrawal(withdrawal_id: uuid.UUID, admin_id: uuid.UUID, notes: str = "") -> Withdrawal:
    wd = db.session.get(Withdrawal, withdrawal_id)
    if not wd:
        raise WithdrawalError("Withdrawal not found.")
    if wd.status != WithdrawalStatus.PENDING.value:
        raise WithdrawalError(f"Only PENDING withdrawals can be approved (current: {wd.status}).")

    old_status = wd.status
    wd.status = WithdrawalStatus.APPROVED.value
    wd.reviewed_by_id = admin_id
    wd.reviewed_at = utcnow()
    if notes:
        wd.processing_notes = notes

    log_admin_action(
        admin_id=admin_id,
        action="withdrawal.approve",
        entity_type="withdrawal",
        entity_id=wd.id,
        old_value=old_status,
        new_value=wd.status,
    )
    create_notification(
        user_id=wd.user_id,
        notif_type=NotificationType.WITHDRAWAL_APPROVED,
        title=f"Withdrawal Approved: {wd.reference_no}",
        message=f"Your withdrawal of {format_php(wd.amount_units)} has been approved and queued for payout.",
        link_url="/withdraw",
    )
    db.session.commit()
    return wd


def mark_withdrawal_processing(withdrawal_id: uuid.UUID, admin_id: uuid.UUID, notes: str = "") -> tuple[Withdrawal, str]:
    wd = db.session.get(Withdrawal, withdrawal_id)
    if not wd:
        raise WithdrawalError("Withdrawal not found.")
    if wd.status not in {WithdrawalStatus.APPROVED.value, WithdrawalStatus.FAILED.value}:
        raise WithdrawalError(f"Cannot move withdrawal from {wd.status} to PROCESSING.")

    adapter = get_payout_adapter(wd.method_code)
    attempt_num = len(wd.payout_attempts) + 1
    result = adapter.initiate_payout(
        reference_no=wd.reference_no,
        account_name=wd.account_name,
        account_number=wd.account_number,
        net_amount_php=format_php(wd.net_amount_units, include_symbol=False),
    )

    db.session.add(
        PayoutAttempt(
            withdrawal_id=wd.id,
            attempt_number=attempt_num,
            provider_name=result.provider_name,
            provider_reference=result.provider_reference,
            status=result.status,
            request_payload_masked=f"{wd.method_code.upper()} {mask_account_number(wd.account_number)}",
            response_summary=result.message,
            initiated_by_id=admin_id,
        )
    )

    old_status = wd.status
    wd.status = WithdrawalStatus.PROCESSING.value
    wd.processing_notes = notes or result.message
    log_admin_action(
        admin_id=admin_id,
        action="withdrawal.processing",
        entity_type="withdrawal",
        entity_id=wd.id,
        old_value=old_status,
        new_value={"status": wd.status, "provider": result.provider_name, "configured": result.configured},
    )
    db.session.commit()
    return wd, result.message


def confirm_withdrawal_paid(
    withdrawal_id: uuid.UUID,
    admin_id: uuid.UUID,
    provider_reference: str,
    notes: str = "",
) -> Withdrawal:
    """Mark a withdrawal PAID ONLY after verified external payout confirmation reference is supplied."""
    wd = db.session.get(Withdrawal, withdrawal_id)
    if not wd:
        raise WithdrawalError("Withdrawal not found.")
    if wd.status not in {WithdrawalStatus.APPROVED.value, WithdrawalStatus.PROCESSING.value}:
        raise WithdrawalError(f"Cannot mark {wd.status} withdrawal as PAID.")
    provider_reference = (provider_reference or "").strip()
    if len(provider_reference) < 4:
        raise WithdrawalError("A verified external payment confirmation reference is required.")

    tx = finalize_withdrawal_paid(
        user_id=wd.user_id,
        amount_units=wd.amount_units,
        fee_units=wd.fee_units,
        description=f"Withdrawal paid {wd.reference_no} (ref: {provider_reference})",
        idempotency_key=f"wdpaid:{wd.id}",
        admin_id=admin_id,
        metadata={"withdrawal_id": str(wd.id), "provider_reference": provider_reference},
        commit=False,
    )
    old_status = wd.status
    wd.status = WithdrawalStatus.PAID.value
    wd.provider_reference = provider_reference
    wd.settlement_transaction_id = tx.id
    wd.paid_at = utcnow()
    if notes:
        wd.processing_notes = notes

    check_and_award_achievements(wd.user_id)
    log_admin_action(
        admin_id=admin_id,
        action="withdrawal.paid",
        entity_type="withdrawal",
        entity_id=wd.id,
        old_value=old_status,
        new_value={"status": wd.status, "provider_reference": provider_reference},
    )
    create_notification(
        user_id=wd.user_id,
        notif_type=NotificationType.WITHDRAWAL_PAID,
        title=f"Withdrawal Paid: {format_php(wd.net_amount_units)}",
        message=(
            f"Your withdrawal {wd.reference_no} has been verified paid via {wd.method_code.upper()}. "
            f"Confirmation ref: {provider_reference}."
        ),
        link_url="/withdraw",
    )
    db.session.commit()
    return wd


def reject_or_fail_withdrawal(
    withdrawal_id: uuid.UUID,
    admin_id: uuid.UUID,
    reason: str,
    mark_failed: bool = False,
) -> Withdrawal:
    """Reject or fail a withdrawal and return reserved funds via an immutable ledger reversal."""
    wd = db.session.get(Withdrawal, withdrawal_id)
    if not wd:
        raise WithdrawalError("Withdrawal not found.")
    allowed_statuses = {
        WithdrawalStatus.PENDING.value,
        WithdrawalStatus.APPROVED.value,
        WithdrawalStatus.PROCESSING.value,
    }
    if wd.status not in allowed_statuses:
        raise WithdrawalError(f"Cannot reject/fail a withdrawal with status {wd.status}.")

    reason = (reason or "").strip()
    if len(reason) < 4:
        raise WithdrawalError("A clear reason is required when rejecting or failing a withdrawal.")

    tx_type = TransactionType.WITHDRAWAL_REVERSAL if mark_failed else TransactionType.WITHDRAWAL_REJECTED
    new_status = WithdrawalStatus.FAILED.value if mark_failed else WithdrawalStatus.REJECTED.value

    tx = release_reserved_withdrawal(
        user_id=wd.user_id,
        amount_units=wd.amount_units,
        tx_type=tx_type,
        description=f"Withdrawal {new_status.lower()} {wd.reference_no}: {reason}",
        idempotency_key=f"wdrev:{wd.id}:{new_status}",
        admin_id=admin_id,
        metadata={"withdrawal_id": str(wd.id), "reason": reason},
        commit=False,
    )
    old_status = wd.status
    wd.status = new_status
    wd.rejection_reason = reason
    wd.settlement_transaction_id = tx.id
    wd.reviewed_by_id = admin_id
    wd.reviewed_at = utcnow()

    log_admin_action(
        admin_id=admin_id,
        action=f"withdrawal.{new_status.lower()}",
        entity_type="withdrawal",
        entity_id=wd.id,
        old_value=old_status,
        new_value={"status": new_status, "reason": reason},
    )
    create_notification(
        user_id=wd.user_id,
        notif_type=NotificationType.WITHDRAWAL_REJECTED,
        title=f"Withdrawal {new_status.title()}: {wd.reference_no}",
        message=(
            f"Your withdrawal {wd.reference_no} could not be completed ({reason}). "
            f"{format_php(wd.amount_units)} has been returned to your available wallet balance."
        ),
        link_url="/withdraw",
    )
    db.session.commit()
    return wd
