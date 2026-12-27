# OWASP Coverage Matrix (Web, API & LLM Top 10)

> Honest engineering status — **not** a compliance certification.

## OWASP API Security Top 10 (2023)

| Risk | Control | Status | Verification |
|---|---|---|---|
| API1: Broken Object Level Auth (BOLA/IDOR) | `AccessControl.check_document_access()` enforces `org_id` + owner/share on every doc/analyze/PDF route | ✅ Implemented | `test_authz_idor_cross_tenant_and_mass_assignment` |
| API2: Broken Authentication | Argon2id, short-lived JWT, rotating refresh tokens w/ replay detection, lockout, rate limit | ✅ Implemented | `test_jwt_access_expiry_logout_and_refresh_rotation_reuse` |
| API3: Broken Object Property Level Auth | Strict Pydantic v2 `extra="forbid"`, explicit response models | ✅ Implemented | `test_authz_idor_cross_tenant_and_mass_assignment` |
| API4: Unrestricted Resource Consumption | Size limits (`413`), rate limits (`429`), PDF page cap, DOCX zip-bomb cap, LLM input truncation | ✅ Implemented | `test_request_size_limit_and_rate_limiting`, `test_magic_bytes_and_docx_zip_bomb_detection` |
| API5: Broken Function Level Auth | Centralized `require_perm()` on every protected route (e.g., `admin:audit`, `doc:delete`) | ✅ Implemented | `test_rbac_cross_tenant_isolation_and_document_sharing` |
| API6: Sensitive Business Flows | Duplicate upload prevention (SHA-256), consequential tool explicit-approval gate | ✅ Implemented | `test_upload_dedup_malware_block_and_retention_purge` |
| API7: SSRF | API makes no user-directed outbound HTTP fetches; disallowed URLs flagged in LLM output | ✅ Mitigated | `test_output_guard_flags_and_redacts_general_payloads` |
| API8: Security Misconfiguration | Security headers, strict CORS allowlist, fail-closed prod secrets, non-root container | ✅ Implemented | `test_security_headers_correlation_id_and_health` |
| API9: Improper Inventory Management | Explicit `/api/v1/*` versioning; docs disabled when `APP_ENV=production` | ✅ Implemented | `src/api/app.py` |
| API10: Unsafe Consumption of APIs | `invoke_with_fallback()`, output sanitization, strict JSON parsing in judge | ✅ Implemented | `test_tool_permissions_explicit_approval_and_model_fallback` |

## OWASP Top 10 for LLM Applications (Key Risks)

| Risk | Control | Status | Verification |
|---|---|---|---|
| LLM01: Prompt Injection | Instruction hierarchy, `<untrusted_document_content>` delimiting, tag escaping, injection detector, output redaction | ✅ Implemented (tested in `MOCK_LLM=1`; live run recommended) | `eval/attacks.py`, `test_security_rag.py` |
| LLM02: Sensitive Info Disclosure | Pre-LLM PII redaction/block policy + output secret/PII masking | ✅ Implemented | `test_pii_detection_redact_and_block_policies`, `test_gateway_citation_validation_and_leakage_masking` |
| LLM06: Excessive Agency | `authorize_tool_call()` role allowlist + explicit approval for destructive/external tools | ✅ Implemented | `test_tool_permissions_explicit_approval_and_model_fallback` |
| LLM09: Overreliance / Hallucination | Statute citation validation against retrieved metadata, refusal contract, strict-JSON judge | ✅ Partial (citation check verified; legal review always required) | `test_gateway_citation_validation_and_leakage_masking`, `eval/judge.py` |

## Web Vulnerabilities

| Risk | Status | Notes |
|---|---|---|
| SQL Injection | ✅ Mitigated | 100% bound `?` parameters in `SecurityDatabase`; tested in `test_cookie_csrf_enforcement_and_sqli_safety` |
| XSS / HTML Injection | ✅ Fixed | `html.escape()` added to `streamlit_app.py:render_terms()`; API enforces `default-src 'none'` CSP |
| XML Injection (PDF) | ✅ Fixed | `xml.sax.saxutils.escape()` applied across `src/utils/pdf_export.py` |
| CSRF | ✅ Mitigated | Double-submit `X-CSRF-Token` enforced on cookie-authenticated state-changing endpoints |
| Path Traversal | ✅ Mitigated | `sanitize_filename()` + `_safe_key()` + storage-root prefix check |
| Insecure Deserialization | ⚠️ Residual | Legacy `pickle.load` (`src/pipeline.py`) & `FAISS.load_local(..., allow_dangerous_deserialization=True)` documented in `docs/SECURITY_AUDIT.md` |
