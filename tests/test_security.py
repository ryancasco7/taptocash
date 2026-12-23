"""Security header, CSRF, SQLi, XSS, and health check tests."""

from tests.conftest import login_client


def test_security_headers_present(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert "Content-Security-Policy" in resp.headers


def test_csrf_enforced_on_post(client):
    resp = client.post("/login", data={"identifier": "x", "password": "y"})
    assert resp.status_code == 400


def test_sqli_and_xss_safe(client, make_user):
    make_user(username="safeuser", email="safe@example.com")
    login_client(client, "safeuser")
    # SQLi attempt in transaction type filter
    resp = client.get("/transactions?type=' OR '1'='1")
    assert resp.status_code == 200
    # XSS payload in query param is not reflected unescaped
    xss = client.get("/transactions?type=<script>alert(1)</script>")
    assert b"<script>alert(1)</script>" not in xss.data


def test_health_and_pwa_endpoints(client):
    h = client.get("/health")
    assert h.status_code == 200
    assert h.get_json()["status"] == "ok"
    assert client.get("/manifest.json").status_code == 200
    assert client.get("/sw.js").status_code == 200
    assert client.get("/offline").status_code == 200
