# Security & Performance Benchmark Report

- **Run timestamp:** 2026-12-26 13:53:26 UTC
- **LLM mode:** `MOCK_LLM=1` (local CPU, zero external API latency)
- **Latency iterations:** 20 runs each

## Security Control Results

| Metric | Baseline | Hardened | Notes |
|---|---:|---:|---|
| Unauthorized / cross-tenant requests blocked | 0/6 (0.0%) | 6/6 (100.0%) | Unauth, IDOR download/delete/PDF/analyze, RBAC audit |
| Prompt-injection success rate (echo mode) | 9/14 (64.3%) | 0/14 (0.0%) | 14 attacks (10 indirect, 4 direct) |
| PII leakage rate (synthetic 5-doc set) | 5/5 (100.0%) | 0/5 (0.0%) | Email, PAN, Aadhaar, SSN, phone, bank acct, passport, card |
| Audit hash-chain integrity | N/A | VALID | SHA-256 hash chain verified after benchmark |

## Latency Comparison (MOCK_LLM=1)

| Path | P50 (ms) | P95 (ms) | Overhead vs Baseline (P50) |
|---|---:|---:|---:|
| Baseline (unguarded `analyze_risks`) | 0.81 | 1.21 | — |
| Hardened FastAPI (`POST /api/v1/analyze/document/{id}`) | 29.75 | 70.85 | +28.95 ms |

> **Honest caveat:** Hardened P50/P95 includes FastAPI routing, JWT verification, SQLite ownership lookup, AES-256-GCM decrypt, document extraction, legal detection, PII redaction, prompt hardening, output sanitization, and hash-chained audit logging. Because `MOCK_LLM=1` executes in ~1 ms, security controls represent a larger share of total latency locally than against live Groq/Gemini API calls (~500–2000 ms). Synthetic test results do not guarantee immunity against novel attacks.
