"""Shared pytest fixtures for TapCash automated test suite."""

import re
import pytest
import pyotp

from app import create_app
from app.constants import UserRole
from app.extensions import db as _db
from app.services.auth_service import register_user
from app.services.bot_service import ensure_default_bots
from app.services.ledger_service import ensure_system_accounts
from app.services.mission_service import ensure_default_missions_and_achievements
from app.services.settings_service import ensure_default_settings


@pytest.fixture()
def app():
    application = create_app("testing")
    with application.app_context():
        _db.create_all()
        ensure_system_accounts()
        ensure_default_settings()
        ensure_default_bots()
        ensure_default_missions_and_achievements()
        yield application
        _db.session.remove()
        _db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def make_user(app):
    def _make(
        username="player1",
        email="player1@example.com",
        password="StrongPassword!1",
        referral_code=None,
        role=UserRole.USER.value,
        email_verified=True,
    ):
        user, token = register_user(
            username=username,
            email=email,
            password=password,
            confirm_password=password,
            referral_code=referral_code,
            role=role,
            email_verified=email_verified,
            ip_address="203.0.113.10",
        )
        return user, token
    return _make


def get_csrf_token(client, url="/login") -> str:
    resp = client.get(url)
    html = resp.get_data(as_text=True)
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    if m:
        return m.group(1)
    m = re.search(r'meta name="csrf-token" content="([^"]+)"', html)
    return m.group(1) if m else ""


def login_client(client, identifier, password="StrongPassword!1"):
    csrf = get_csrf_token(client, "/login")
    return client.post(
        "/login",
        data={"identifier": identifier, "password": password, "csrf_token": csrf},
        follow_redirects=False,
    )


def enable_and_verify_admin_mfa(app, client, user):
    secret = pyotp.random_base32()
    user.mfa_secret = secret
    user.mfa_enabled = True
    _db.session.commit()
    with client.session_transaction() as sess:
        sess["mfa_verified_for"] = str(user.id)
    return secret
