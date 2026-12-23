"""Security header, CSRF, SQLi, XSS, production configuration and health tests."""

import pytest

from app.config import ProductionConfig
from tests.conftest import login_client


def test_security_headers_present(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    csp = resp.headers.get("Content-Security-Policy", "")
    assert csp
    assert "unsafe-eval" not in csp
    assert "base-uri 'self'" in csp
    assert "form-action 'self'" in csp


def test_csrf_enforced_on_post(client):
    resp = client.post("/login", data={"identifier": "x", "password": "y"})
    assert resp.status_code == 400


def test_sqli_and_xss_safe(client, make_user):
    make_user(username="safeuser", email="safe@example.com")
    login_client(client, "safeuser")
    resp = client.get("/transactions?type=' OR '1'='1")
    assert resp.status_code == 200
    xss = client.get("/transactions?type=<script>alert(1)</script>")
    assert b"<script>alert(1)</script>" not in xss.data


def test_health_and_pwa_endpoints(client):
    h = client.get("/health")
    assert h.status_code == 200
    assert h.get_json()["status"] == "ok"
    assert client.get("/manifest.json").status_code == 200
    assert client.get("/sw.js").status_code == 200
    assert client.get("/offline").status_code == 200


def test_production_config_rejects_missing_secrets(monkeypatch):
    for name in (
        "SECRET_KEY", "TAP_SIGNING_SECRET", "WEBHOOK_SIGNING_SECRET",
        "DATABASE_URL", "REDIS_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="Missing required"):
        ProductionConfig.validate()


def test_production_config_rejects_short_or_placeholder_secrets(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "short")
    monkeypatch.setenv("TAP_SIGNING_SECRET", "t" * 64)
    monkeypatch.setenv("WEBHOOK_SIGNING_SECRET", "w" * 64)
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@db/app")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        ProductionConfig.validate()


def test_production_config_rejects_sqlite(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "s" * 64)
    monkeypatch.setenv("TAP_SIGNING_SECRET", "t" * 64)
    monkeypatch.setenv("WEBHOOK_SIGNING_SECRET", "w" * 64)
    monkeypatch.setenv("DATABASE_URL", "sqlite:///production.db")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    with pytest.raises(RuntimeError, match="SQLite"):
        ProductionConfig.validate()


def test_production_config_accepts_independent_secrets(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "s" * 64)
    monkeypatch.setenv("TAP_SIGNING_SECRET", "t" * 64)
    monkeypatch.setenv("WEBHOOK_SIGNING_SECRET", "w" * 64)
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:pass@db/app")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    ProductionConfig.validate()
