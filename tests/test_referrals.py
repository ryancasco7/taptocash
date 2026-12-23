"""One-level referral system and milestone payout tests."""

from app.extensions import db
from app.models.referrals import Referral
from app.models.user import UserProfile
from app.services.ledger_service import ensure_user_wallet, reconcile_wallet
from app.services.referral_service import (
    create_referral_relationship,
    evaluate_referral_milestones,
)


def test_referral_milestones_paid_exactly_once(app, make_user):
    referrer, _ = make_user(username="ref_master", email="ref@example.com")
    invitee, _ = make_user(
        username="invitee1", email="inv1@example.com", referral_code=referrer.referral_code
    )
    # Registration alone gives ₱0.00
    assert ensure_user_wallet(referrer.id).available_balance_units == 0

    # Simulate 1,000 cumulative valid taps -> Milestone 1 (₱1.00 = 10,000 units)
    prof = db.session.query(UserProfile).filter_by(user_id=invitee.id).one()
    prof.lifetime_taps = 1_000
    db.session.flush()
    awarded1 = evaluate_referral_milestones(invitee.id)
    db.session.commit()
    assert len(awarded1) == 1
    assert ensure_user_wallet(referrer.id).available_balance_units == 10_000

    # Re-evaluating must NOT double pay
    assert evaluate_referral_milestones(invitee.id) == []
    assert ensure_user_wallet(referrer.id).available_balance_units == 10_000

    # Simulate 10,000 cumulative valid taps -> Milestone 2 (₱2.00 = 20,000 units; total ₱3.00)
    prof.lifetime_taps = 10_000
    db.session.flush()
    awarded2 = evaluate_referral_milestones(invitee.id)
    db.session.commit()
    assert len(awarded2) == 1
    assert ensure_user_wallet(referrer.id).available_balance_units == 30_000
    assert evaluate_referral_milestones(invitee.id) == []
    assert reconcile_wallet(referrer.id)["is_balanced"] is True


def test_self_referral_rejected(app, make_user):
    u, _ = make_user()
    res = create_referral_relationship(referrer=u, referred_user=u, referral_code_used=u.referral_code)
    assert res is None
    assert db.session.query(Referral).count() == 0
