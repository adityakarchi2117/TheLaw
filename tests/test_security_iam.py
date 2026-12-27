"""Phase 2 security tests: Argon2id, JWT lifecycle, RBAC, lockout, and tenant isolation."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from src.security.audit import AuditLogger
from src.security.config import SecuritySettings
from src.security.database import SecurityDatabase
from src.security.documents import DocumentService
from src.security.iam import (
    AccessControl,
    AuthenticationError,
    AuthorizationError,
    AuthService,
    ConflictError,
    RateLimitError,
    SecurityError,
)
from src.security.storage import EncryptedLocalStorage


def _make_stack(tmp_path, **overrides):
    settings = SecuritySettings(
        db_path=tmp_path / "sec.db",
        local_storage_dir=tmp_path / "store",
        jwt_secret_key=secrets.token_urlsafe(48),
        encryption_master_key=secrets.token_bytes(32),
        auth_rate_limit_per_min=overrides.get("auth_rate_limit_per_min", 20),
        max_failed_logins=overrides.get("max_failed_logins", 3),
        lockout_minutes=15,
    )
    db = SecurityDatabase(settings.db_path)
    audit = AuditLogger(db)
    auth = AuthService(db, audit, settings)
    access = AccessControl(db, audit)
    storage = EncryptedLocalStorage(settings.local_storage_dir, settings.encryption_master_key)
    docs = DocumentService(db, storage, access, audit, settings)
    return settings, db, audit, auth, access, docs


def test_argon2id_hashing_and_weak_password_rejected(tmp_path):
    _, db, _, auth, _, _ = _make_stack(tmp_path)
    with pytest.raises(SecurityError):
        auth.register_user("weak@example.com", "short1A")

    u = auth.register_user("alice@firm-a.com", "StrongPass123!")
    with db.transaction() as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (u["user_id"],)).fetchone()
    assert row["password_hash"].startswith("$argon2id$")
    assert "StrongPass123!" not in row["password_hash"]


def test_jwt_access_expiry_logout_and_refresh_rotation_reuse(tmp_path):
    settings, _, audit, auth, _, _ = _make_stack(tmp_path)
    auth.register_user("bob@firm-a.com", "StrongPass123!", role="lawyer")

    pair1 = auth.authenticate("bob@firm-a.com", "StrongPass123!")
    principal = auth.verify_access_token(pair1["access_token"])
    assert principal.role == "lawyer"

    # Expired token rejected
    expired_tok = jwt.encode(
        {
            "sub": principal.user_id,
            "org_id": principal.org_id,
            "jti": "exp-jti",
            "typ": "access",
            "exp": int((datetime.now(timezone.utc) - timedelta(seconds=10)).timestamp()),
        },
        settings.jwt_secret_key,
        algorithm="HS256",
    )
    with pytest.raises(AuthenticationError):
        auth.verify_access_token(expired_tok)

    # Rotate refresh token
    pair2 = auth.refresh(pair1["refresh_token"])
    assert pair2["refresh_token"] != pair1["refresh_token"]

    # Replaying old refresh token triggers reuse detection & revokes active session!
    with pytest.raises(AuthenticationError, match="reuse"):
        auth.refresh(pair1["refresh_token"])
    with pytest.raises(AuthenticationError):
        auth.refresh(pair2["refresh_token"])
    assert any(a["rule"] == "refresh_token_replay" for a in audit.detect_suspicious_activity())

    # Logout revokes access token immediately
    pair3 = auth.authenticate("bob@firm-a.com", "StrongPass123!")
    auth.logout(pair3["access_token"], pair3["refresh_token"])
    with pytest.raises(AuthenticationError, match="revoked"):
        auth.verify_access_token(pair3["access_token"])


def test_account_lockout_and_auth_rate_limit(tmp_path):
    _, _, audit, auth, _, _ = _make_stack(tmp_path, max_failed_logins=3, auth_rate_limit_per_min=5)
    auth.register_user("victim@firm-a.com", "StrongPass123!")

    for _ in range(3):
        with pytest.raises(AuthenticationError):
            auth.authenticate("victim@firm-a.com", "WrongPass999!", client_ip="10.0.0.1")

    # Account is now locked even with right password
    with pytest.raises(AuthenticationError, match="locked"):
        auth.authenticate("victim@firm-a.com", "StrongPass123!", client_ip="10.0.0.2")
    assert any(a["rule"] == "brute_force_risk" for a in audit.detect_suspicious_activity())

    # Rate limit trips once max_requests (5) per minute is exceeded
    with pytest.raises(AuthenticationError):
        auth.authenticate("victim@firm-a.com", "WrongPass999!", client_ip="10.0.0.2")
    with pytest.raises(RateLimitError):
        auth.authenticate("victim@firm-a.com", "WrongPass999!", client_ip="10.0.0.2")


def test_rbac_cross_tenant_isolation_and_document_sharing(tmp_path):
    _, _, audit, auth, access, docs = _make_stack(tmp_path)

    org_a = auth.create_org("Firm A")
    org_b = auth.create_org("Firm B")

    admin_a = auth.register_user("admin@a.com", "StrongPass123!", role="admin", org_id=org_a)
    lawyer_a = auth.register_user("lawyer@a.com", "StrongPass123!", role="lawyer", org_id=org_a)
    client_a = auth.register_user("client@a.com", "StrongPass123!", role="client", org_id=org_a)
    admin_b = auth.register_user("admin@b.com", "StrongPass123!", role="admin", org_id=org_b, actor=None)

    p_lawyer_a = auth.verify_access_token(auth.authenticate("lawyer@a.com", "StrongPass123!")["access_token"])
    p_client_a = auth.verify_access_token(auth.authenticate("client@a.com", "StrongPass123!")["access_token"])
    p_admin_a = auth.verify_access_token(auth.authenticate("admin@a.com", "StrongPass123!")["access_token"])
    p_admin_b = auth.verify_access_token(auth.authenticate("admin@b.com", "StrongPass123!")["access_token"])

    # Non-admin cannot create another admin
    with pytest.raises(AuthorizationError):
        auth.register_user("evil@a.com", "StrongPass123!", role="admin", org_id=org_a, actor=p_lawyer_a)

    # Lawyer A uploads a contract
    doc = docs.upload(p_lawyer_a, "nda.txt", b"This Agreement is confidential between parties.")
    doc_id = doc["document_id"]

    # Client A cannot access before explicit share
    with pytest.raises(AuthorizationError):
        docs.download(p_client_a, doc_id)

    # Cross-tenant admin B CANNOT read or delete org A's document
    with pytest.raises(AuthorizationError):
        docs.download(p_admin_b, doc_id)
    assert docs.list_documents(p_admin_b) == []
    assert any(a["rule"] == "cross_tenant_probe" for a in audit.detect_suspicious_activity(org_id=org_b))

    # Cross-tenant sharing blocked
    with pytest.raises(AuthorizationError):
        access.share_document(p_lawyer_a, doc_id, admin_b["user_id"], "read")

    # Same-org explicit share grants read, NOT delete
    access.share_document(p_lawyer_a, doc_id, client_a["user_id"], "read")
    _, content = docs.download(p_client_a, doc_id)
    assert b"confidential" in content
    with pytest.raises(AuthorizationError):
        docs.delete(p_client_a, doc_id)

    # Duplicate email prevented
    with pytest.raises(ConflictError):
        auth.register_user("lawyer@a.com", "StrongPass123!")

    # Same-org admin CAN list & delete
    assert len(docs.list_documents(p_admin_a)) == 1
    docs.delete(p_admin_a, doc_id)
    assert docs.list_documents(p_admin_a) == []
