"""Tap-to-earn game engine tests: valid/invalid, daily limit, duplicate, expiry, signature."""

from datetime import timedelta
import pytest

from app.extensions import db
from app.services.game_service import (
    TapEngineError,
    compute_client_signature,
    create_tap_session,
    get_game_state,
    submit_manual_tap_batch,
)
from app.services.ledger_service import reconcile_wallet
from app.services.settings_service import update_setting
from app.utils.time_utils import utcnow


def test_valid_tap_batch_and_php_conversion(app, make_user):
    user, _ = make_user()
    sess = create_tap_session(user)
    sig = compute_client_signature(sess, 1, 25, "idem-tap-001")
    res = submit_manual_tap_batch(
        user=user,
        session_id=str(sess.id),
        sequence_number=1,
        tap_count=25,
        idempotency_key="idem-tap-001",
        signature=sig,
    )
    assert res["ok"] is True
    assert res["accepted_taps"] == 25
    assert res["earned_units"] == 25  # ₱0.0025
    assert res["earned_php"] == "₱0.0025"

    state = get_game_state(user.id)
    assert state["wallet_available_units"] == 25
    assert state["today_valid_taps"] == 25
    assert reconcile_wallet(user.id)["is_balanced"] is True


def test_invalid_signature_rejected_and_flagged(app, make_user):
    user, _ = make_user()
    sess = create_tap_session(user)
    with pytest.raises(TapEngineError, match="signature"):
        submit_manual_tap_batch(
            user=user,
            session_id=str(sess.id),
            sequence_number=1,
            tap_count=10,
            idempotency_key="idem-bad-sig",
            signature="0" * 64,
        )
    assert user.risk_score >= 20


def test_duplicate_request_prevented(app, make_user):
    user, _ = make_user()
    sess = create_tap_session(user)
    sig = compute_client_signature(sess, 1, 10, "idem-dup-001")
    first = submit_manual_tap_batch(
        user=user, session_id=str(sess.id), sequence_number=1,
        tap_count=10, idempotency_key="idem-dup-001", signature=sig,
    )
    second = submit_manual_tap_batch(
        user=user, session_id=str(sess.id), sequence_number=1,
        tap_count=10, idempotency_key="idem-dup-001", signature=sig,
    )
    assert first["accepted_taps"] == 10
    assert second.get("duplicate") is True
    assert get_game_state(user.id)["wallet_available_units"] == 10


def test_daily_limit_enforced(app, make_user):
    user, _ = make_user()
    update_setting("daily_tap_limit", "30")
    sess = create_tap_session(user)

    sig1 = compute_client_signature(sess, 1, 20, "idem-lim-1")
    r1 = submit_manual_tap_batch(
        user=user, session_id=str(sess.id), sequence_number=1,
        tap_count=20, idempotency_key="idem-lim-1", signature=sig1,
    )
    assert r1["accepted_taps"] == 20

    # Wait 1s conceptually; next batch tries 25 taps, only 10 remaining
    sig2 = compute_client_signature(sess, 2, 25, "idem-lim-2")
    r2 = submit_manual_tap_batch(
        user=user, session_id=str(sess.id), sequence_number=2,
        tap_count=25, idempotency_key="idem-lim-2", signature=sig2,
    )
    assert r2["accepted_taps"] == 10
    assert r2["rejected_taps"] == 15
    assert get_game_state(user.id)["remaining_daily_allowance"] == 0


def test_expired_session_rejected(app, make_user):
    user, _ = make_user()
    sess = create_tap_session(user)
    sess.expires_at = utcnow() - timedelta(minutes=5)
    db.session.commit()
    sig = compute_client_signature(sess, 1, 5, "idem-exp-1")
    with pytest.raises(TapEngineError, match="expired"):
        submit_manual_tap_batch(
            user=user, session_id=str(sess.id), sequence_number=1,
            tap_count=5, idempotency_key="idem-exp-1", signature=sig,
        )
