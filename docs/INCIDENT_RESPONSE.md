# Incident Response Runbook — TheLaw

## 1. Cross-Tenant Access Probe (`authz.cross_tenant_attempt` / CloudWatch Alarm)
1. Call `GET /api/v1/admin/alerts` and filter `GET /api/v1/admin/audit?event_type=authz.cross_tenant_attempt`.
2. Capture `correlation_id`, `actor_id`, `org_id`, and `resource_id`.
3. Disable compromised user accounts (`is_active = 0`) and revoke refresh tokens.
4. Confirm document storage keys under `tenants/{org_id}/` were never returned (`outcome = denied`).

## 2. Refresh Token Replay (`auth.token_reuse_detected`)
1. System automatically revokes all active refresh tokens for the affected `user_id`.
2. Force password reset and review recent `doc.download` / `doc.export` events for that user.
3. Verify no unauthorized `document_shares` entries exist.

## 3. Suspected API Key / Secret Leak
1. Rotate the affected key immediately (Groq/Gemini/JWT/KMS) in provider console & AWS Secrets Manager.
2. Check git history with Gitleaks and inspect audit logs for `ai.output_leakage_masked`.
3. Invalidate semantic cache (`PolicyScopedSemanticCache.invalidate_policy()`).

## 4. Audit Hash-Chain Break (`admin.audit_chain_broken`)
1. Treat as **CRITICAL** integrity incident — snapshot `data/security.db` read-only immediately.
2. Compare `first_bad_seq` against external CloudWatch/CloudTrail copies to establish tampering timeline.
3. Restore from verified AWS Backup snapshot and rotate DB/app credentials.

## 5. Malware Upload Blocked (`doc.malware_detected`)
1. Confirm upload was rejected pre-persistence (zero bytes written to storage backend).
2. Preserve `sha256`/filename metadata (never execute or open the payload).
3. Review the uploader's recent activity and notify security owner if repeated.

## 6. Prompt-Injection Spike (`ai.prompt_injection_detected`)
1. Inspect flagged `correlation_id` events (metadata only; do not log raw malicious contracts in tickets).
2. Re-run `python -m eval.attacks --mode live` after updating patterns in `eval/security_guards.py` / `src/security/ai_gateway.py`.
3. Bump policy version via `invalidate_policy()` so poisoned answers cannot linger in cache.
