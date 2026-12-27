"""Centralized service container and FastAPI authorization dependencies."""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from typing import Callable, Optional

from fastapi import Depends, Header, Request

from src.security.ai_gateway import LocalRAGSecurityGateway, PolicyScopedSemanticCache
from src.security.audit import AuditLogger
from src.security.config import SecuritySettings
from src.security.database import SecurityDatabase
from src.security.documents import DocumentService, MalwareScanner
from src.security.iam import (
    AccessControl,
    AuthenticationError,
    AuthorizationError,
    AuthService,
    Principal,
)
from src.security.storage import StorageBackend, build_storage_backend


@dataclass
class ServiceContainer:
    settings: SecuritySettings
    db: SecurityDatabase
    audit: AuditLogger
    auth: AuthService
    access: AccessControl
    storage: StorageBackend
    documents: DocumentService
    gateway: LocalRAGSecurityGateway
    cache: Optional[PolicyScopedSemanticCache] = None


def build_container(
    settings: SecuritySettings,
    *,
    storage: Optional[StorageBackend] = None,
    scanner: Optional[MalwareScanner] = None,
) -> ServiceContainer:
    db = SecurityDatabase(settings.db_path)
    audit = AuditLogger(db)
    auth = AuthService(db, audit, settings)
    access = AccessControl(db, audit)
    store = storage or build_storage_backend(settings)
    docs = DocumentService(db, store, access, audit, settings, scanner=scanner)
    gateway = LocalRAGSecurityGateway(
        audit=audit,
        pii_policy=settings.pii_policy,
        max_input_chars=settings.max_llm_input_chars,
    )
    return ServiceContainer(
        settings=settings,
        db=db,
        audit=audit,
        auth=auth,
        access=access,
        storage=store,
        documents=docs,
        gateway=gateway,
    )


def get_container(request: Request) -> ServiceContainer:
    return request.app.state.container


def get_current_principal(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    x_csrf_token: Optional[str] = Header(default=None, alias="X-CSRF-Token"),
    c: ServiceContainer = Depends(get_container),
) -> Principal:
    """Authenticate via Bearer JWT header or HttpOnly access cookie (+ CSRF check)."""
    token: Optional[str] = None
    used_cookie = False

    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    elif "access_token" in request.cookies:
        token = request.cookies.get("access_token")
        used_cookie = True

    if not token:
        raise AuthenticationError("Missing authentication credentials.")

    # Enforce double-submit CSRF token on state-changing cookie-authenticated requests
    if used_cookie and request.method in ("POST", "PUT", "PATCH", "DELETE"):
        cookie_csrf = request.cookies.get("csrf_token", "")
        if not cookie_csrf or not x_csrf_token or not hmac.compare_digest(cookie_csrf, x_csrf_token):
            raise AuthorizationError("Invalid or missing CSRF token.")

    return c.auth.verify_access_token(token)


def require_perm(permission: str) -> Callable:
    def _dep(
        principal: Principal = Depends(get_current_principal),
        c: ServiceContainer = Depends(get_container),
    ) -> Principal:
        c.access.require_permission(principal, permission)
        return principal

    return _dep
