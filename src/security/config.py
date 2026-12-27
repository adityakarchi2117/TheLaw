"""Centralized security settings loaded from environment variables.

In local development, missing signing/encryption secrets generate CSPRNG
ephemeral keys in memory with a warning instead of using hardcoded defaults.
In production (``APP_ENV=production``), missing secrets fail closed.
"""

from __future__ import annotations

import base64
import logging
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

logger = logging.getLogger(__name__)

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


def _parse_bool(val: str, default: bool = False) -> bool:
    if not val:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def _parse_list(val: str, default: List[str]) -> List[str]:
    if not val or not val.strip():
        return list(default)
    return [item.strip() for item in val.split(",") if item.strip()]


@dataclass
class SecuritySettings:
    app_env: str = "development"
    db_path: Path = field(default_factory=lambda: _PROJECT_ROOT / "data" / "security.db")
    local_storage_dir: Path = field(default_factory=lambda: _PROJECT_ROOT / "data" / "encrypted_docs")
    storage_backend: str = "local"  # "local" | "s3"

    # Secrets — never hardcoded
    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 7
    encryption_master_key: bytes = b""  # 32-byte AES-256 key

    # Cookies / CORS / Limits
    cookie_secure: bool = False
    cors_origins: List[str] = field(default_factory=lambda: ["http://localhost:8501", "http://127.0.0.1:8501"])
    max_upload_bytes: int = 10 * 1024 * 1024       # 10 MB
    max_request_bytes: int = 12 * 1024 * 1024      # 12 MB
    max_pdf_pages: int = 100
    max_docx_uncompressed_bytes: int = 25 * 1024 * 1024  # 25 MB zip-bomb cap
    max_llm_input_chars: int = 12000
    max_llm_tokens: int = 1500
    retention_days: int = 90

    # Rate limits & lockout
    auth_rate_limit_per_min: int = 10
    api_rate_limit_per_min: int = 60
    max_failed_logins: int = 5
    lockout_minutes: int = 15

    # PII policy: "off" | "redact" | "block"
    pii_policy: str = "redact"

    # OIDC compatibility (optional)
    oidc_enabled: bool = False
    oidc_issuer: str = ""
    oidc_audience: str = ""

    # Optional malware scanner (ClamAV TCP daemon)
    clamav_host: str = ""
    clamav_port: int = 3310

    # AWS KMS / S3 (used only when storage_backend="s3")
    aws_region: str = "ap-south-1"
    s3_bucket_name: str = ""
    kms_key_id: str = ""
    presigned_url_ttl_seconds: int = 300


def _load_or_generate_key_bytes(env_val: str, is_prod: bool, name: str) -> bytes:
    if env_val:
        raw = base64.urlsafe_b64decode(env_val.encode("ascii") + b"===")
        if len(raw) >= 32:
            return raw[:32]
        raise ValueError(f"{name} must decode to at least 32 bytes (base64url-encoded).")
    if is_prod:
        raise RuntimeError(f"{name} must be configured in production (APP_ENV=production).")
    logger.warning("%s not set; using ephemeral in-memory key for development only.", name)
    return secrets.token_bytes(32)


def load_security_settings() -> SecuritySettings:
    """Build SecuritySettings from environment variables."""
    app_env = os.getenv("APP_ENV", "development").strip().lower()
    is_prod = app_env == "production"

    jwt_secret = os.getenv("JWT_SECRET_KEY", "").strip()
    if not jwt_secret:
        if is_prod:
            raise RuntimeError("JWT_SECRET_KEY must be configured in production (APP_ENV=production).")
        logger.warning("JWT_SECRET_KEY not set; using ephemeral in-memory secret for development only.")
        jwt_secret = secrets.token_urlsafe(48)

    enc_key = _load_or_generate_key_bytes(
        os.getenv("ENCRYPTION_MASTER_KEY", "").strip(),
        is_prod=is_prod,
        name="ENCRYPTION_MASTER_KEY",
    )

    db_env = os.getenv("SECURITY_DB_PATH", "").strip()
    store_env = os.getenv("LOCAL_STORAGE_DIR", "").strip()

    pii_policy = os.getenv("PII_POLICY", "redact").strip().lower()
    if pii_policy not in ("off", "redact", "block"):
        pii_policy = "redact"

    return SecuritySettings(
        app_env=app_env,
        db_path=Path(db_env) if db_env else (_PROJECT_ROOT / "data" / "security.db"),
        local_storage_dir=Path(store_env) if store_env else (_PROJECT_ROOT / "data" / "encrypted_docs"),
        storage_backend=os.getenv("STORAGE_BACKEND", "local").strip().lower(),
        jwt_secret_key=jwt_secret,
        jwt_algorithm="HS256",
        access_token_ttl_minutes=int(os.getenv("ACCESS_TOKEN_TTL_MINUTES", "15")),
        refresh_token_ttl_days=int(os.getenv("REFRESH_TOKEN_TTL_DAYS", "7")),
        encryption_master_key=enc_key,
        cookie_secure=_parse_bool(os.getenv("COOKIE_SECURE", ""), default=is_prod),
        cors_origins=_parse_list(
            os.getenv("CORS_ORIGINS", ""),
            ["http://localhost:8501", "http://127.0.0.1:8501"],
        ),
        max_upload_bytes=int(os.getenv("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024))),
        max_request_bytes=int(os.getenv("MAX_REQUEST_BYTES", str(12 * 1024 * 1024))),
        max_pdf_pages=int(os.getenv("MAX_PDF_PAGES", "100")),
        max_llm_input_chars=int(os.getenv("MAX_LLM_INPUT_CHARS", "12000")),
        max_llm_tokens=int(os.getenv("MAX_LLM_TOKENS", "1500")),
        retention_days=int(os.getenv("RETENTION_DAYS", "90")),
        auth_rate_limit_per_min=int(os.getenv("AUTH_RATE_LIMIT_PER_MIN", "10")),
        api_rate_limit_per_min=int(os.getenv("API_RATE_LIMIT_PER_MIN", "60")),
        max_failed_logins=int(os.getenv("MAX_FAILED_LOGINS", "5")),
        lockout_minutes=int(os.getenv("LOCKOUT_MINUTES", "15")),
        pii_policy=pii_policy,
        oidc_enabled=_parse_bool(os.getenv("OIDC_ENABLED", "")),
        oidc_issuer=os.getenv("OIDC_ISSUER", "").strip(),
        oidc_audience=os.getenv("OIDC_AUDIENCE", "").strip(),
        clamav_host=os.getenv("CLAMAV_HOST", "").strip(),
        clamav_port=int(os.getenv("CLAMAV_PORT", "3310")),
        aws_region=os.getenv("AWS_REGION", "ap-south-1").strip(),
        s3_bucket_name=os.getenv("S3_BUCKET_NAME", "").strip(),
        kms_key_id=os.getenv("KMS_KEY_ID", "").strip(),
        presigned_url_ttl_seconds=min(int(os.getenv("PRESIGNED_URL_TTL_SECONDS", "300")), 900),
    )


_SETTINGS_SINGLETON: SecuritySettings | None = None


def get_security_settings() -> SecuritySettings:
    global _SETTINGS_SINGLETON
    if _SETTINGS_SINGLETON is None:
        _SETTINGS_SINGLETON = load_security_settings()
    return _SETTINGS_SINGLETON


def reset_security_settings() -> None:
    global _SETTINGS_SINGLETON
    _SETTINGS_SINGLETON = None
