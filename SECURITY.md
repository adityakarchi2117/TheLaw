# Security Policy — TheLaw

## Supported Versions
Security fixes are maintained on the default branch (`main`).

## Reporting a Vulnerability
Do **not** open public GitHub issues containing exploit payloads, credentials, or sensitive documents. Report security issues privately to the repository maintainer with:
- Component / endpoint affected
- Minimal reproduction steps using **synthetic** documents only
- Expected vs actual security behavior
- Severity assessment (Critical / High / Medium / Low)

## Implemented Security Controls
- **Identity & Access Control (`src/security/iam.py`):** Argon2id password hashing, short-lived JWT access tokens, rotating refresh tokens with reuse detection, revocation, RBAC (`admin`, `lawyer`, `client`), org/tenant isolation, explicit document sharing, account lockout, and auth rate limiting. OIDC adapter interface provided (`OIDCAdapter`).
- **Hardened API (`src/api/`):** FastAPI v1 with strict Pydantic schemas (`extra="forbid"`), centralized authorization dependencies, double-submit CSRF protection for cookie-authenticated mutations, security headers, correlation IDs, body-size limits, rate limiting, and non-leaking exception handlers.
- **Document Hardening (`src/security/documents.py`, `src/security/storage.py`):** Extension + magic-byte validation, DOCX zip-bomb cap, filename sanitization, SHA-256 deduplication, optional ClamAV hook, AES-256-GCM envelope encryption, retention purge, and secure delete.
- **PII & AI Gateway (`src/security/pii.py`, `src/security/ai_gateway.py`):** Configurable PII redaction/blocking (`off`/`redact`/`block`), prompt-injection detection & `<untrusted_document_content>` delimiting, citation validation, output leakage masking, tenant/role/policy/entity-scoped semantic cache, tool-permission allowlist with explicit approval for consequential actions, and controlled model fallback.
- **Audit Logging (`src/security/audit.py`):** SHA-256 hash-chained audit trail with automatic secret/contract scrubbing, severity classification, suspicious-activity alerts, and an admin dashboard (`src/admin_dashboard.py`).
- **AWS IaC (`infra/terraform/`):** Private S3 with Block Public Access, SSE-KMS, TLS-only policy, least-privilege IAM, Secrets Manager, CloudTrail, CloudWatch alarms, GuardDuty, WAFv2, VPC + S3 gateway endpoint, optional encrypted RDS, and AWS Backup. Local dev requires **no AWS account**.

## Honest Residual Risks & Non-Claims
- This project does **not** claim SOC 2, ISO 27001, GDPR/DPDP legal compliance, zero vulnerabilities, or turnkey enterprise certification.
- Live-LLM semantic prompt-injection resistance must be validated against production models (current automated tests run under `MOCK_LLM=1`).
- Existing pickle-backed artifacts (`src/rag/law_index.py`, `src/rag/vectordb.py`, `src/pipeline.py`) use `pickle`/`allow_dangerous_deserialization=True` and must only load trusted local files.
- Streamlit UI (`streamlit_app.py`) now enforces the auth/RBAC gate, encrypted upload validation, pre-LLM PII redaction, prompt-injection warnings, and admin audit dashboard locally; for multi-replica production deployments, route traffic behind the FastAPI v1 service (`src/api/`) and TLS-terminating ALB/WAF.
- In-memory rate limiting and ephemeral dev secrets must be replaced with Redis + AWS Secrets Manager in multi-replica production deployments.
