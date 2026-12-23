"""Admin RBAC, MFA enforcement, and audit log tests."""

from app.constants import UserRole
from app.extensions import db
from app.models.system import AdminLog
from app.services.settings_service import update_setting
from tests.conftest import enable_and_verify_admin_mfa, login_client


def test_ordinary_user_blocked_from_admin(client, make_user):
    make_user(username="normal", email="normal@example.com")
    login_client(client, "normal")
    assert client.get("/admin/").status_code == 403
    assert client.get("/admin/settings").status_code == 403
    assert client.get("/admin/withdrawals").status_code == 403


def test_admin_requires_mfa_when_enabled(client, app, make_user):
    admin, _ = make_user(username="boss", email="boss@example.com", role=UserRole.SUPER_ADMIN.value)
    login_client(client, "boss")
    # Without MFA setup, redirected to mfa_setup
    resp = client.get("/admin/", follow_redirects=False)
    assert resp.status_code == 302
    assert "/auth/mfa/setup" in resp.location

    # Once MFA enrolled & verified, access granted
    enable_and_verify_admin_mfa(app, client, admin)
    assert client.get("/admin/").status_code == 200
    assert client.get("/admin/finance").status_code == 200
    assert client.get("/admin/settings").status_code == 200


def test_support_admin_cannot_access_finance_or_settings(client, app, make_user):
    sup, _ = make_user(username="sup1", email="sup1@example.com", role=UserRole.SUPPORT_ADMIN.value)
    login_client(client, "sup1")
    enable_and_verify_admin_mfa(app, client, sup)
    assert client.get("/admin/users").status_code == 200
    # Redirected due to missing permission
    assert client.get("/admin/settings").status_code == 302
    assert client.get("/admin/finance").status_code == 302


def test_setting_change_creates_audit_log(app, make_user):
    admin, _ = make_user(username="audadm", email="aud@example.com", role=UserRole.SUPER_ADMIN.value)
    update_setting("daily_tap_limit", "12000", admin_id=admin.id)
    log = db.session.query(AdminLog).filter_by(action="setting.update", entity_id="daily_tap_limit").first()
    assert log is not None
    assert log.new_value == "12000"
