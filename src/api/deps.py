"""Centralized service container and FastAPI authorization dependencies."""

from __future__ import annotations

import hmac
from typing import Callable, Optional

from fastapi import Depends, Header, Request

from src.security.container import ServiceContainer, build_container
from src.security.iam import (
    AuthenticationError,
    AuthorizationError,
    Principal,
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
