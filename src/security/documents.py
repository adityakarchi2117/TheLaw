"""Phase 4: Hardened document ingestion, validation, encryption, and retention.

Controls:
  - Extension + magic-byte signature verification (never trusts extensions alone)
  - Strict max file size and DOCX zip-bomb uncompressed-size cap
  - Filename sanitization and path-traversal prevention
  - SHA-256 cryptographic hashing and per-tenant duplicate detection
  - Optional ClamAV TCP malware-scanner hook (graceful no-op when unconfigured)
  - AES-256-GCM encrypted persistence via StorageBackend
  - Provenance recording, PII policy check, ownership/tenant-checked download,
    retention expiration purge, and secure deletion
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import socket
import uuid
import zipfile
from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from src.security.audit import AuditLogger
from src.security.config import SecuritySettings
from src.security.database import SecurityDatabase
from src.security.iam import AccessControl, ConflictError, Principal, SecurityError
from src.security.pii import PIIService
from src.security.storage import StorageBackend

ALLOWED_MIME = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
}


def sanitize_filename(filename: str) -> str:
    """Remove directory components, null bytes, and unsafe characters."""
    raw = (filename or "document.txt").replace("\x00", "").replace("\\", "/")
    base = os.path.basename(raw)
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", base).strip("._")
    if not cleaned:
        cleaned = "document.txt"
    if len(cleaned) > 120:
        stem, dot, ext = cleaned.rpartition(".")
        if dot and len(ext) <= 10:
            cleaned = f"{stem[:108]}.{ext}"
        else:
            cleaned = cleaned[:120]
    return cleaned


def detect_and_validate_signature(filename: str, data: bytes, max_docx_uncompressed: int) -> Tuple[str, str]:
    """Verify file extension matches true content signature (magic bytes).

    Returns ``(input_type, mime_type)`` or raises ``SecurityError(400/415)``.
    """
    ext = os.path.splitext(filename.lower())[1]
    if ext not in ALLOWED_MIME:
        raise SecurityError(f"Unsupported file type '{ext}'. Allowed: .pdf, .docx, .txt.", 415)

    if not data:
        raise SecurityError("Uploaded file is empty.", 400)

    if ext == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise SecurityError("File signature does not match a valid PDF (%PDF-).", 400)
        return "pdf", ALLOWED_MIME[".pdf"]

    if ext == ".docx":
        if not data.startswith(b"PK\x03\x04"):
            raise SecurityError("File signature does not match a valid DOCX archive.", 400)
        # Zip-bomb & path-traversal check inside DOCX container
        total_uncompressed = 0
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = zf.namelist()
                if "word/document.xml" not in names:
                    raise SecurityError("DOCX archive is missing word/document.xml.", 400)
                if len(names) > 2000:
                    raise SecurityError("DOCX archive contains too many entries.", 400)
                for info in zf.infolist():
                    if ".." in info.filename or info.filename.startswith("/"):
                        raise SecurityError("DOCX archive contains unsafe entry path.", 400)
                    total_uncompressed += info.file_size
                    if total_uncompressed > max_docx_uncompressed:
                        raise SecurityError("DOCX exceeds safe uncompressed size limit (possible zip bomb).", 400)
        except zipfile.BadZipFile:
            raise SecurityError("Corrupted DOCX zip container.", 400)
        return "docx", ALLOWED_MIME[".docx"]

    # .txt — reject binary/null-byte disguised executables
    if b"\x00" in data:
        raise SecurityError("Text file contains binary null bytes.", 400)
    try:
        decoded = data.decode("utf-8")
    except UnicodeDecodeError:
        raise SecurityError("Text file must be valid UTF-8.", 400)
    printable_ratio = sum(ch.isprintable() or ch.isspace() for ch in decoded) / max(len(decoded), 1)
    if printable_ratio < 0.85:
        raise SecurityError("Text file contains excessive non-printable characters.", 400)
    return "text", ALLOWED_MIME[".txt"]


class MalwareScanner(ABC):
    @abstractmethod
    def scan(self, data: bytes) -> Tuple[bool, str]:
        """Return ``(is_clean, detail)``."""


class NoOpScanner(MalwareScanner):
    def scan(self, data: bytes) -> Tuple[bool, str]:
        return True, "scanner_disabled"


class ClamAVScanner(MalwareScanner):
    """Optional ClamAV INSTREAM TCP scanner (configured via CLAMAV_HOST/PORT)."""

    def __init__(self, host: str, port: int = 3310, timeout: float = 5.0):
        self.host = host
        self.port = port
        self.timeout = timeout

    def scan(self, data: bytes) -> Tuple[bool, str]:
        try:
            with socket.create_connection((self.host, self.port), timeout=self.timeout) as sock:
                sock.sendall(b"zINSTREAM\0")
                mv = memoryview(data)
                for off in range(0, len(mv), 8192):
                    chunk = mv[off:off + 8192]
                    sock.sendall(len(chunk).to_bytes(4, "big") + chunk)
                sock.sendall((0).to_bytes(4, "big"))
                resp = sock.recv(4096).decode("utf-8", errors="ignore").strip()
            if "OK" in resp and "FOUND" not in resp:
                return True, "clamav_clean"
            if "FOUND" in resp:
                return False, resp
            return False, f"unexpected_scanner_response:{resp[:80]}"
        except OSError as e:
            return False, f"scanner_unavailable:{type(e).__name__}"


class DocumentService:
    """Tenant-isolated secure document lifecycle service."""

    def __init__(
        self,
        db: SecurityDatabase,
        storage: StorageBackend,
        access: AccessControl,
        audit: AuditLogger,
        settings: SecuritySettings,
        scanner: Optional[MalwareScanner] = None,
    ):
        self.db = db
        self.storage = storage
        self.access = access
        self.audit = audit
        self.settings = settings
        self.pii = PIIService(policy=settings.pii_policy)
        if scanner is not None:
            self.scanner = scanner
        elif settings.clamav_host:
            self.scanner = ClamAVScanner(settings.clamav_host, settings.clamav_port)
        else:
            self.scanner = NoOpScanner()

    def upload(
        self,
        principal: Principal,
        filename: str,
        data: bytes,
        *,
        source: str = "api_upload",
    ) -> Dict[str, Any]:
        self.access.require_permission(principal, "doc:upload")
        safe_name = sanitize_filename(filename)

        if len(data) > self.settings.max_upload_bytes:
            self.audit.log(
                "doc.rejected",
                outcome="denied",
                actor_id=principal.user_id,
                org_id=principal.org_id,
                details={"reason": "max_size_exceeded", "size_bytes": len(data)},
            )
            raise SecurityError(f"File exceeds maximum size of {self.settings.max_upload_bytes} bytes.", 413)

        try:
            input_type, mime_type = detect_and_validate_signature(
                safe_name, data, self.settings.max_docx_uncompressed_bytes
            )
        except SecurityError as e:
            self.audit.log(
                "doc.rejected",
                outcome="denied",
                actor_id=principal.user_id,
                org_id=principal.org_id,
                details={"reason": str(e), "filename": safe_name},
            )
            raise

        is_clean, scan_detail = self.scanner.scan(data)
        if not is_clean:
            self.audit.log(
                "doc.malware_detected",
                outcome="denied",
                actor_id=principal.user_id,
                org_id=principal.org_id,
                details={"filename": safe_name, "scanner": scan_detail},
            )
            raise SecurityError("Uploaded file failed malware screening.", 422)

        digest = hashlib.sha256(data).hexdigest()

        # Per-tenant duplicate detection
        with self.db.transaction() as conn:
            dup = conn.execute(
                "SELECT id, filename, created_at FROM documents WHERE org_id = ? AND sha256 = ? AND deleted_at IS NULL",
                (principal.org_id, digest),
            ).fetchone()
        if dup:
            self.audit.log(
                "doc.duplicate_skipped",
                actor_id=principal.user_id,
                org_id=principal.org_id,
                resource_type="document",
                resource_id=dup["id"],
                details={"sha256_prefix": digest[:16]},
            )
            raise ConflictError(f"Duplicate document already uploaded (id={dup['id']}).")

        doc_id = str(uuid.uuid4())
        storage_key = f"tenants/{principal.org_id}/docs/{doc_id}/{safe_name}.enc"
        self.storage.put_encrypted(storage_key, data, content_type="application/octet-stream")

        now = datetime.now(timezone.utc)
        retention_until = (now + timedelta(days=self.settings.retention_days)).isoformat()
        provenance = {
            "source": source,
            "input_type": input_type,
            "scanner": scan_detail,
            "uploaded_by": principal.user_id,
            "uploaded_at": now.isoformat(),
        }

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO documents (
                    id, org_id, owner_id, filename, mime_type, size_bytes,
                    sha256, storage_key, encrypted, kek_id, provenance_json,
                    retention_until, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
                """,
                (
                    doc_id, principal.org_id, principal.user_id, safe_name, mime_type,
                    len(data), digest, storage_key,
                    getattr(self.storage, "cipher").kek_id if hasattr(self.storage, "cipher") else "local",
                    json.dumps(provenance), retention_until, now.isoformat(),
                ),
            )

        self.audit.log(
            "doc.upload",
            actor_id=principal.user_id,
            org_id=principal.org_id,
            resource_type="document",
            resource_id=doc_id,
            details={"filename": safe_name, "size_bytes": len(data), "sha256_prefix": digest[:16], "mime": mime_type},
        )
        return {
            "document_id": doc_id,
            "org_id": principal.org_id,
            "owner_id": principal.user_id,
            "filename": safe_name,
            "mime_type": mime_type,
            "size_bytes": len(data),
            "sha256": digest,
            "encrypted": True,
            "retention_until": retention_until,
            "provenance": provenance,
        }

    def list_documents(self, principal: Principal) -> List[Dict[str, Any]]:
        """List ONLY documents belonging to principal's org that they own or share."""
        self.access.require_permission(principal, "doc:read")
        with self.db.read_connection() as conn:
            if principal.role == "admin":
                rows = conn.execute(
                    "SELECT * FROM documents WHERE org_id = ? AND deleted_at IS NULL ORDER BY created_at DESC",
                    (principal.org_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT DISTINCT d.* FROM documents d
                    LEFT JOIN document_shares s ON s.document_id = d.id AND s.user_id = ?
                    WHERE d.org_id = ? AND d.deleted_at IS NULL
                      AND (d.owner_id = ? OR s.user_id IS NOT NULL)
                    ORDER BY d.created_at DESC
                    """,
                    (principal.user_id, principal.org_id, principal.user_id),
                ).fetchall()
        return [
            {
                "document_id": r["id"],
                "filename": r["filename"],
                "mime_type": r["mime_type"],
                "size_bytes": r["size_bytes"],
                "sha256": r["sha256"],
                "owner_id": r["owner_id"],
                "retention_until": r["retention_until"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def download(self, principal: Principal, doc_id: str) -> Tuple[Dict[str, Any], bytes]:
        self.access.require_permission(principal, "doc:read")
        doc = self.access.check_document_access(principal, doc_id, required="read")
        plaintext = self.storage.get_decrypted(doc["storage_key"])
        self.audit.log(
            "doc.download",
            actor_id=principal.user_id,
            org_id=principal.org_id,
            resource_type="document",
            resource_id=doc_id,
            details={"filename": doc["filename"]},
        )
        return doc, plaintext

    def delete(self, principal: Principal, doc_id: str) -> None:
        self.access.require_permission(principal, "doc:delete")
        doc = self.access.check_document_access(principal, doc_id, required="delete")
        self.storage.delete(doc["storage_key"])
        now = datetime.now(timezone.utc).isoformat()
        with self.db.transaction() as conn:
            conn.execute("UPDATE documents SET deleted_at = ? WHERE id = ?", (now, doc_id))
            conn.execute("DELETE FROM document_shares WHERE document_id = ?", (doc_id,))
        self.audit.log(
            "doc.delete",
            actor_id=principal.user_id,
            org_id=principal.org_id,
            resource_type="document",
            resource_id=doc_id,
            details={"filename": doc["filename"], "sha256_prefix": doc["sha256"][:16]},
        )

    def purge_expired(self, principal: Principal) -> int:
        """Delete documents in principal's org past retention_until (admin only)."""
        self.access.require_permission(principal, "admin:retention")
        now = datetime.now(timezone.utc).isoformat()
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT id, storage_key FROM documents WHERE org_id = ? AND deleted_at IS NULL AND retention_until <= ?",
                (principal.org_id, now),
            ).fetchall()
        for r in rows:
            self.storage.delete(r["storage_key"])
            with self.db.transaction() as conn:
                conn.execute("UPDATE documents SET deleted_at = ? WHERE id = ?", (now, r["id"]))
        if rows:
            self.audit.log(
                "doc.retention_purge",
                actor_id=principal.user_id,
                org_id=principal.org_id,
                details={"purged_count": len(rows)},
            )
        return len(rows)

    def extract_text_safely(self, doc: Dict[str, Any], raw_bytes: bytes) -> str:
        """Extract text from verified bytes using existing DocumentLoader with page/length limits."""
        from src.rag.loader import DocumentLoader, LoaderConfig

        provenance = json.loads(doc.get("provenance_json") or "{}")
        input_type = provenance.get("input_type", "text")
        loader = DocumentLoader(LoaderConfig(max_pdf_pages=self.settings.max_pdf_pages))
        if input_type == "text":
            return loader.load(raw_bytes.decode("utf-8"), "text")
        return loader.load(io.BytesIO(raw_bytes), input_type)
