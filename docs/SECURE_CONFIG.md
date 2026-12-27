# Secure Configuration Guide

## Local Development (Zero AWS Required)
```env
APP_ENV=development
MOCK_LLM=1
STORAGE_BACKEND=local
PII_POLICY=redact
COOKIE_SECURE=false
CORS_ORIGINS=http://localhost:8501,http://127.0.0.1:8501
```
When `JWT_SECRET_KEY` and `ENCRYPTION_MASTER_KEY` are omitted in `development`, CSPRNG ephemeral keys are generated in memory (never hardcoded defaults).

## Production Checklist (`APP_ENV=production`)
Generate unique high-entropy secrets and store them in **AWS Secrets Manager** (never in git or `.env` images):
- `JWT_SECRET_KEY`: 48+ random bytes (URL-safe base64)
- `ENCRYPTION_MASTER_KEY`: 32 random bytes (base64url-encoded) — e.g., `python -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"`
- `COOKIE_SECURE=true` (HTTPS/TLS 1.2+ terminated at ALB)
- `STORAGE_BACKEND=s3`, `S3_BUCKET_NAME`, `KMS_KEY_ID`, `PRESIGNED_URL_TTL_SECONDS=300`
- `PII_POLICY=redact` (or `block` for regulated zero-egress workloads)
- `RETENTION_DAYS=90` (aligned with organizational retention policy)
- `CLAMAV_HOST` / `CLAMAV_PORT` (enable with `docker compose --profile malware-scan up`)
- `OIDC_ENABLED=true`, `OIDC_ISSUER`, `OIDC_AUDIENCE` (when plugging a PyJWKClient into `OIDCAdapter`)

## External RAG Security Framework Adapter
`src/security/ai_gateway.py` defines `SecurityGatewayAdapter`. Because no external RAG Security Framework package was present in this workspace, `LocalRAGSecurityGateway` provides compatible local controls. To integrate an external gateway later, subclass `SecurityGatewayAdapter` and pass it into `ServiceContainer`.

## Validating Terraform Without Provisioning
```bash
cd infra/terraform
terraform init -backend=false
terraform validate
checkov -d .
```
Do **not** run `terraform apply` unless you intend to create billable AWS resources.
