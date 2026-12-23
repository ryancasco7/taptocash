"""Authentication, verification, password reset, lockout, and RBAC access tests."""

from app.services.auth_service import (
    AuthError,
    authenticate_user,
    confirm_email_verification,
    create_password_reset_token,
    reset_password_with_token,
)
from tests.conftest import get_csrf_token, login_client


def test_registration_login_logout(client, app):
    csrf = get_csrf_token(client, "/register")
    resp = client.post(
        "/register",
        data={
            "username": "juan_test",
            "email": "juan@example.com",
            "password": "StrongPassword!1",
            "confirm_password": "StrongPassword!1",
            "accept_terms": "y",
            "csrf_token": csrf,
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "/dashboard" in resp.location

    dash = client.get("/dashboard")
    assert dash.status_code == 200
    assert b"juan_test" in dash.data

    csrf_out = get_csrf_token(client, "/dashboard")
    out = client.post("/logout", data={"csrf_token": csrf_out}, follow_redirects=False)
    assert out.status_code == 302

    # Unauthenticated access to dashboard redirects to login
    assert client.get("/dashboard").status_code == 302

    # Re-login works
    login_resp = login_client(client, "juan@example.com", "StrongPassword!1")
    assert login_resp.status_code == 302
    assert "/dashboard" in login_resp.location


def test_duplicate_username_email_and_weak_password(app, make_user):
    make_user(username="alice", email="alice@example.com")
    import pytest
    from app.services.auth_service import register_user

    with pytest.raises(AuthError):
        register_user(
            username="alice", email="alice2@example.com",
            password="StrongPassword!1", confirm_password="StrongPassword!1",
        )
    with pytest.raises(AuthError):
        register_user(
            username="alice2", email="alice@example.com",
            password="StrongPassword!1", confirm_password="StrongPassword!1",
        )
    with pytest.raises(AuthError):
        register_user(
            username="bob", email="bob@example.com",
            password="weak", confirm_password="weak",
        )


def test_email_verification_and_password_reset(app, make_user):
    user, token = make_user(username="verif_u", email="verif@example.com", email_verified=False)
    assert not user.email_verified
    confirm_email_verification(token)
    assert user.email_verified

    reset_tok = create_password_reset_token("verif@example.com")
    assert reset_tok is not None
    reset_password_with_token(reset_tok, "NewStrong!234", "NewStrong!234")
    auth_u = authenticate_user("verif@example.com", "NewStrong!234")
    assert auth_u.id == user.id


def test_account_lockout_after_failed_attempts(app, make_user):
    user, _ = make_user(username="lockme", email="lockme@example.com")
    import pytest
    for _ in range(5):
        with pytest.raises(AuthError):
            authenticate_user("lockme", "WrongPass!99")
    assert user.is_locked
    with pytest.raises(AuthError, match="locked"):
        authenticate_user("lockme", "StrongPassword!1")
