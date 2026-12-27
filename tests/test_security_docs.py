"""Phase 4 security tests: file validation, zip bombs, encryption, PII, malware, retention."""

from __future__ import annotations

import io
import secrets
import zipfile
from datetime import datetime, timedelta, timezone

import pytest

from src.security.audit import AuditLogger
from src.security.config import SecuritySettings
from src.security.database import SecurityDatabase
from src.security.documents import (
    DocumentService,
    MalwareScanner,
    detect_and_validate_signature,
    sanitize_filename,
)
from src.security.iam import AccessControl, AuthService, ConflictError, SecurityError
from src.security.pii import PIIService
from src.security.storage import AES256EnvelopeCipher, EncryptedLocalStorage


class _FakeDirtyScanner(MalwareScanner):
    def scan(self, data: bytes):
        if b"EICAR" in data:
            return False, "EICAR-TEST-SIG"
        return True, "clean"


def _make_docs(tmp_path, scanner=None, max_upload_bytes=1024 * 1024):
    settings = SecuritySettings(
        db_path=tmp_path / "docs.db",
        local_storage_dir=tmp_path / "store",
        jwt_secret_key=secrets.token_urlsafe(48),
        encryption_master_key=secrets.token_bytes(32),
        max_upload_bytes=max_upload_bytes,
    )
    db = SecurityDatabase(settings.db_path)
    audit = AuditLogger(db)
    auth = AuthService(db, audit, settings)
    access = AccessControl(db, audit)
    storage = EncryptedLocalStorage(settings.local_storage_dir, settings.encryption_master_key)
    svc = DocumentService(db, storage, access, audit, settings, scanner=scanner)
    auth.register_user("owner@org.com", "StrongPass123!", role="admin", org_name="Org")
    p = auth.verify_access_token(auth.authenticate("owner@org.com", "StrongPass123!")["access_token"])
    return db, storage, audit, svc, p


def test_filename_sanitization_prevents_path_traversal():
    assert ".." not in sanitize_filename("../../etc/passwd")
    assert "/" not in sanitize_filename("foo/bar\\baz.pdf")
    assert "\x00" not in sanitize_filename("evil.pdf\x00.txt")


def test_magic_bytes_and_docx_zip_bomb_detection():
    # Spoofed PDF extension with executable bytes
    with pytest.raises(SecurityError, match="PDF"):
        detect_and_validate_signature("fake.pdf", b"MZ\x90\x00executable", 1024 * 1024)

    # Disallowed extension
    with pytest.raises(SecurityError):
        detect_and_validate_signature("payload.exe", b"MZ", 1024 * 1024)

    # Binary null bytes inside .txt
    with pytest.raises(SecurityError):
        detect_and_validate_signature("bad.txt", b"hello\x00world", 1024 * 1024)

    # Valid minimal DOCX rejected if uncompressed size exceeds limit (zip-bomb defense)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", "A" * 50000)
    with pytest.raises(SecurityError, match="zip bomb"):
        detect_and_validate_signature("bomb.docx", buf.getvalue(), max_docx_uncompressed=1024)


def test_aes256_gcm_envelope_encryption_and_tamper_detection():
    key = secrets.token_bytes(32)
    cipher = AES256EnvelopeCipher(key)
    ct = cipher.encrypt(b"secret contract body", aad=b"tenant/a/doc1")
    assert b"secret contract body" not in ct
    assert cipher.decrypt(ct, aad=b"tenant/a/doc1") == b"secret contract body"

    # Wrong AAD or tampered byte fails authentication
    with pytest.raises(Exception):
        cipher.decrypt(ct, aad=b"tenant/b/doc1")
    tampered = bytearray(ct)
    tampered[-1] ^= 0xFF
    with pytest.raises(Exception):
        cipher.decrypt(bytes(tampered), aad=b"tenant/a/doc1")


def test_upload_dedup_malware_block_and_retention_purge(tmp_path):
    db, storage, audit, svc, p = _make_docs(tmp_path, scanner=_FakeDirtyScanner(), max_upload_bytes=1000)

    # Size limit
    with pytest.raises(SecurityError) as exc_info:
        svc.upload(p, "big.txt", b"A" * 1500)
    assert exc_info.value.status_code == 413

    # Malware hook blocks EICAR test string
    with pytest.raises(SecurityError, match="malware"):
        svc.upload(p, "dirty.txt", b"contract EICAR signature")
    assert any(a["rule"] == "malware_upload_blocked" for a in audit.detect_suspicious_activity())

    # Valid upload stored encrypted on disk
    up = svc.upload(p, "msa.txt", b"Master Services Agreement confidential terms.")
    on_disk = (storage.root_dir / up["sha256"])  # sanity
    assert not on_disk.exists()
    with db.transaction() as conn:
        row = conn.execute("SELECT storage_key FROM documents WHERE id = ?", (up["document_id"],)).fetchone()
    raw_blob = (storage.root_dir / row["storage_key"]).read_bytes()
    assert b"Master Services Agreement" not in raw_blob

    # Duplicate upload blocked by SHA-256
    with pytest.raises(ConflictError):
        svc.upload(p, "msa_copy.txt", b"Master Services Agreement confidential terms.")

    # Force expiration & purge
    past = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    with db.transaction() as conn:
        conn.execute("UPDATE documents SET retention_until = ? WHERE id = ?", (past, up["document_id"]))
    assert svc.purge_expired(p) == 1
    assert not (storage.root_dir / row["storage_key"]).exists()


def test_pii_detection_redact_and_block_policies():
    sample = "Contact alice@firm.com, +91 9876543210, PAN ABCDE1234F, Aadhaar 1234 5678 9012."
    redacted = PIIService(policy="redact").apply(sample)
    assert redacted.total_found == 4
    assert "alice@firm.com" not in redacted.text
    assert "ABCDE1234F" not in redacted.text
    assert "1234 5678 9012" not in redacted.text

    blocked = PIIService(policy="block").apply(sample)
    assert blocked.blocked is True and blocked.text == ""
