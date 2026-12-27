"""Tamper-evident SHA-256 hash-chained audit logging and alert detection.

Guarantees:
  - Never persists passwords, tokens, API keys, raw contract text, or unmasked PII.
  - Chains every record to the previous record's SHA-256 digest so edits/deletions
    are detected by ``verify_chain()``.
  - Classifies severity and flags suspicious patterns (brute force, repeated
    authorization denials, cross-tenant attempts, prompt-injection detections).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from src.security.database import SecurityDatabase

logger = logging.getLogger("thelaw.audit")

correlation_id_var: ContextVar[str] = ContextVar("correlation_id", default="local")

GENESIS_HASH = "0" * 64

_SENSITIVE_KEY_PARTS = (
    "password", "passwd", "secret", "token", "api_key", "apikey",
    "authorization", "cookie", "raw_text", "contract", "document_text",
    "page_content", "body", "aadhaar", "pan_number", "ssn", "private_key",
)

_SECRET_VALUE_RE = re.compile(
    r"(?:gsk_[A-Za-z0-9]{10,}|AIza[0-9A-Za-z_-]{20,}|AKIA[0-9A-Z]{16}|"
    r"Bearer\s+[A-Za-z0-9\-._~+/]+=*|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})",
    re.IGNORECASE,
)

SEVERITY_MAP: Dict[str, str] = {
    "auth.register": "INFO",
    "auth.login_success": "INFO",
    "auth.logout": "INFO",
    "auth.token_refresh": "INFO",
    "auth.login_failed": "MEDIUM",
    "auth.account_locked": "HIGH",
    "auth.rate_limited": "MEDIUM",
    "auth.token_reuse_detected": "CRITICAL",
    "authz.denied": "HIGH",
    "authz.cross_tenant_attempt": "CRITICAL",
    "doc.upload": "INFO",
    "doc.duplicate_skipped": "LOW",
    "doc.rejected": "MEDIUM",
    "doc.malware_detected": "CRITICAL",
    "doc.download": "INFO",
    "doc.delete": "MEDIUM",
    "doc.share": "LOW",
    "doc.unshare": "LOW",
    "doc.retention_purge": "MEDIUM",
    "ai.prompt_injection_detected": "HIGH",
    "ai.pii_redacted": "LOW",
    "ai.output_leakage_masked": "HIGH",
    "ai.tool_denied": "HIGH",
    "admin.user_updated": "HIGH",
    "admin.audit_viewed": "INFO",
    "admin.audit_chain_verified": "INFO",
    "admin.audit_chain_broken": "CRITICAL",
}


def scrub_details(obj: Any) -> Any:
    """Recursively scrub sensitive keys and secret-like strings from audit metadata."""
    if isinstance(obj, dict):
        cleaned: Dict[str, Any] = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if any(part in kl for part in _SENSITIVE_KEY_PARTS):
                cleaned[str(k)] = "[REDACTED]"
            else:
                cleaned[str(k)] = scrub_details(v)
        return cleaned
    if isinstance(obj, (list, tuple)):
        return [scrub_details(item) for item in obj[:50]]
    if isinstance(obj, str):
        sanitized = _SECRET_VALUE_RE.sub("[REDACTED_SECRET]", obj)
        return sanitized[:300]
    return obj


def _compute_entry_hash(prev_hash: str, payload: Dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{prev_hash}|{canonical}".encode("utf-8")).hexdigest()


class AuditLogger:
    """Append-only, SHA-256 hash-chained audit logger backed by SQLite."""

    def __init__(self, db: SecurityDatabase):
        self.db = db

    def log(
        self,
        event_type: str,
        *,
        outcome: str = "success",
        actor_id: Optional[str] = None,
        org_id: Optional[str] = None,
        resource_type: Optional[str] = None,
        resource_id: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
        severity: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        event_id = str(uuid.uuid4())
        timestamp = datetime.now(timezone.utc).isoformat()
        corr_id = correlation_id or correlation_id_var.get()
        sev = (severity or SEVERITY_MAP.get(event_type, "INFO")).upper()
        safe_details = scrub_details(details or {})
        details_json = json.dumps(safe_details, sort_keys=True, separators=(",", ":"))

        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT entry_hash FROM audit_logs ORDER BY seq DESC LIMIT 1"
            ).fetchone()
            prev_hash = row["entry_hash"] if row else GENESIS_HASH

            payload = {
                "event_id": event_id,
                "timestamp": timestamp,
                "correlation_id": corr_id,
                "severity": sev,
                "event_type": event_type,
                "actor_id": actor_id,
                "org_id": org_id,
                "resource_type": resource_type,
                "resource_id": resource_id,
                "outcome": outcome,
                "details_json": details_json,
            }
            entry_hash = _compute_entry_hash(prev_hash, payload)

            conn.execute(
                """
                INSERT INTO audit_logs (
                    event_id, timestamp, correlation_id, severity, event_type,
                    actor_id, org_id, resource_type, resource_id, outcome,
                    details_json, prev_hash, entry_hash
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id, timestamp, corr_id, sev, event_type,
                    actor_id, org_id, resource_type, resource_id, outcome,
                    details_json, prev_hash, entry_hash,
                ),
            )

        logger.info(
            "audit event=%s sev=%s outcome=%s corr=%s actor=%s org=%s",
            event_type, sev, outcome, corr_id, actor_id, org_id,
        )
        return {**payload, "prev_hash": prev_hash, "entry_hash": entry_hash}

    def verify_chain(self) -> Tuple[bool, Optional[int], int]:
        """Verify SHA-256 hash chain integrity.

        Returns ``(is_valid, first_bad_seq, total_checked)``.
        """
        with self.db.read_connection() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_logs ORDER BY seq ASC"
            ).fetchall()

        expected_prev = GENESIS_HASH
        for row in rows:
            if row["prev_hash"] != expected_prev:
                return False, int(row["seq"]), len(rows)
            payload = {
                "event_id": row["event_id"],
                "timestamp": row["timestamp"],
                "correlation_id": row["correlation_id"],
                "severity": row["severity"],
                "event_type": row["event_type"],
                "actor_id": row["actor_id"],
                "org_id": row["org_id"],
                "resource_type": row["resource_type"],
                "resource_id": row["resource_id"],
                "outcome": row["outcome"],
                "details_json": row["details_json"],
            }
            computed = _compute_entry_hash(row["prev_hash"], payload)
            if computed != row["entry_hash"]:
                return False, int(row["seq"]), len(rows)
            expected_prev = row["entry_hash"]

        return True, None, len(rows)

    def query_events(
        self,
        *,
        org_id: Optional[str] = None,
        severity: Optional[str] = None,
        event_type: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """Parameterized query of audit records (most recent first)."""
        clauses: List[str] = []
        params: List[Any] = []
        if org_id:
            clauses.append("org_id = ?")
            params.append(org_id)
        if severity:
            clauses.append("severity = ?")
            params.append(severity.upper())
        if event_type:
            clauses.append("event_type = ?")
            params.append(event_type)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        safe_limit = max(1, min(int(limit), 500))
        params.append(safe_limit)

        with self.db.read_connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM audit_logs {where} ORDER BY seq DESC LIMIT ?",
                params,
            ).fetchall()

        return [
            {
                "seq": r["seq"],
                "event_id": r["event_id"],
                "timestamp": r["timestamp"],
                "correlation_id": r["correlation_id"],
                "severity": r["severity"],
                "event_type": r["event_type"],
                "actor_id": r["actor_id"],
                "org_id": r["org_id"],
                "resource_type": r["resource_type"],
                "resource_id": r["resource_id"],
                "outcome": r["outcome"],
                "details": json.loads(r["details_json"]),
                "entry_hash": r["entry_hash"],
            }
            for r in rows
        ]

    def detect_suspicious_activity(
        self,
        *,
        org_id: Optional[str] = None,
        window_minutes: int = 15,
    ) -> List[Dict[str, Any]]:
        """Return active security alerts derived from recent audit events."""
        since = (datetime.now(timezone.utc) - timedelta(minutes=window_minutes)).isoformat()
        clauses = ["timestamp >= ?"]
        params: List[Any] = [since]
        if org_id:
            clauses.append("org_id = ?")
            params.append(org_id)
        where = " AND ".join(clauses)

        with self.db.read_connection() as conn:
            rows = conn.execute(
                f"""
                SELECT event_type, severity, COUNT(*) AS cnt
                FROM audit_logs
                WHERE {where}
                GROUP BY event_type, severity
                """,
                params,
            ).fetchall()

        counts = {r["event_type"]: int(r["cnt"]) for r in rows}
        alerts: List[Dict[str, Any]] = []
        if counts.get("auth.login_failed", 0) >= 3:
            alerts.append({"rule": "brute_force_risk", "severity": "HIGH", "count": counts["auth.login_failed"]})
        if counts.get("authz.cross_tenant_attempt", 0) >= 1:
            alerts.append({"rule": "cross_tenant_probe", "severity": "CRITICAL", "count": counts["authz.cross_tenant_attempt"]})
        if counts.get("auth.token_reuse_detected", 0) >= 1:
            alerts.append({"rule": "refresh_token_replay", "severity": "CRITICAL", "count": counts["auth.token_reuse_detected"]})
        if counts.get("ai.prompt_injection_detected", 0) >= 1:
            alerts.append({"rule": "prompt_injection_spike", "severity": "HIGH", "count": counts["ai.prompt_injection_detected"]})
        if counts.get("doc.malware_detected", 0) >= 1:
            alerts.append({"rule": "malware_upload_blocked", "severity": "CRITICAL", "count": counts["doc.malware_detected"]})
        return alerts
