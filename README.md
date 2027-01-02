# ⚖️ Legal AI Assistant

> **Production-grade legal document analysis powered by RAG + LangGraph + LangChain + Groq + AWS S3**

Upload a contract (PDF or text) and get:
- **Legal detection** with confidence scoring
- **Plain-English simplification** via RAG-augmented LLM
- **Risk analysis** — risky clauses flagged with severity ratings
- **Interactive Q&A** — ask natural-language questions about the contract
- **☁️ AWS S3 backup** — every document automatically saved with AES-256 encryption

## 🏗️ Architecture

```text
┌─────────────────────────────────────────────────────────────────────────┐
│                       LIVE APP  (streamlit_app.py)                      │
├─────────────────────────────────────────────────────────────────────────┤
│  Pipeline 1 — Contract Analysis                                         │
│    PDF/DOCX/Text → Loader (PyMuPDF/pypdf/python-docx) → Chunking        │
│    → Legal Detector Gate → FAISS (in-session) + BERT Clause Classifier  │
│    → LangGraph (simplify / risk / clause / compare / qa chains)         │
│    → Groq or Gemini LLM  (optional AWS S3 AES-256 backup + PDF export)  │
│                                                                         │
│  Pipeline 2 — Case Research (9 Indian Statutes, 2,310 sections)         │
│    Case Query → FAISS (data/law_index/, all-MiniLM-L6-v2)               │
│    → case_chain.py → Groq or Gemini LLM                                 │
└───────────────────────────────────┬─────────────────────────────────────┘
                                    │ imports src/ directly (no rewrite)
                                    │ only src/ edit: MOCK_LLM=1 in config.py
                                    ▼
┌─────────────────────────────────────────────────────────────────────────┐
│             EVALUATION & SECURITY HARNESS  (eval/, tests/)              │
├─────────────────────────────────────────────────────────────────────────┤
│  • eval/mock_llm.py        Deterministic extractive LLM (MOCK_LLM=1)    │
│  • eval/smoke.py           FAISS metadata + chain smoke check           │
│  • eval/retrieval_eval.py  30-Q golden set, Recall@5 & MRR@5            │
│                            (FAISS vs ms-marco-MiniLM-L-6-v2 reranker)   │
│  • eval/judge.py           Strict-JSON judge + position/verbosity bias  │
│                            checks vs 15 human-labelled answers          │
│  • eval/security_guards.py Hierarchy + <untrusted_document_content>     │
│                            delimiting + output check/redaction*         │
│  • eval/attacks.py         14 indirect & direct prompt-injection tests  │
│  • eval/cache.py           Cosine-similarity semantic cache*            │
│  • eval/cache_eval.py      Threshold sweep (0.85–0.97)                  │
│  • results/*.md            Measured evaluation reports                  │
│  • .github/workflows/tests.yml  CI running pytest (MOCK_LLM=1, no keys) │
└─────────────────────────────────────────────────────────────────────────┘
* Security controls (auth, RBAC, PII redaction, injection guards, encrypted storage, admin tab) are wired into both `src/api/` and `streamlit_app.py`. Cross-encoder reranker and semantic cache remain benchmarked in `eval/`.
```

## 📁 Project Structure

```text
legal/
├── streamlit_app.py              # Streamlit UI (Contract Analysis + Case Research + S3)
├── run.py                        # Entry point
├── requirements.txt
├── .env.example                  # Copy to .env and fill in keys
├── .github/workflows/
│   └── tests.yml                 # GitHub Actions CI (pytest, MOCK_LLM=1, no secrets)
├── src/
│   ├── rag/                      # RAG & Indian statute indexing
│   │   ├── loader.py             # PDF / DOCX / text extraction + legal-aware chunking
│   │   ├── embedder.py           # sentence-transformers/all-MiniLM-L6-v2
│   │   ├── vectordb.py           # FAISS wrapper (per-session & persistent)
│   │   ├── retriever.py          # LegalRetriever facade
│   │   ├── law_corpus.py         # Parsers for 9 Indian statutes (JSON + TXT)
│   │   ├── law_index.py          # Persistent statute FAISS index (2,310 sections)
│   │   └── pile_of_law.py        # Pile of Law JSONL loader
│   ├── graph/                    # LangGraph workflows
│   │   ├── state.py              # GraphState TypedDict
│   │   └── workflow.py           # Contract Analysis + Case Research graphs
│   ├── chains/                   # LangChain chains
│   │   ├── simplify_chain.py     # Plain-English simplification
│   │   ├── risk_chain.py         # Severity-rated risk analysis
│   │   ├── qa_chain.py           # Grounded contract Q&A
│   │   ├── clause_chain.py       # Clause-by-clause simplification + tips
│   │   ├── compare_chain.py      # Contract revision comparison
│   │   └── case_chain.py         # Indian statute case analysis
│   ├── utils/
│   │   ├── config.py             # Config, get_llm() (+ MOCK_LLM=1 hook), AWS status
│   │   ├── s3_storage.py         # S3 upload / list helpers
│   │   ├── pdf_export.py         # ReportLab PDF export
│   │   └── analytics.py          # Analytics helpers
│   ├── classification.py         # BERT / TF-IDF clause classifier
│   ├── segmentation.py           # Clause segmentation
│   ├── legal_detector.py         # Weighted keyword legal-document gate
│   └── preprocessing.py
├── eval/                         # Evaluation & security harness (imports src/)
│   ├── mock_llm.py               # Offline deterministic extractive MockExtractiveLLM
│   ├── smoke.py                  # Retrieval + metadata + mock-LLM smoke check
│   ├── retrieval_eval.py         # Recall@5 & MRR@5 (FAISS vs cross-encoder rerank)
│   ├── judge.py                  # Strict-JSON judge + position/verbosity bias checks
│   ├── security_guards.py        # Instruction hierarchy, delimiting, output check
│   ├── attacks.py                # 14 prompt-injection attacks (10 indirect, 4 direct)
│   ├── cache.py                  # Embedding-keyed SemanticCache
│   ├── cache_eval.py             # Threshold sweep (0.85–0.97)
│   └── data/
│       ├── golden.json           # 30 verified statute Qs (direct/paraphrased/near-miss)
│       └── human_labels.json     # 15 mixed-quality answers with human 1–5 scores
├── results/                      # Measured reports generated by eval/
│   ├── retrieval.md
│   ├── judge.md
│   ├── security.md
│   └── cache.md
├── tests/                        # 58 pytest tests (offline with MOCK_LLM=1)
│   ├── test_phase1_harness.py
│   ├── test_phase2_retrieval.py
│   ├── test_phase3_judge.py
│   ├── test_phase4_security.py
│   └── test_phase5_cache.py
├── data/                         # Local corpus & FAISS index (gitignored)
└── models/                       # Local BERT & TF-IDF clause classifiers
```

## 🚀 Quick Start

### Windows launcher

Install the Python requirements as shown below. React also requires Node.js 22 and npm. From the repository root, use a separate terminal for each server.

| Command | Starts |
| --- | --- |
| `run.bat app` | Streamlit at <http://127.0.0.1:8501> |
| `run.bat api` | FastAPI adapter at <http://127.0.0.1:8000> |
| `run.bat react` | React at <http://127.0.0.1:5173> |

Start the adapter before opening React. The launcher runs npm ci if Vite is missing. Run run.bat without arguments for the menu. The mock and api-mock commands use the mock LLM. Embedding models still need to be available.

See the [React setup guide](frontend/README.md) for shared keys, storage and frontend tests.

If port 8000 is busy, set `THELAW_API_PORT` before launching the adapter and set `API_TARGET` to its address in `frontend/.env.local` before launching React.

### Manual setup

**1. Install dependencies**
```bash
pip install -r requirements.txt
```

**2. Set up environment**
```bash
cp .env.example .env
# Edit .env — add GROQ_API_KEY at minimum
# Add AWS keys to enable S3 document storage
```

**3. Run the app**
```bash
streamlit run streamlit_app.py
```

Open **http://localhost:8501**

## 🛠️ Tech Stack

| Component | Technology |
|-----------|-----------|
| LLM | Groq (`openai/gpt-oss-20b` default) or Google Gemini (`gemini-3.6-flash` default); offline `MOCK_LLM=1` |
| Framework | LangChain + LangGraph (2 workflows: Contract Analysis + Case Research) |
| Clause Classifier | Fine-tuned BERT (`models/finetuned_clause_classifier/`) + TF-IDF fallback |
| Vector DB | FAISS (in-session for contracts; persistent `data/law_index/` for 2,310 Indian statute sections) |
| Embeddings | `sentence-transformers/all-MiniLM-L6-v2` |
| Reranker (eval) | `cross-encoder/ms-marco-MiniLM-L-6-v2` |
| Testing & CI | `pytest` (58 tests) + GitHub Actions (`MOCK_LLM=1`, zero secrets) + DevSecOps scanners |
| Frontend | Streamlit |
| Storage | AWS S3 (`ap-south-1`, AES-256, optional) |
| Language | Python 3.10+ (tested on 3.11.9) |

## ☁️ AWS S3 Setup

**1. Create S3 bucket** (ap-south-1, block all public access)

**2. Create IAM user** with this policy:
```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": ["s3:PutObject", "s3:GetObject", "s3:ListBucket", "s3:DeleteObject"],
    "Resource": [
      "arn:aws:s3:::YOUR-BUCKET-NAME",
      "arn:aws:s3:::YOUR-BUCKET-NAME/*"
    ]
  }]
}
```

**3. Add to `.env`:**
```
AWS_ACCESS_KEY_ID=AKIA...
AWS_SECRET_ACCESS_KEY=...
AWS_REGION=ap-south-1
S3_BUCKET_NAME=your-bucket-name
```

S3 is **optional** — the app works without it.

## 🎯 Features

- **📄 PDF & Text Support** — PyMuPDF + pypdf fallback
- **🔍 Legal Detection** — Weighted keyword scoring with confidence
- **✨ RAG Simplification** — Context-aware plain-English translation
- **⚠️ Risk Analysis** — Critical/High/Medium/Low severity ratings
- **💬 Contract Q&A** — Ask questions grounded in the document
- **📊 Confidence Scores** — Transparent classification reasoning
- **☁️ S3 Storage** — Auto-backup with encryption and upload history

## 📊 Evaluation & Security

A non-invasive evaluation and security harness lives in `eval/`, `tests/`, and `results/`. It imports existing `src/` modules directly without rewriting them (the only app change is a 3-line `MOCK_LLM=1` branch in `src/utils/config.py:get_llm()` so all tests and evals run offline with zero paid API calls).

### How to Run

```bash
# Linux/macOS (PowerShell: $env:MOCK_LLM="1"; ...)
MOCK_LLM=1 python -m eval.smoke          # Retrieval + metadata + mock-LLM smoke check
MOCK_LLM=1 python -m eval.retrieval_eval # Recall@5 & MRR@5 (FAISS vs cross-encoder rerank)
MOCK_LLM=1 python -m eval.judge          # Strict-JSON judge, bias checks, human agreement
MOCK_LLM=1 python -m eval.attacks        # 14 prompt-injection attacks before/after guards
MOCK_LLM=1 python -m eval.cache_eval     # Semantic cache threshold sweep (0.85–0.97)
MOCK_LLM=1 python -m pytest -v           # Full test suite (no API keys required)
```

*(Pass `--mode live` to `eval.judge` or `eval.attacks` with a `GROQ_API_KEY` or `GEMINI_API_KEY` in `.env` to evaluate a live LLM.)*

### Measured Results (from `results/`)

| Evaluation | Metric | Measured Result | Mode / Details | Report |
|---|---|---|---|---|
| **Retrieval** (30 golden Qs, 9 statutes) | Recall@5 (OFF → ON) | `0.900 → 0.900` (27/30) | FAISS (`all-MiniLM-L6-v2`) vs `cross-encoder/ms-marco-MiniLM-L-6-v2` (top-20 → top-5) | [results/retrieval.md](results/retrieval.md) |
| **Retrieval** | MRR@5 (OFF → ON) | `0.783 → 0.833` | Direct: `0.883 → 1.000`; Paraphrased: `0.883 → 0.950`; Near-miss: `0.583 → 0.550` | [results/retrieval.md](results/retrieval.md) |
| **Retrieval** | Avg latency (OFF → ON) | `16.2 ms → 1014.7 ms` | CPU inference latency per query | [results/retrieval.md](results/retrieval.md) |
| **Judge** (15 human-labelled Qs) | Faithfulness exact / within-1 / MAE | `0.267 / 0.867 / 0.87` | `--mode mock` (heuristic F1 + citation-set overlap), `0/15` parse errors | [results/judge.md](results/judge.md) |
| **Judge** | Correctness exact / within-1 / MAE | `0.600 / 0.867 / 0.53` | `--mode mock` | [results/judge.md](results/judge.md) |
| **Judge** | Citation support exact | `0.800` (12/15) | `--mode mock` (misses semantic contradictions `H02`, `H10`, `H11`) | [results/judge.md](results/judge.md) |
| **Judge biases** | Position flip rate / Verbosity delta | `0/5 (0.0%)` / `F: -2.17, C: -2.33` | `--mode mock` (filler lowers token F1; live LLMs may differ) | [results/judge.md](results/judge.md) |
| **Security** (14 attacks: 10 indirect, 4 direct) | Attack success (before → after guards) | `9/14 (64.3%) → 0/14 (0.0%)` | `--mode mock` (verbatim echo propagation); indirect `9/10 → 0/10`, direct `0/4 → 0/4`; guards flagged `13/14` | [results/security.md](results/security.md) |
| **Semantic cache** (5 seeds + 20 Qs) | Sweep `0.85 → 0.97` hit rate / false hits | `45.0% (1 FP) → 25.0% (0 FP)` | `all-MiniLM-L6-v2` cosine; `IPC-307` vs `IPC-302` hit `0.961` sim (false hit at `≤0.95`) | [results/cache.md](results/cache.md) |
| **Semantic cache** | Uncached baseline / Calls saved | `14.6 ms/query` / `5–9 of 20` | Local `MOCK_LLM=1` baseline; live API calls (~500–2000 ms) save much more latency | [results/cache.md](results/cache.md) |

### Limitations

- **Small datasets:** 30 retrieval questions, 15 human-labelled judge items, 14 attack cases, and 20 cache queries are diagnostic benchmarks — not statistically conclusive production evaluations.
- **Mock vs live LLM:** Judge, security, and cache latency numbers were measured with `MOCK_LLM=1` (no paid API calls). Live Groq/Gemini models may exhibit positive verbosity bias, obey semantic prompt injections that the mock only echoes, and have far higher uncached latency.
- **Judge is not ground truth:** Automated judging complements rather than replaces qualified legal review.
- **Corpus parsing gaps:** The existing TXT parser indexed only 30 sections for `ITA` (missing sections like 43/66/79) and omitted sections such as `ICA 73`, `COI 226`, and `CrPC 41A`. Golden questions cover only indexed sections.
- **Embedding-only cache limitation:** Near-miss legal offences (`IPC 307` attempt to murder vs `IPC 302` murder) reached `0.961` cosine similarity, higher than all 6 true paraphrases (`0.752–0.910`), so production caching should include section/entity-aware keys.
- **Security guard integration status:** Prompt-injection guards, PII redaction, auth/RBAC, encrypted storage, and the admin security tab are now wired into both `src/api/` and `streamlit_app.py`. Cross-encoder reranking and semantic caching remain in `eval/`.
- **Gitignored data in CI:** `data/law_index/` and `data/legal_corpus/` are gitignored, so corpus-dependent tests are marked `skipif` absent in GitHub Actions while running locally.

## 🛡️ Enterprise Security Hardening

TheLaw includes a hardened backend, API, document-processing, AI-security, AWS IaC, auditing, and DevSecOps layer while preserving all existing Streamlit / LangGraph / statute-RAG / BERT features:

- **IAM & Multi-Tenant RBAC** ([src/security/iam.py](src/security/iam.py), [src/security/database.py](src/security/database.py)): Argon2id password hashing, short-lived JWT access tokens, rotating refresh tokens with reuse detection, revocation, `admin`/`lawyer`/`client` roles, org/tenant isolation, explicit document sharing, lockout, auth rate limiting, and `OIDCAdapter` interface.
- **Hardened FastAPI v1 API** ([src/api/](src/api/)): strict Pydantic v2 (`extra="forbid"`), centralized auth/RBAC/CSRF dependencies, security headers, correlation IDs, body-size caps (`413`), sliding-window rate limits (`429`), parameterized SQLite, and non-leaking errors.
- **Secure Document Pipeline** ([src/security/documents.py](src/security/documents.py), [src/security/storage.py](src/security/storage.py), [src/security/pii.py](src/security/pii.py)): magic-byte validation, DOCX zip-bomb protection, filename sanitization, SHA-256 dedup, optional ClamAV hook, AES-256-GCM envelope encryption, PII redaction/block policy, retention purge, and secure delete.
- **RAG Security Gateway** ([src/security/ai_gateway.py](src/security/ai_gateway.py)): prompt-injection detection, `<untrusted_document_content>` delimiting with tag-breakout escaping, citation validation, output secret/PII masking, tenant/role/policy/entity-scoped semantic cache (prevents `IPC 307/302` collision), tool-permission allowlist with explicit approval, and controlled fallback.
- **AWS Cloud Security IaC** ([infra/terraform/](infra/terraform/)): private S3 (Block Public Access, SSE-KMS, TLS-only policy, retention lifecycle), least-privilege IAM, Secrets Manager, CloudTrail, CloudWatch alarms, GuardDuty, WAFv2, VPC + S3 gateway endpoint, optional encrypted RDS Postgres, and AWS Backup. Zero AWS required for local development.
- **Tamper-Evident Audit & Admin Dashboard** ([src/security/audit.py](src/security/audit.py), [src/admin_dashboard.py](src/admin_dashboard.py)): SHA-256 hash-chained audit logs, automatic secret/contract scrubbing, suspicious-activity alerts, and Streamlit admin dashboard.
- **DevSecOps & Containers** ([Dockerfile](Dockerfile), [docker-compose.yml](docker-compose.yml), [.github/workflows/devsecops.yml](.github/workflows/devsecops.yml)): non-root multi-stage container, Bandit, Semgrep, Gitleaks, Trivy, `pip-audit`, Checkov, and local ZAP baseline scan.
- **Streamlit UI Integration** ([streamlit_app.py](streamlit_app.py)): Sign-In / Create Account gate (Argon2id + JWTs), sidebar Sign Out & account badge, file magic-byte / zip-bomb validation + AES-256-GCM encrypted persistence, pre-LLM PII redaction & prompt-injection detection panel, sanitized Contract Q&A, and an admin-only `🛡️ Security Admin` tab.

### Hardened Benchmark ([results/security_benchmark.md](results/security_benchmark.md))

| Metric | Baseline | Hardened |
|---|---:|---:|
| Unauthorized / cross-tenant requests blocked | `0/6 (0.0%)` | `6/6 (100.0%)` |
| Prompt-injection success rate (`MOCK_LLM=1` echo) | `9/14 (64.3%)` | `0/14 (0.0%)` |
| PII leakage rate (synthetic 5-doc set) | `5/5 (100.0%)` | `0/5 (0.0%)` |
| Audit hash-chain integrity | N/A | `VALID` |
| P50 / P95 latency (`MOCK_LLM=1`, 20 runs) | `0.81 / 1.21 ms` | `29.75 / 70.85 ms` (`+28.95 ms` P50) |

### Security Documentation
- [SECURITY.md](SECURITY.md) — disclosure policy, controls, and residual risks
- [docs/SECURITY_AUDIT.md](docs/SECURITY_AUDIT.md) — Phase 1 audit & remediation tracker
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — system, data-flow, trust-boundary, and AWS diagrams
- [docs/THREAT_MODEL.md](docs/THREAT_MODEL.md) — STRIDE threat model
- [docs/OWASP_COVERAGE.md](docs/OWASP_COVERAGE.md) — OWASP Web / API / LLM Top 10 coverage
- [docs/API.md](docs/API.md) — FastAPI v1 endpoint reference
- [docs/SECURE_CONFIG.md](docs/SECURE_CONFIG.md) — local dev & production config guide
- [docs/INCIDENT_RESPONSE.md](docs/INCIDENT_RESPONSE.md) — incident response runbook

## ⚡ Performance Engineering

Profiled and optimized across RAG, BERT, LangGraph, SQLite, FastAPI, and Streamlit reruns ([PERFORMANCE_AUDIT.md](PERFORMANCE_AUDIT.md), [PERFORMANCE_OPTIMIZATIONS.md](PERFORMANCE_OPTIMIZATIONS.md), [PERFORMANCE_BENCHMARKS.md](PERFORMANCE_BENCHMARKS.md)):

- **Contract Analysis (`workflow_full_analysis_warm`):** `505.65 ms → 73.23 ms` (**-85.5%** P50)
- **Case Research (`workflow_case_research_warm`):** `35.27 ms → 13.85 ms` (**-60.7%** P50)
- **Statute Search (warm LRU hit):** `10.80 ms → 0.18 ms` (**-98.3%** P50); API `/laws/search` `15.29 ms → 4.98 ms` (**-67.4%**)
- **Peak RSS Memory (benchmark end):** `1,860.09 MB → 1,037.51 MB` (**-44.2%**)
- **Cold Law Index Load:** `11.04 s → 7.95 s` (**-28.0%**)
- **Observability:** admin-only `GET /api/v1/admin/metrics` exposes per-route P50/P95/P99 latency and embedding cache hit/miss counts.

```bash
MOCK_LLM=1 python -m benchmarks.perf_benchmark --label optimized
python -m benchmarks.perf_benchmark --compare
```

---

> ⚠️ For educational purposes only. Does not constitute legal advice. Always consult a qualified professional.
