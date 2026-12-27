"""Security middleware: correlation IDs, HTTP security headers, body size, rate limit."""

from __future__ import annotations

import logging
import time
import uuid
from typing import Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from src.security.audit import correlation_id_var
from src.security.iam import SecurityError, SlidingWindowRateLimiter
from src.security.observability import get_metrics

logger = logging.getLogger("thelaw.api")


class SecurityMiddleware(BaseHTTPMiddleware):
    """Applies correlation ID, strict security headers, size cap, and rate limit."""

    def __init__(self, app, max_request_bytes: int, api_rate_limit_per_min: int):
        super().__init__(app)
        self.max_request_bytes = max_request_bytes
        self.limiter = SlidingWindowRateLimiter(max_requests=api_rate_limit_per_min, window_seconds=60)

    async def dispatch(self, request: Request, call_next: Callable):
        corr_id = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
        # Sanitize client-supplied correlation ID to prevent log injection
        if len(corr_id) > 64 or not all(ch.isalnum() or ch in "-_" for ch in corr_id):
            corr_id = str(uuid.uuid4())

        token = correlation_id_var.set(corr_id)
        t0 = time.perf_counter()
        status_code = 500
        try:
            # Skip rate limit for liveness probe
            if request.url.path != "/health":
                client_ip = request.client.host if request.client else "unknown"
                if not self.limiter.allow(f"api:{client_ip}"):
                    status_code = 429
                    return JSONResponse(
                        status_code=429,
                        content={"error": "Rate limit exceeded.", "correlation_id": corr_id},
                        headers=self._security_headers(corr_id),
                    )

            # Content-Length check before buffering body
            cl = request.headers.get("content-length")
            if cl is not None:
                try:
                    if int(cl) > self.max_request_bytes:
                        status_code = 413
                        return JSONResponse(
                            status_code=413,
                            content={"error": "Request payload too large.", "correlation_id": corr_id},
                            headers=self._security_headers(corr_id),
                        )
                except ValueError:
                    status_code = 400
                    return JSONResponse(
                        status_code=400,
                        content={"error": "Invalid Content-Length header.", "correlation_id": corr_id},
                        headers=self._security_headers(corr_id),
                    )

            response = await call_next(request)
            status_code = response.status_code
            for k, v in self._security_headers(corr_id).items():
                response.headers[k] = v
            return response
        finally:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            get_metrics().record(f"{request.method} {request.url.path}", elapsed_ms, status_code)
            correlation_id_var.reset(token)

    @staticmethod
    def _security_headers(corr_id: str) -> dict[str, str]:
        return {
            "X-Correlation-ID": corr_id,
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Permissions-Policy": "geolocation=(), microphone=(), camera=()",
            "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
            "Strict-Transport-Security": "max-age=63072000; includeSubDomains",
            "Cache-Control": "no-store",
        }


def register_exception_handlers(app: FastAPI) -> None:
    """Return consistent, non-leaking JSON errors with correlation IDs."""

    @app.exception_handler(SecurityError)
    async def _security_error_handler(request: Request, exc: SecurityError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": str(exc), "correlation_id": correlation_id_var.get()},
        )

    @app.exception_handler(Exception)
    async def _unhandled_error_handler(request: Request, exc: Exception):
        corr_id = correlation_id_var.get()
        logger.exception("Unhandled API error corr=%s path=%s", corr_id, request.url.path)
        return JSONResponse(
            status_code=500,
            content={"error": "Internal server error.", "correlation_id": corr_id},
        )
