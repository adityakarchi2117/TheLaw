# TheLaw FastAPI v1 API Documentation

**Run locally (zero AWS required):**
```bash
MOCK_LLM=1 uvicorn src.api.app:create_app --factory --host 127.0.0.1 --port 8000
```
OpenAPI interactive docs (non-production only): `http://127.0.0.1:8000/api/v1/docs`.

## Authentication
Authenticate using either:
- `Authorization: Bearer <access_token>` header, **or**
- `access_token` HttpOnly cookie **plus** matching `X-CSRF-Token` header on `POST`/`PUT`/`PATCH`/`DELETE`.

All responses include `X-Correlation-ID` and strict security headers. Errors return `{ "error": "...", "correlation_id": "..." }` without stack traces.

## Endpoints

| Method | Path | Permission | Description |
|---|---|---|---|
| `GET` | `/health` | Public | Liveness probe |
| `GET` | `/ready` | Public | Readiness + audit hash-chain check |
| `POST` | `/api/v1/auth/register` | Public (admin for extra admins) | Register user (`admin`/`lawyer`/`client`) with Argon2id |
| `POST` | `/api/v1/auth/login` | Public (rate limited) | Issue access + refresh JWTs, HttpOnly cookie, and CSRF token |
| `POST` | `/api/v1/auth/refresh` | Valid refresh JWT | Rotate refresh token (replay revokes all user sessions) |
| `POST` | `/api/v1/auth/logout` | Access/refresh JWT | Revoke access `jti` & refresh `jti`, clear cookies |
| `GET` | `/api/v1/auth/me` | Authenticated | Current principal identity & role |
| `POST` | `/api/v1/documents` | `doc:upload` | Multipart upload (magic-byte check, size cap, zip-bomb check, SHA-256 dedup, AES-256-GCM encryption) |
| `GET` | `/api/v1/documents` | `doc:read` | List tenant-scoped owned/shared documents |
| `GET` | `/api/v1/documents/{doc_id}/download` | `doc:read` + access | Decrypt & download authorized document |
| `DELETE` | `/api/v1/documents/{doc_id}` | `doc:delete` + owner/admin | Secure delete + share cleanup |
| `POST` | `/api/v1/documents/{doc_id}/share` | `doc:share` + owner/admin | Share within same org (`read` or `write`) |
| `DELETE` | `/api/v1/documents/{doc_id}/share/{user_id}` | `doc:share` + owner/admin | Revoke share |
| `GET` | `/api/v1/documents/{doc_id}/export/pdf` | `doc:export` + access | Generate XML-escaped PDF report |
| `POST` | `/api/v1/analyze/document/{doc_id}` | `analyze:run` + access | PII-redacted, gateway-guarded simplify/risk analysis |
| `POST` | `/api/v1/analyze/qa/{doc_id}` | `analyze:run` + access | PII-redacted, gateway-guarded document Q&A |
| `POST` | `/api/v1/laws/search` | `law:read` | Authorized FAISS search across 9 Indian statutes |
| `GET` | `/api/v1/admin/audit` | `admin:audit` | Query tenant-scoped audit logs (severity/type filters) |
| `GET` | `/api/v1/admin/audit/verify` | `admin:audit` | Verify SHA-256 hash-chain integrity |
| `GET` | `/api/v1/admin/alerts` | `admin:audit` | Active suspicious-activity alerts |
| `POST` | `/api/v1/admin/retention/purge` | `admin:retention` | Delete tenant documents past `retention_until` |
