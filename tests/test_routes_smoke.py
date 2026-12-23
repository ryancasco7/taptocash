"""Smoke tests ensuring every public, user, and admin page renders cleanly without errors."""

from app.constants import UserRole
from tests.conftest import enable_and_verify_admin_mfa, login_client


def test_all_public_pages_render(client):
    for path in ["/", "/about", "/how-it-works", "/faq", "/terms", "/privacy", "/disclosures", "/support-info", "/offline", "/login", "/register", "/auth/forgot-password"]:
        resp = client.get(path)
        assert resp.status_code == 200, f"Public route {path} returned {resp.status_code}"


def test_all_user_pages_render(client, make_user):
    make_user(username="u_smoke", email="u_smoke@example.com")
    login_client(client, "u_smoke")
    for path in [
        "/dashboard", "/game", "/wallet", "/transactions", "/withdraw",
        "/bots", "/my-bots", "/referrals", "/missions", "/achievements",
        "/notifications", "/profile", "/settings", "/support",
    ]:
        resp = client.get(path)
        assert resp.status_code == 200, f"User route {path} returned {resp.status_code}"


def test_all_admin_pages_render(client, app, make_user):
    admin, _ = make_user(username="adm_smoke", email="adm_smoke@example.com", role=UserRole.SUPER_ADMIN.value)
    login_client(client, "adm_smoke")
    enable_and_verify_admin_mfa(app, client, admin)
    for path in [
        "/admin/", "/admin/users", f"/admin/users/{admin.id}", "/admin/taps",
        "/admin/wallets", "/admin/withdrawals", "/admin/bots", "/admin/referrals",
        "/admin/missions", "/admin/ads", "/admin/finance", "/admin/fraud",
        "/admin/settings", "/admin/admins", "/admin/audit-logs",
    ]:
        resp = client.get(path)
        assert resp.status_code == 200, f"Admin route {path} returned {resp.status_code}"
