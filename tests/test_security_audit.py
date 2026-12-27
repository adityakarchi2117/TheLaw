"""Phase 6 & 7 tests: tamper-evident audit hash chain, scrubbing, alerts, mocked S3 KMS."""

from __future__ import annotations

import secrets
from unittest.mock import MagicMock

import pytest

from src.security.audit import AuditLogger, scrub_details
from src.security.config import SecuritySettings
from src.security.database import SecurityDatabase
from src.security.storage import HardenedS3Storage


def test_audit_scrubs_secrets_and_contracts():
    dirty = {
        "password": "MySecretPassword1!",
        "api_key": "gsk_1234567890abcdef",
        "contract_text": "Confidential merger details",
        "note": "Bearer eyJhbGciOiJIUzI1NiJ9.abcdefghijkl.mnopqrstuvwxyz",
        "safe_field": "ok",
    }
    clean = scrub_details(dirty)
    assert clean["password"] == "[REDACTED]"
    assert clean["api_key"] == "[REDACTED]"
    assert clean["contract_text"] == "[REDACTED]"
    assert "eyJhbGci" not in clean["note"]
    assert clean["safe_field"] == "ok"


def test_audit_hash_chain_detects_tampering(tmp_path):
    db = SecurityDatabase(tmp_path / "audit.db")
    audit = AuditLogger(db)
    audit.log("auth.login_success", actor_id="u1", org_id="o1")
    audit.log("doc.upload", actor_id="u1", org_id="o1", resource_type="document", resource_id="d1")
    audit.log("authz.cross_tenant_attempt", outcome="denied", actor_id="u2", org_id="o2", resource_id="d1")

    valid, bad_seq, total = audit.verify_chain()
    assert valid is True and bad_seq is None and total == 3
    assert any(a["rule"] == "cross_tenant_probe" for a in audit.detect_suspicious_activity())

    # Tamper with row 2 outcome directly in SQLite
    with db.transaction() as conn:
        conn.execute("UPDATE audit_logs SET outcome = 'tampered' WHERE seq = 2")

    valid2, bad_seq2, _ = audit.verify_chain()
    assert valid2 is False and bad_seq2 == 2


def test_hardened_s3_storage_uses_kms_and_bounded_presigned_url():
    settings = SecuritySettings(
        s3_bucket_name="thelaw-prod-docs",
        kms_key_id="arn:aws:kms:ap-south-1:111122223333:key/test",
        encryption_master_key=secrets.token_bytes(32),
        presigned_url_ttl_seconds=300,
    )
    mock_s3 = MagicMock()
    mock_s3.generate_presigned_url.return_value = "https://signed.example/doc"
    store = HardenedS3Storage(settings, s3_client=mock_s3)

    store.put_encrypted("tenants/org-a/docs/d1/file.enc", b"confidential")
    kwargs = mock_s3.put_object.call_args.kwargs
    assert kwargs["ServerSideEncryption"] == "aws:kms"
    assert kwargs["SSEKMSKeyId"] == settings.kms_key_id
    assert b"confidential" not in kwargs["Body"]

    # Oversized TTL request is capped at default_ttl (300s)
    url = store.create_download_url("tenants/org-a/docs/d1/file.enc", expires_in=86400)
    assert url == "https://signed.example/doc"
    assert mock_s3.generate_presigned_url.call_args.kwargs["ExpiresIn"] == 300

    # Path traversal rejected
    with pytest.raises(ValueError):
        store.put_encrypted("tenants/../secret.enc", b"x")
