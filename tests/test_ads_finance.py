"""Policy-gated advertising and financial formula tests."""

import pytest

from app.constants import AdApprovalStatus, AdRevenuePaymentStatus, TransactionType, UserRole
from app.extensions import db
from app.models.advertising import AdvertisingProvider
from app.services.ad_service import (
    AdPolicyError,
    record_ad_revenue_report,
    set_provider_approval,
)
from app.services.finance_service import get_financial_overview
from app.services.ledger_service import credit_user_reward, verify_global_ledger_balance
from app.utils.time_utils import manila_today


def test_ad_provider_requires_written_policy_confirmation(app, make_user):
    admin, _ = make_user(username="adadmin", email="adadmin@example.com", role=UserRole.SUPER_ADMIN.value)
    p = AdvertisingProvider(name="TestNet", code="testnet")
    db.session.add(p)
    db.session.commit()

    # Cannot activate without written policy confirmed
    with pytest.raises(AdPolicyError):
        set_provider_approval(
            p.id,
            approval_status=AdApprovalStatus.APPROVED.value,
            written_policy_confirmed=False,
            is_active=True,
            policy_reference_url="",
            policy_notes="",
            admin_id=admin.id,
        )

    # Confirming allows activation
    set_provider_approval(
        p.id,
        approval_status=AdApprovalStatus.APPROVED.value,
        written_policy_confirmed=True,
        is_active=True,
        policy_reference_url="https://example.com/policy",
        policy_notes="Written approval confirmed.",
        admin_id=admin.id,
    )
    assert p.is_active is True


def test_estimated_vs_received_ad_revenue_and_net_result(app, make_user):
    admin, _ = make_user(username="finadm", email="finadm@example.com", role=UserRole.SUPER_ADMIN.value)
    user, _ = make_user(username="earner", email="earner@example.com")
    p = AdvertisingProvider(name="ApprovedNet", code="approvednet")
    db.session.add(p)
    db.session.commit()

    # Estimated ad revenue must NOT increase net operating result or cash reserve
    record_ad_revenue_report(
        provider_id=p.id, placement_id=None, report_date=manila_today(),
        impressions=1000, estimated_units=500_000, finalized_units=0, received_units=0,
        payment_status=AdRevenuePaymentStatus.ESTIMATED.value,
        reference_no=None, notes="Estimate only", admin_id=admin.id,
    )
    ov1 = get_financial_overview()
    assert ov1["estimated_ad_revenue_units"] == 500_000
    assert ov1["received_ad_revenue_units"] == 0
    assert ov1["net_operating_result_units"] == 0

    # Received ad revenue IS posted to ledger and counts toward net result
    record_ad_revenue_report(
        provider_id=p.id, placement_id=None, report_date=manila_today(),
        impressions=1000, estimated_units=0, finalized_units=400_000, received_units=400_000,
        payment_status=AdRevenuePaymentStatus.RECEIVED.value,
        reference_no="REM-123", notes="Bank transfer received", admin_id=admin.id,
    )
    credit_user_reward(
        user_id=user.id, amount_units=100_000, tx_type=TransactionType.TAP_REWARD,
        description="Tap rewards", idempotency_key="fin-tap-1", commit=True,
    )
    ov2 = get_financial_overview()
    assert ov2["received_ad_revenue_units"] == 400_000
    assert ov2["total_rewards_issued_units"] == 100_000
    assert ov2["net_operating_result_units"] == 300_000
    assert verify_global_ledger_balance()["is_balanced"] is True
