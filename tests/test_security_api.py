"""Phase 3 OWASP API & web security tests against FastAPI v1 service."""

from __future__ import annotations

import secrets

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.security.config import SecuritySettings


def _make_client(tmp_path, monkeypatch, **overrides):
    monkeypatch.setenv("MOCK_LLM", "1")
    settings = SecuritySettings(
        app_env="development",
        db_path=tmp_path / "api.db",
        local_storage_dir=tmp_path / "store",
        jwt_secret_key=secrets.token_urlsafe(48),
        encryption_master_key=secrets.token_bytes(32),
        api_rate_limit_per_min=overrides.get("api_rate_limit_per_min", 100),
        auth_rate_limit_per_min=overrides.get("auth_rate_limit_per_min", 50),
        max_request_bytes=overrides.get("max_request_bytes", 1024 * 1024),
        cookie_secure=False,
    )
    app = create_app(settings=settings)
    return TestClient(app)


def _register_and_login(client, email, password="StrongPassword123!", role="lawyer", org="OrgOne"):
    r = client.post("/api/v1/auth/register", json={"email": email, "password": password, "role": role, "org_name": org})
    assert r.status_code == 201, r.text
    lr = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert lr.status_code == 200, lr.text
    return lr.json()


def test_security_headers_correlation_id_and_health(tmp_path, monkeypatch):
    client = _make_client(tmp_path, monkeypatch)
    resp = client.get("/health", headers={"X-Correlation-ID": "valid-corr-123"})
    assert resp.status_code == 200
    assert resp.headers["X-Correlation-ID"] == "valid-corr-123"
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Referrer-Policy"] == "no-referrer"
    assert "default-src 'none'" in resp.headers["Content-Security-Policy"]
    assert resp.headers["Cache-Control"] == "no-store"

    # Malicious correlation ID is replaced
    evil = client.get("/health", headers={"X-Correlation-ID": "bad\nlog;inject"})
    assert evil.headers["X-Correlation-ID"] != "bad\nlog;inject"


def test_authz_idor_cross_tenant_and_mass_assignment(tmp_path, monkeypatch):
    client = _make_client(tmp_path, monkeypatch)

    # Unauthenticated request rejected
    assert client.get("/api/v1/documents").status_code == 401

    # Mass-assignment extra field rejected (extra='forbid')
    ma = client.post("/api/v1/auth/register", json={
        "email": "mass@example.com",
        "password": "StrongPassword123!",
        "is_admin": True,
    })
    assert ma.status_code == 422

    tok_a = _register_and_login(client, "alice@tenant-a.com", role="lawyer", org="TenantA")
    tok_b = _register_and_login(client, "mallory@tenant-b.com", role="client", org="TenantB")
    hdr_a = {"Authorization": f"Bearer {tok_a['access_token']}"}
    hdr_b = {"Authorization": f"Bearer {tok_b['access_token']}"}

    contract = b"SERVICE AGREEMENT. This contract binds the parties with unlimited liability and termination upon 30 days written notice."
    up = client.post(
        "/api/v1/documents",
        headers=hdr_a,
        files={"file": ("contract.txt", contract, "text/plain")},
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["document_id"]

    # Cross-tenant IDOR blocked on download, delete, PDF export, analyze, QA
    assert client.get(f"/api/v1/documents/{doc_id}/download", headers=hdr_b).status_code == 403
    assert client.get(f"/api/v1/documents/{doc_id}/export/pdf", headers=hdr_b).status_code == 403
    assert client.delete(f"/api/v1/documents/{doc_id}", headers=hdr_b).status_code == 403
    assert client.post(f"/api/v1/analyze/document/{doc_id}", headers=hdr_b, json={"mode": "both"}).status_code == 403
    assert client.post(f"/api/v1/analyze/qa/{doc_id}", headers=hdr_b, json={"question": "Liability?"}).status_code == 403

    # Non-admin cannot read audit logs
    assert client.get("/api/v1/admin/audit", headers=hdr_a).status_code == 403

    # Authorized owner CAN analyze, QA, and export PDF
    an = client.post(f"/api/v1/analyze/document/{doc_id}", headers=hdr_a, json={"mode": "both"})
    assert an.status_code == 200 and an.json()["is_legal"] is True
    qa = client.post(f"/api/v1/analyze/qa/{doc_id}", headers=hdr_a, json={"question": "Notice period?"})
    assert qa.status_code == 200 and qa.json()["answer"]
    pdf = client.get(f"/api/v1/documents/{doc_id}/export/pdf", headers=hdr_a)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")


def test_cookie_csrf_enforcement_and_sqli_safety(tmp_path, monkeypatch):
    client = _make_client(tmp_path, monkeypatch)
    tok = _register_and_login(client, "csrf@example.com", role="admin", org="CsrfOrg")

    # Cookie-only mutation WITHOUT X-CSRF-Token is blocked
    bad = client.post("/api/v1/admin/retention/purge")
    assert bad.status_code == 403

    # Cookie-only mutation WITH matching X-CSRF-Token succeeds
    good = client.post("/api/v1/admin/retention/purge", headers={"X-CSRF-Token": tok["csrf_token"]})
    assert good.status_code == 200

    # SQL injection attempt in login & audit filter is safely parameterized
    hdr = {"Authorization": f"Bearer {tok['access_token']}"}
    sqli = client.post("/api/v1/auth/login", json={"email": "' OR 1=1 --", "password": "x"})
    assert sqli.status_code == 401
    audit_resp = client.get("/api/v1/admin/audit", params={"event_type": "'; DROP TABLE audit_logs; --"}, headers=hdr)
    assert audit_resp.status_code == 200 and audit_resp.json()["events"] == []
    verify = client.get("/api/v1/admin/audit/verify", headers=hdr)
    assert verify.status_code == 200 and verify.json()["valid"] is True


def test_request_size_limit_and_rate_limiting(tmp_path, monkeypatch):
    client = _make_client(tmp_path, monkeypatch, max_request_bytes=1024, api_rate_limit_per_min=3)
    big = client.post("/api/v1/auth/login", content=b"x" * 2048, headers={"Content-Type": "application/json"})
    assert big.status_code == 413

    assert client.get("/ready").status_code == 200
    assert client.get("/ready").status_code == 200
    assert client.get("/ready").status_code == 429
