"""Policy-gated advertising provider abstraction and revenue reporting service.

CRITICAL POLICY:
    - Never assume an advertising network allows cash-rewarded placements.
    - A provider or placement can ONLY be activated once ``written_policy_confirmed``
      is True and ``approval_status`` is ``approved``.
    - Estimated revenue is NEVER counted as confirmed cash availability.
    - ClickerBots NEVER interact with advertising placements.
"""

import uuid
from datetime import date

from sqlalchemy import func

from app.constants import AdApprovalStatus, AdRevenuePaymentStatus
from app.extensions import db
from app.models.advertising import (
    AdvertisingPlacement,
    AdvertisingProvider,
    AdvertisingRevenue,
)
from app.services.audit_service import log_admin_action
from app.services.ledger_service import record_received_ad_revenue
from app.utils.time_utils import utcnow


class AdPolicyError(Exception):
    """Raised when trying to activate an unapproved advertising provider or placement."""


def can_activate_provider(provider: AdvertisingProvider) -> tuple[bool, str]:
    if not provider.written_policy_confirmed:
        return False, "Written provider policy approval for TapCash's cash-rewards model must be confirmed first."
    if provider.approval_status != AdApprovalStatus.APPROVED.value:
        return False, f"Provider approval status must be 'approved' (current: {provider.approval_status})."
    return True, ""


def set_provider_approval(
    provider_id: uuid.UUID,
    *,
    approval_status: str,
    written_policy_confirmed: bool,
    is_active: bool,
    policy_reference_url: str | None,
    policy_notes: str | None,
    admin_id: uuid.UUID,
) -> AdvertisingProvider:
    provider = db.session.get(AdvertisingProvider, provider_id)
    if not provider:
        raise AdPolicyError("Advertising provider not found.")

    if is_active and (not written_policy_confirmed or approval_status != AdApprovalStatus.APPROVED.value):
        raise AdPolicyError(
            "Cannot activate provider without confirmed written policy approval and APPROVED status."
        )

    old_val = {
        "approval_status": provider.approval_status,
        "written_policy_confirmed": provider.written_policy_confirmed,
        "is_active": provider.is_active,
    }
    provider.approval_status = approval_status
    provider.written_policy_confirmed = written_policy_confirmed
    provider.is_active = is_active
    provider.policy_reference_url = policy_reference_url
    provider.policy_notes = policy_notes
    if approval_status == AdApprovalStatus.APPROVED.value and written_policy_confirmed:
        provider.approved_by_id = admin_id
        provider.approved_at = utcnow()

    log_admin_action(
        admin_id=admin_id,
        action="ad_provider.update_policy",
        entity_type="advertising_provider",
        entity_id=provider.id,
        old_value=old_val,
        new_value={
            "approval_status": approval_status,
            "written_policy_confirmed": written_policy_confirmed,
            "is_active": is_active,
        },
    )
    db.session.commit()
    return provider


def get_active_approved_placements(screen_location: str | None = None) -> list[AdvertisingPlacement]:
    """Return ONLY placements belonging to explicitly approved and active providers."""
    q = (
        db.session.query(AdvertisingPlacement)
        .join(AdvertisingProvider)
        .filter(
            AdvertisingProvider.is_active.is_(True),
            AdvertisingProvider.written_policy_confirmed.is_(True),
            AdvertisingProvider.approval_status == AdApprovalStatus.APPROVED.value,
            AdvertisingPlacement.is_active.is_(True),
        )
    )
    if screen_location:
        q = q.filter(AdvertisingPlacement.screen_location == screen_location)
    return q.all()


def record_ad_revenue_report(
    *,
    provider_id: uuid.UUID,
    placement_id: uuid.UUID | None,
    report_date: date,
    impressions: int,
    estimated_units: int,
    finalized_units: int,
    received_units: int,
    payment_status: str,
    reference_no: str | None,
    notes: str | None,
    admin_id: uuid.UUID,
) -> AdvertisingRevenue:
    """Record ad revenue distinguishing estimated, finalized, and received funds.

    Only ``received_units`` with status ``received`` are posted to the financial ledger.
    """
    provider = db.session.get(AdvertisingProvider, provider_id)
    if not provider:
        raise AdPolicyError("Advertising provider not found.")

    if payment_status == AdRevenuePaymentStatus.RECEIVED.value and received_units <= 0:
        raise AdPolicyError("Received revenue amount must be positive when status is RECEIVED.")

    entry = AdvertisingRevenue(
        provider_id=provider.id,
        placement_id=placement_id,
        report_month=report_date.strftime("%Y-%m"),
        report_date=report_date,
        impressions=max(0, int(impressions)),
        estimated_units=max(0, int(estimated_units)),
        finalized_units=max(0, int(finalized_units)),
        received_units=max(0, int(received_units)),
        payment_status=payment_status,
        received_at=utcnow() if payment_status == AdRevenuePaymentStatus.RECEIVED.value else None,
        reference_no=reference_no,
        notes=notes,
        recorded_by_id=admin_id,
    )
    db.session.add(entry)
    db.session.flush()

    if payment_status == AdRevenuePaymentStatus.RECEIVED.value and received_units > 0:
        tx = record_received_ad_revenue(
            amount_units=received_units,
            description=f"Received ad revenue: {provider.name} ({report_date.isoformat()})",
            idempotency_key=f"adrev:{entry.id}",
            admin_id=admin_id,
            metadata={"provider": provider.code, "reference_no": reference_no},
            commit=False,
        )
        entry.ledger_transaction_id = tx.id

    log_admin_action(
        admin_id=admin_id,
        action="ad_revenue.record",
        entity_type="advertising_revenue",
        entity_id=entry.id,
        new_value={
            "provider": provider.code,
            "payment_status": payment_status,
            "estimated_units": estimated_units,
            "finalized_units": finalized_units,
            "received_units": received_units,
        },
    )
    db.session.commit()
    return entry


def get_ad_revenue_summary() -> dict:
    est, fin, rec = (
        db.session.query(
            func.coalesce(func.sum(AdvertisingRevenue.estimated_units), 0),
            func.coalesce(func.sum(AdvertisingRevenue.finalized_units), 0),
            func.coalesce(func.sum(AdvertisingRevenue.received_units), 0),
        )
        .one()
    )
    by_provider = (
        db.session.query(
            AdvertisingProvider.name,
            func.coalesce(func.sum(AdvertisingRevenue.estimated_units), 0),
            func.coalesce(func.sum(AdvertisingRevenue.finalized_units), 0),
            func.coalesce(func.sum(AdvertisingRevenue.received_units), 0),
        )
        .outerjoin(AdvertisingRevenue, AdvertisingRevenue.provider_id == AdvertisingProvider.id)
        .group_by(AdvertisingProvider.name)
        .all()
    )
    by_month = (
        db.session.query(
            AdvertisingRevenue.report_month,
            func.coalesce(func.sum(AdvertisingRevenue.estimated_units), 0),
            func.coalesce(func.sum(AdvertisingRevenue.finalized_units), 0),
            func.coalesce(func.sum(AdvertisingRevenue.received_units), 0),
        )
        .group_by(AdvertisingRevenue.report_month)
        .order_by(AdvertisingRevenue.report_month.desc())
        .limit(12)
        .all()
    )
    return {
        "estimated_units": int(est),
        "finalized_units": int(fin),
        "received_units": int(rec),
        "unpaid_units": max(0, int(fin) - int(rec)),
        "by_provider": [
            {"name": r[0], "estimated": int(r[1]), "finalized": int(r[2]), "received": int(r[3])}
            for r in by_provider
        ],
        "by_month": [
            {"month": r[0], "estimated": int(r[1]), "finalized": int(r[2]), "received": int(r[3])}
            for r in by_month
        ],
    }
