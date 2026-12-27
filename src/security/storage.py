"""Phase 4 & 6: Storage abstraction with AES-256-GCM envelope encryption.

Backends:
  - ``EncryptedLocalStorage`` (default, zero AWS account required)
  - ``HardenedS3Storage`` (private S3, SSE-KMS, short-lived presigned URLs,
    strict tenant-prefixed key sanitization; tested with mocks offline)
"""

from __future__ import annotations

import os
import re
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from src.security.config import SecuritySettings


def _safe_key(key: str) -> str:
    """Reject path traversal or absolute paths in storage keys."""
    if not key or key.startswith("/") or key.startswith("\\") or ".." in key.split("/"):
        raise ValueError("Unsafe storage key.")
    normalized = key.replace("\\", "/")
    if not re.fullmatch(r"[A-Za-z0-9/._\-]+", normalized):
        raise ValueError("Storage key contains invalid characters.")
    return normalized


class StorageBackend(ABC):
    @abstractmethod
    def put_encrypted(self, key: str, plaintext: bytes, *, content_type: str = "application/octet-stream") -> str:
        """Encrypt and persist bytes, returning storage key."""

    @abstractmethod
    def get_decrypted(self, key: str) -> bytes:
        """Fetch and decrypt bytes."""

    @abstractmethod
    def delete(self, key: str) -> None:
        """Permanently remove object."""

    @abstractmethod
    def create_download_url(self, key: str, expires_in: int = 300) -> Optional[str]:
        """Return a short-lived presigned URL when supported, else None."""


class AES256EnvelopeCipher:
    """AES-256-GCM authenticated encryption with per-object random nonce and DEK."""

    def __init__(self, master_key: bytes, kek_id: str = "local-master-v1"):
        if len(master_key) != 32:
            raise ValueError("master_key must be exactly 32 bytes for AES-256-GCM.")
        self._master = AESGCM(master_key)
        self.kek_id = kek_id

    def encrypt(self, plaintext: bytes, aad: bytes) -> bytes:
        dek = os.urandom(32)
        dek_nonce = os.urandom(12)
        wrapped_dek = self._master.encrypt(dek_nonce, dek, aad)

        data_nonce = os.urandom(12)
        ciphertext = AESGCM(dek).encrypt(data_nonce, plaintext, aad)
        # Format: dek_nonce(12) | len(wrapped_dek)(2) | wrapped_dek | data_nonce(12) | ciphertext
        return dek_nonce + len(wrapped_dek).to_bytes(2, "big") + wrapped_dek + data_nonce + ciphertext

    def decrypt(self, blob: bytes, aad: bytes) -> bytes:
        if len(blob) < 28:
            raise ValueError("Encrypted payload too short.")
        dek_nonce = blob[:12]
        wlen = int.from_bytes(blob[12:14], "big")
        pos = 14
        wrapped_dek = blob[pos:pos + wlen]
        pos += wlen
        data_nonce = blob[pos:pos + 12]
        ciphertext = blob[pos + 12:]
        dek = self._master.decrypt(dek_nonce, wrapped_dek, aad)
        return AESGCM(dek).decrypt(data_nonce, ciphertext, aad)


class EncryptedLocalStorage(StorageBackend):
    """Local filesystem backend storing AES-256-GCM envelope-encrypted blobs."""

    def __init__(self, root_dir: Path | str, master_key: bytes):
        self.root_dir = Path(root_dir).resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.cipher = AES256EnvelopeCipher(master_key)

    def _resolve_path(self, key: str) -> Path:
        safe = _safe_key(key)
        target = (self.root_dir / safe).resolve()
        if not str(target).startswith(str(self.root_dir)):
            raise ValueError("Resolved path escapes storage root.")
        return target

    def put_encrypted(self, key: str, plaintext: bytes, *, content_type: str = "application/octet-stream") -> str:
        safe = _safe_key(key)
        target = self._resolve_path(safe)
        target.parent.mkdir(parents=True, exist_ok=True)
        blob = self.cipher.encrypt(plaintext, aad=safe.encode("utf-8"))
        target.write_bytes(blob)
        return safe

    def get_decrypted(self, key: str) -> bytes:
        safe = _safe_key(key)
        target = self._resolve_path(safe)
        blob = target.read_bytes()
        return self.cipher.decrypt(blob, aad=safe.encode("utf-8"))

    def delete(self, key: str) -> None:
        target = self._resolve_path(key)
        if target.exists():
            # Overwrite with zeros before unlink (best-effort on modern FS/SSD)
            size = target.stat().st_size
            target.write_bytes(b"\x00" * min(size, 1024 * 1024))
            target.unlink()

    def create_download_url(self, key: str, expires_in: int = 300) -> Optional[str]:
        # Local backend serves downloads through authenticated FastAPI endpoint
        return None


class HardenedS3Storage(StorageBackend):
    """Private S3 backend using SSE-KMS and short-lived presigned URLs."""

    def __init__(self, settings: SecuritySettings, s3_client=None):
        self.bucket = settings.s3_bucket_name
        self.region = settings.aws_region
        self.kms_key_id = settings.kms_key_id
        self.default_ttl = min(settings.presigned_url_ttl_seconds, 900)
        self.cipher = AES256EnvelopeCipher(settings.encryption_master_key, kek_id=self.kms_key_id or "kms-s3")
        if s3_client is not None:
            self._s3 = s3_client
        else:
            import boto3
            self._s3 = boto3.client("s3", region_name=self.region)

    def put_encrypted(self, key: str, plaintext: bytes, *, content_type: str = "application/octet-stream") -> str:
        safe = _safe_key(key)
        blob = self.cipher.encrypt(plaintext, aad=safe.encode("utf-8"))
        kwargs = {
            "Bucket": self.bucket,
            "Key": safe,
            "Body": blob,
            "ContentType": content_type,
            "ServerSideEncryption": "aws:kms" if self.kms_key_id else "AES256",
        }
        if self.kms_key_id:
            kwargs["SSEKMSKeyId"] = self.kms_key_id
        self._s3.put_object(**kwargs)
        return safe

    def get_decrypted(self, key: str) -> bytes:
        safe = _safe_key(key)
        resp = self._s3.get_object(Bucket=self.bucket, Key=safe)
        blob = resp["Body"].read()
        return self.cipher.decrypt(blob, aad=safe.encode("utf-8"))

    def delete(self, key: str) -> None:
        safe = _safe_key(key)
        self._s3.delete_object(Bucket=self.bucket, Key=safe)

    def create_download_url(self, key: str, expires_in: int = 300) -> Optional[str]:
        safe = _safe_key(key)
        bounded_ttl = max(60, min(int(expires_in), self.default_ttl))
        return self._s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": self.bucket, "Key": safe},
            ExpiresIn=bounded_ttl,
        )


def build_storage_backend(settings: SecuritySettings) -> StorageBackend:
    if settings.storage_backend == "s3" and settings.s3_bucket_name:
        return HardenedS3Storage(settings)
    return EncryptedLocalStorage(settings.local_storage_dir, settings.encryption_master_key)
