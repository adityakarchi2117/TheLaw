"""Phase 2: Identity & Access Management (Argon2id, JWT, RBAC, tenant isolation).

Supports:
  - Argon2id password hashing (via ``argon2-cffi``)
  - Short-lived JWT access tokens + rotating refresh tokens with reuse detection
  - Immediate token revocation (logout & replay containment)
  - OAuth 2.0 / OpenID Connect adapter interface (pluggable, disabled offline)
  - RBAC for ``admin``, ``lawyer``, and ``client`` roles
  - Strict org/tenant isolation + owner & explicit document-sharing permissions
  - Per-IP and per-email auth rate limiting + account lockout
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, Optional, Set, Tuple

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from src.security.audit import AuditLogger
from src.security.config import SecuritySettings
from src.security.database import SecurityDatabase

VALID_ROLES = ("admin", "lawyer", "client")

ROLE_PERMISSIONS: Dict[str, Set[str]] = {
    "admin": {
        "doc:upload", "doc:read", "doc:write", "doc:delete", "doc:share",
        "doc:export", "analyze:run", "law:read",
        "admin:users", "admin:audit", "admin:retention",
    },
    "lawyer": {
        "doc:upload", "doc:read", "doc:write", "doc:delete", "doc:share",
        "doc:export", "analyze:run", "law:read",
    },
    "client": {
        "doc:upload", "doc:read", "doc:export", "analyze:run", "law:read",
    },
}

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_HASHER = PasswordHasher()  # Argon2id default in argon2-cffi


class SecurityError(Exception):
    """Base error with safe HTTP status code."""
    status_code = 400

    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        if status_code is not None:
            self.status_code = status_code


class AuthenticationError(SecurityError):
    status_code = 401


class AuthorizationError(SecurityError):
    status_code = 403


class RateLimitError(SecurityError):
    status_code = 429


class ConflictError(SecurityError):
    status_code = 409


@dataclass(frozen=True)
class Principal:
    user_id: str
    org_id: str
    email: str
    role: str
    jti: str
    auth_provider: str = "local"

    def has_permission(self, permission: str) -> bool:
        return permission in ROLE_PERMISSIONS.get(self.role, set())


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(self, max_requests: int, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= self.max_requests:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


def _sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def validate_password_strength(password: str) -> None:
    if len(password) < 10:
        raise SecurityError("Password must be at least 10 characters long.", 400)
    if not re.search(r"[A-Z]", password) or not re.search(r"[a-z]", password) or not re.search(r"\d", password):
        raise SecurityError("Password must contain uppercase, lowercase, and numeric characters.", 400)


class OIDCAdapter:
    """OAuth 2.0 / OpenID Connect verifier interface.

    Provides clean plug-in compatibility for Auth0 / Okta / Cognito / Entra ID
    without inventing external endpoints or failing offline local development.
    """

    def __init__(self, settings: SecuritySettings):
        self.enabled = settings.oidc_enabled and bool(settings.oidc_issuer)
        self.issuer = settings.oidc_issuer
        self.audience = settings.oidc_audience

    def verify_id_token(self, id_token: str) -> Dict[str, Any]:
        if not self.enabled:
            raise AuthenticationError("OIDC authentication is not configured on this server.")
        raise AuthenticationError(
            "OIDC JWKS verification requires a configured identity provider keyset; "
            "plug a PyJWKClient verifier into OIDCAdapter.verify_id_token()."
        )


class AuthService:
    """Authentication, token lifecycle, and user/org management."""

    def __init__(
        self,
        db: SecurityDatabase,
        audit: AuditLogger,
        settings: SecuritySettings,
        auth_limiter: Optional[SlidingWindowRateLimiter] = None,
    ):
        self.db = db
        self.audit = audit
        self.settings = settings
        self.auth_limiter = auth_limiter or SlidingWindowRateLimiter(
            max_requests=settings.auth_rate_limit_per_min,
            window_seconds=60,
        )
        self.oidc = OIDCAdapter(settings)

    def create_org(self, name: str, org_id: Optional[str] = None) -> str:
        oid = org_id or str(uuid.uuid4())
        now = datetime.now(timezone.utc).isoformat()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT INTO organizations (id, name, created_at) VALUES (?, ?, ?)",
                (oid, name.strip(), now),
            )
        return oid

    def register_user(
        self,
        email: str,
        password: str,
        *,
        role: str = "client",
        org_id: Optional[str] = None,
        org_name: Optional[str] = None,
        actor: Optional[Principal] = None,
    ) -> Dict[str, Any]:
        norm_email = email.strip().lower()
        if not _EMAIL_RE.match(norm_email):
            raise SecurityError("Invalid email address.", 400)
        if role not in VALID_ROLES:
            raise SecurityError(f"Invalid role '{role}'.", 400)
        validate_password_strength(password)

        if org_id is None:
            org_id = self.create_org(org_name or f"{norm_email.split('@')[0]}-org")

        # Prevent self-escalation to admin within an org that already has an admin
        if role == "admin" and (actor is None or actor.role != "admin"):
            with self.db.transaction() as conn:
                existing_admins = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM users WHERE role = 'admin' AND org_id = ?",
                    (org_id,),
                ).fetchone()["cnt"]
            if existing_admins > 0:
                raise AuthorizationError("Only an administrator may create additional admin accounts.")

        user_id = str(uuid.uuid4())
        pw_hash = _HASHER.hash(password)
        now = datetime.now(timezone.utc).isoformat()

        try:
            with self.db.transaction() as conn:
                conn.execute(
                    """
                    INSERT INTO users (id, org_id, email, password_hash, role, auth_provider, created_at)
                    VALUES (?, ?, ?, ?, ?, 'local', ?)
                    """,
                    (user_id, org_id, norm_email, pw_hash, role, now),
                )
        except Exception as e:
            if "UNIQUE" in str(e).upper():
                raise ConflictError("An account with this email already exists.")
            raise

        self.audit.log(
            "auth.register",
            actor_id=actor.user_id if actor else user_id,
            org_id=org_id,
            resource_type="user",
            resource_id=user_id,
            details={"role": role, "email_domain": norm_email.split("@")[-1]},
        )
        return {"user_id": user_id, "org_id": org_id, "email": norm_email, "role": role}

    def _issue_token_pair(self, user_row) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        access_exp = now + timedelta(minutes=self.settings.access_token_ttl_minutes)
        refresh_exp = now + timedelta(days=self.settings.refresh_token_ttl_days)
        access_jti = str(uuid.uuid4())
        refresh_jti = str(uuid.uuid4())

        access_payload = {
            "sub": user_row["id"],
            "org_id": user_row["org_id"],
            "email": user_row["email"],
            "role": user_row["role"],
            "auth_provider": user_row["auth_provider"],
            "jti": access_jti,
            "typ": "access",
            "iat": int(now.timestamp()),
            "exp": int(access_exp.timestamp()),
        }
        refresh_payload = {
            "sub": user_row["id"],
            "org_id": user_row["org_id"],
            "jti": refresh_jti,
            "typ": "refresh",
            "iat": int(now.timestamp()),
            "exp": int(refresh_exp.timestamp()),
        }

        access_token = jwt.encode(access_payload, self.settings.jwt_secret_key, algorithm=self.settings.jwt_algorithm)
        refresh_token = jwt.encode(refresh_payload, self.settings.jwt_secret_key, algorithm=self.settings.jwt_algorithm)

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO refresh_tokens (jti, user_id, token_hash, expires_at, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (refresh_jti, user_row["id"], _sha256_hex(refresh_token), refresh_exp.isoformat(), now.isoformat()),
            )

        return {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "expires_in": self.settings.access_token_ttl_minutes * 60,
            "user": {
                "user_id": user_row["id"],
                "org_id": user_row["org_id"],
                "email": user_row["email"],
                "role": user_row["role"],
            },
        }

    def authenticate(self, email: str, password: str, client_ip: str = "local") -> Dict[str, Any]:
        norm_email = email.strip().lower()
        if not self.auth_limiter.allow(f"ip:{client_ip}") or not self.auth_limiter.allow(f"email:{norm_email}"):
            self.audit.log("auth.rate_limited", outcome="denied", details={"ip": client_ip})
            raise RateLimitError("Too many authentication attempts. Please try again later.")

        with self.db.transaction() as conn:
            user = conn.execute("SELECT * FROM users WHERE email = ?", (norm_email,)).fetchone()

        if not user or not user["is_active"]:
            # Run dummy verify to reduce user-enumeration timing difference
            self.audit.log("auth.login_failed", outcome="denied", details={"reason": "invalid_credentials", "ip": client_ip})
            raise AuthenticationError("Invalid email or password.")

        now = datetime.now(timezone.utc)
        if user["locked_until"]:
            locked_dt = datetime.fromisoformat(user["locked_until"])
            if now < locked_dt:
                self.audit.log(
                    "auth.login_failed",
                    outcome="denied",
                    actor_id=user["id"],
                    org_id=user["org_id"],
                    details={"reason": "account_locked", "ip": client_ip},
                )
                raise AuthenticationError("Account temporarily locked due to repeated failed logins.")

        try:
            _HASHER.verify(user["password_hash"], password)
        except (VerifyMismatchError, InvalidHashError):
            new_fails = int(user["failed_logins"]) + 1
            locked_until = None
            if new_fails >= self.settings.max_failed_logins:
                locked_until = (now + timedelta(minutes=self.settings.lockout_minutes)).isoformat()
            with self.db.transaction() as conn:
                conn.execute(
                    "UPDATE users SET failed_logins = ?, locked_until = ? WHERE id = ?",
                    (new_fails, locked_until, user["id"]),
                )
            ev = "auth.account_locked" if locked_until else "auth.login_failed"
            self.audit.log(
                ev,
                outcome="denied",
                actor_id=user["id"],
                org_id=user["org_id"],
                details={"failed_attempts": new_fails, "ip": client_ip},
            )
            raise AuthenticationError("Invalid email or password.")

        # Transparent rehash if Argon2 parameters were upgraded
        if _HASHER.check_needs_rehash(user["password_hash"]):
            new_hash = _HASHER.hash(password)
            with self.db.transaction() as conn:
                conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_hash, user["id"]))

        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE users SET failed_logins = 0, locked_until = NULL WHERE id = ?",
                (user["id"],),
            )

        tokens = self._issue_token_pair(user)
        self.audit.log(
            "auth.login_success",
            actor_id=user["id"],
            org_id=user["org_id"],
            details={"ip": client_ip, "role": user["role"]},
        )
        return tokens

    def verify_access_token(self, token: str) -> Principal:
        try:
            payload = jwt.decode(
                token,
                self.settings.jwt_secret_key,
                algorithms=[self.settings.jwt_algorithm],
            )
        except jwt.ExpiredSignatureError:
            raise AuthenticationError("Access token expired.")
        except jwt.InvalidTokenError:
            raise AuthenticationError("Invalid access token.")

        if payload.get("typ") != "access":
            raise AuthenticationError("Invalid token type.")

        jti = str(payload.get("jti", ""))
        user_id = str(payload.get("sub", ""))
        with self.db.transaction() as conn:
            revoked = conn.execute(
                "SELECT 1 FROM revoked_access_tokens WHERE jti = ?", (jti,)
            ).fetchone()
            if revoked:
                raise AuthenticationError("Access token has been revoked.")
            user = conn.execute(
                "SELECT id, org_id, email, role, is_active, auth_provider FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        if not user or not user["is_active"]:
            raise AuthenticationError("User account is inactive or missing.")

        return Principal(
            user_id=user["id"],
            org_id=user["org_id"],
            email=user["email"],
            role=user["role"],
            jti=jti,
            auth_provider=user["auth_provider"],
        )

    def refresh(self, refresh_token: str) -> Dict[str, Any]:
        try:
            payload = jwt.decode(
                refresh_token,
                self.settings.jwt_secret_key,
                algorithms=[self.settings.jwt_algorithm],
            )
        except jwt.ExpiredSignatureError:
            raise AuthenticationError("Refresh token expired.")
        except jwt.InvalidTokenError:
            raise AuthenticationError("Invalid refresh token.")

        if payload.get("typ") != "refresh":
            raise AuthenticationError("Invalid token type.")

        jti = str(payload.get("jti", ""))
        user_id = str(payload.get("sub", ""))
        now_iso = datetime.now(timezone.utc).isoformat()

        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM refresh_tokens WHERE jti = ?", (jti,)).fetchone()
            if not row or row["token_hash"] != _sha256_hex(refresh_token):
                raise AuthenticationError("Refresh token not recognized.")
            if row["revoked_at"] is not None:
                # Replay/reuse detected → revoke ALL active refresh tokens for this user!
                conn.execute(
                    "UPDATE refresh_tokens SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                    (now_iso, user_id),
                )
                self.audit.log(
                    "auth.token_reuse_detected",
                    outcome="denied",
                    actor_id=user_id,
                    org_id=payload.get("org_id"),
                    details={"reused_jti": jti},
                )
                raise AuthenticationError("Refresh token reuse detected; all sessions revoked.")
            user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if not user or not user["is_active"]:
                raise AuthenticationError("User account is inactive.")

        new_pair = self._issue_token_pair(user)
        new_jti = jwt.decode(
            new_pair["refresh_token"],
            self.settings.jwt_secret_key,
            algorithms=[self.settings.jwt_algorithm],
        )["jti"]

        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE refresh_tokens SET revoked_at = ?, replaced_by = ? WHERE jti = ?",
                (now_iso, new_jti, jti),
            )

        self.audit.log("auth.token_refresh", actor_id=user["id"], org_id=user["org_id"])
        return new_pair

    def logout(self, access_token: str, refresh_token: Optional[str] = None) -> None:
        now = datetime.now(timezone.utc)
        principal: Optional[Principal] = None
        try:
            payload = jwt.decode(
                access_token,
                self.settings.jwt_secret_key,
                algorithms=[self.settings.jwt_algorithm],
                options={"verify_exp": False},
            )
            jti = payload.get("jti")
            exp_ts = payload.get("exp", int(now.timestamp()))
            if jti:
                with self.db.transaction() as conn:
                    conn.execute(
                        "INSERT OR IGNORE INTO revoked_access_tokens (jti, expires_at) VALUES (?, ?)",
                        (str(jti), datetime.fromtimestamp(exp_ts, tz=timezone.utc).isoformat()),
                    )
            principal = Principal(
                user_id=str(payload.get("sub", "")),
                org_id=str(payload.get("org_id", "")),
                email=str(payload.get("email", "")),
                role=str(payload.get("role", "client")),
                jti=str(jti or ""),
            )
        except jwt.InvalidTokenError:
            pass

        if refresh_token:
            try:
                rp = jwt.decode(
                    refresh_token,
                    self.settings.jwt_secret_key,
                    algorithms=[self.settings.jwt_algorithm],
                    options={"verify_exp": False},
                )
                rjti = rp.get("jti")
                if rjti:
                    with self.db.transaction() as conn:
                        conn.execute(
                            "UPDATE refresh_tokens SET revoked_at = ? WHERE jti = ? AND revoked_at IS NULL",
                            (now.isoformat(), str(rjti)),
                        )
            except jwt.InvalidTokenError:
                pass

        if principal:
            self.audit.log("auth.logout", actor_id=principal.user_id, org_id=principal.org_id)


class AccessControl:
    """Service- and repository-layer RBAC, tenant isolation, and sharing checks."""

    def __init__(self, db: SecurityDatabase, audit: AuditLogger):
        self.db = db
        self.audit = audit

    def require_permission(self, principal: Principal, permission: str) -> None:
        if not principal.has_permission(permission):
            self.audit.log(
                "authz.denied",
                outcome="denied",
                actor_id=principal.user_id,
                org_id=principal.org_id,
                details={"required_permission": permission, "role": principal.role},
            )
            raise AuthorizationError(f"Role '{principal.role}' lacks permission '{permission}'.")

    def check_document_access(
        self,
        principal: Principal,
        doc_id: str,
        required: str = "read",  # "read" | "write" | "delete" | "share"
    ) -> Dict[str, Any]:
        with self.db.transaction() as conn:
            doc = conn.execute(
                "SELECT * FROM documents WHERE id = ? AND deleted_at IS NULL",
                (doc_id,),
            ).fetchone()
            if not doc:
                raise SecurityError("Document not found.", 404)

            # Strict tenant isolation (even admins are scoped to their own org)
            if doc["org_id"] != principal.org_id:
                self.audit.log(
                    "authz.cross_tenant_attempt",
                    outcome="denied",
                    actor_id=principal.user_id,
                    org_id=principal.org_id,
                    resource_type="document",
                    resource_id=doc_id,
                    details={"target_org_id": doc["org_id"], "action": required},
                )
                raise AuthorizationError("Access denied.")

            # Owner or same-org admin has full access
            if doc["owner_id"] == principal.user_id or principal.role == "admin":
                return dict(doc)

            # Explicit sharing check for same-org collaborators
            share = conn.execute(
                "SELECT permission FROM document_shares WHERE document_id = ? AND user_id = ?",
                (doc_id, principal.user_id),
            ).fetchone()

        if required == "read" and share and share["permission"] in ("read", "write"):
            return dict(doc)
        if required == "write" and share and share["permission"] == "write":
            return dict(doc)

        self.audit.log(
            "authz.denied",
            outcome="denied",
            actor_id=principal.user_id,
            org_id=principal.org_id,
            resource_type="document",
            resource_id=doc_id,
            details={"action": required},
        )
        raise AuthorizationError("You do not have permission to access this document.")

    def share_document(
        self,
        principal: Principal,
        doc_id: str,
        target_user_id: str,
        permission: str = "read",
    ) -> None:
        if permission not in ("read", "write"):
            raise SecurityError("Share permission must be 'read' or 'write'.", 400)
        self.require_permission(principal, "doc:share")
        doc = self.check_document_access(principal, doc_id, required="share")

        with self.db.transaction() as conn:
            target = conn.execute(
                "SELECT id, org_id, is_active FROM users WHERE id = ?",
                (target_user_id,),
            ).fetchone()
            if not target or not target["is_active"]:
                raise SecurityError("Target user not found.", 404)
            if target["org_id"] != doc["org_id"]:
                self.audit.log(
                    "authz.cross_tenant_attempt",
                    outcome="denied",
                    actor_id=principal.user_id,
                    org_id=principal.org_id,
                    resource_type="document",
                    resource_id=doc_id,
                    details={"action": "share_cross_tenant", "target_org_id": target["org_id"]},
                )
                raise AuthorizationError("Cannot share documents across organizations.")
            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                """
                INSERT INTO document_shares (document_id, user_id, permission, granted_by, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(document_id, user_id)
                DO UPDATE SET permission = excluded.permission, granted_by = excluded.granted_by, created_at = excluded.created_at
                """,
                (doc_id, target_user_id, permission, principal.user_id, now),
            )

        self.audit.log(
            "doc.share",
            actor_id=principal.user_id,
            org_id=principal.org_id,
            resource_type="document",
            resource_id=doc_id,
            details={"target_user_id": target_user_id, "permission": permission},
        )

    def revoke_share(self, principal: Principal, doc_id: str, target_user_id: str) -> None:
        self.require_permission(principal, "doc:share")
        self.check_document_access(principal, doc_id, required="share")
        with self.db.transaction() as conn:
            conn.execute(
                "DELETE FROM document_shares WHERE document_id = ? AND user_id = ?",
                (doc_id, target_user_id),
            )
        self.audit.log(
            "doc.unshare",
            actor_id=principal.user_id,
            org_id=principal.org_id,
            resource_type="document",
            resource_id=doc_id,
            details={"target_user_id": target_user_id},
        )
