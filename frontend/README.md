# TheLaw React workspace

The repository has two independent interfaces. Streamlit runs on its own. React needs the FastAPI adapter and can run with Streamlit closed. Both use the repository's authentication, storage, models, LangGraph workflows and retrieval code.

## Run locally

On Windows, install the Python requirements and configure the server environment as described below. From the repository root, run `run.bat api` and `run.bat react` in separate Command Prompt windows. Use `run.bat api-mock` for mock LLM testing or `run.bat app` in a third window to start Streamlit alongside React. See the [Windows launcher reference](../README.md#windows-launcher).

Tested with Python 3.12, Node 22.20 and npm 10.9. Start in the repository root. Use an activated Python environment with the existing requirements. For a fresh environment in PowerShell run the following once.

```powershell
py -3.12 -m venv "$env:TEMP/thelaw-ui-env"
& "$env:TEMP/thelaw-ui-env/Scripts/Activate.ps1"
python -m pip install -r requirements.txt
```

Activate the same environment in both Python terminals. Configure the server environment before startup.

* Supply the same persistent `ENCRYPTION_MASTER_KEY` and `JWT_SECRET_KEY` to both processes. The encryption key needs at least 32 base64url-decoded bytes. Use the original keys for existing data. For a **new** installation generate two independent values by running `python -c "import secrets; print(secrets.token_urlsafe(32))"` twice. Keep values private. Ephemeral development defaults can make documents unreadable between processes or after restart.
* Use the same `SECURITY_DB_PATH`, `LOCAL_STORAGE_DIR` and `STORAGE_BACKEND` for shared accounts and encrypted documents. Existing settings and schema apply. Use separate disposable paths for tests.
* Configure `GROQ_API_KEY` or `GEMINI_API_KEY` in the server environment or the existing root .env. Preserve the repository's model assets, embedding cache and law indexes. Leave `MOCK_LLM` unset for provider calls. Set it to `1` only for the existing offline test provider. Embeddings still require model files.
* The frontend only needs the optional Vite proxy setting in [.env.example](.env.example). Set `API_TARGET` in frontend/.env.local if the adapter uses another address. Never put secrets in browser variables.

**Terminal 1** · original Streamlit at http://localhost:8501

```powershell
streamlit run streamlit_app.py
```

**Terminal 2** · adapter for React

```powershell
python -m uvicorn api_adapter.main:app --host 127.0.0.1 --port 8000
```

**Terminal 3** · React at http://localhost:5173

```powershell
cd frontend
npm ci
npm run dev
```

Choose Sign in or Create account. If you started with a file or draft, submit again after signing in. Ctrl/⌘ K opens tool search. Escape closes dialogs. Settings selects the model. Clearing a report leaves its original in My Documents. For hosting, serve the built dist/ with a history fallback to index.html and reverse proxy /api/ to the adapter over a trusted connection. Vite preview is for local checks.

## Feature parity

| Streamlit workflow | React equivalent | Details |
|---|---|---|
| Login, registration, organization, role, logout | Account dialog | Same v1 authentication. In-memory bearer session expires on timeout or reload. |
| Sidebar, limits, clear actions, provider check | Navigation, Settings, per-tool actions | Session counters, custom models, Groq and Gemini. API keys remain server-side. |
| Paste, PDF and Word ingestion | Document Simplifier | Drag and drop, TXT support, local PDF and text preview, DOCX metadata before submission and extracted text afterward. |
| Detection and safeguards | Report and Privacy review | Confidence, explanation, terms, chunk count, hash prefix, PII counts, injection and truncation warnings. |
| Simplify, risk and language | Resizable source and answer panels | Eight document output languages, regenerate, full screen and sanitized Markdown. |
| Clause classification | Clauses | Virtual list, search, high-risk filter, scores, first 15 plain-language summaries and negotiation tips. |
| Document questions | Q&A | Suggested questions, session history and citation checks. |
| Indian law research | Case Research | Examples, retrieved references, applicable sections, source details, explanation, history and statute-only search. |
| Compare two versions | Compare Contracts | Text inputs, average risk bars, direction, new high-risk count, summary, filterable side-by-side changes. |
| Reports | Copy, Text and PDF | Document and case PDFs from existing generators when available. Comparison exports text. |
| Admin controls | Security Admin | Audit verification, hourly alerts, clickable severity bars, sortable and paginated events, confirmed retention purge. |
| Additional existing API operations | My Documents | Search, sort, page, analyze, download, permission-based share, revoke and delete. |

## Integration and isolation

Only api_adapter/ was added outside the frontend. main.py calls the existing FastAPI factory. Existing v1 endpoints, dependencies, authentication middleware, file validation, storage, audit logging, law search and admin contracts remain intact. The existing analysis response omits parts of the Streamlit graph state needed for reports and clause review.

* GET /api/v1/workspace returns model choices, current provider, mock status and configured limits.
* POST /api/v1/workspace/{mode} accepts a provider and model with mode-specific document ID, language, text, second text/question and high-risk filter. The modes are document, clauses, ask, research, compare and connect. The adapter checks permissions, reopens authorized files, uses the existing privacy gateway and adds elapsed time, flags and optional PDF bytes encoded as base64.
* worker.py calls the same workflow, classifier, segmentation, comparison and chain functions. A single spawned worker serializes operations because the original retriever is process-global. Provider selection is scoped to each invocation. The worker clears retriever and session state afterward. Q&A re-ingests the authorized document to keep contexts separate. This costs time and memory. Concurrent requests queue. The 270-second server wait and 300-second browser timeout cannot stop an already running model call.
* React Query caches reads for one minute with query cancellation and invalidation. Zustand holds drafts and transient results. Mutations require user actions and a busy guard prevents overlapping submissions. Only theme preference persists in local storage. Scripts, raw HTML, remote Markdown images and unsafe links are excluded. Large PDF, table, secondary route and report modules load on demand.

## Checks and measurements

Use an isolated test database and storage, the same test keys for both Python processes and MOCK_LLM=1. Browser tests create a temporary-style account and upload documents that remain in that test store. Start both servers as above. Run the direct comparison from the root with pytest and httpx installed in the test environment.

```powershell
python -m pytest -q
python -m frontend.tests.verify_adapter
cd frontend
npm run lint
npm test
npm run build
npx playwright install chromium
npm run preview -- --host 127.0.0.1 --port 4187
```

Run the following in another terminal from the repository root. Setting STREAMLIT_URL enables the additional sign-in and analysis through the original interface.

```powershell
cd frontend
$env:STREAMLIT_URL='http://localhost:8501'
npm run e2e
```

| Local check | Observed outcome |
|---|---|
| Existing Python suite | 58 passed, one warning |
| Strict TypeScript, ESLint, Ruff and Vite production build | Passed. Rollup discarded misplaced annotation comments from Zod. |
| Vitest | 4 passed covering upload validation, sanitized output, disabled controls and network failure |
| Chromium Playwright | 2 passed including theme and navigation, real HTTP authentication, TXT upload, PDF download and preview, clauses, Q&A, research, comparison, retry after network failure, original download, admin reads and logout |
| PDF and DOCX probes | Both uploaded with HTTP 201 and analyzed with HTTP 200 |
| Cross-interface comparison | Both applications ran simultaneously. Same test account and contract produced matching confidence and explanation. A direct workflow comparison also matched raw text, legal status, confidence, terms, chunk count, simplified text and risk analysis. |
| Accessibility | No automated axe violations on the home screen at 1280 px light, 375 px dark and 768 px system. No page width overflow at these sizes. |

Final local production-preview sample on desktop headless Chromium with web-vitals and a 60-frame requestAnimationFrame sample during input and command palette use. LCP **1.888 s**, INP **16 ms**, CLS **0**, frame callback rate **60 Hz**. Entry JS **148.91 kB gzip**. These are local lab observations. Earlier runs varied with machine load. Frame callbacks do not measure every painted frame. No real-user percentile, mobile hardware benchmark or inference speedup is claimed.

## Limits and separate backend observations

* Live provider accuracy, latency and nondeterminism were not tested. Tests used the repository mock LLM with real upload, retrieval and workflow code. There is no streaming, token telemetry or invented percentage progress. Analysis and comparison may differ for inputs affected by configured privacy filtering and limits.
* Browser tests covered Chromium. Automated scans on selected states do not establish WCAG conformance. Destructive retention and document deletion, cross-user sharing, production S3 and external providers were not exercised.
* Existing development configuration generates ephemeral keys when omitted. Existing audit verification calls verify_chain() without an organization argument, while event listing is organization-filtered. Review the intended scope of the aggregate verification status before multi-tenant deployment. Neither behavior was changed.
* The original Streamlit entry point, backend technologies, services, databases and schema, prompts, models, embeddings, algorithms, business logic and dependencies are unchanged. No deployment or remote push was made.

## New source and configuration files

No pre-existing tracked files were edited, moved or deleted. Generated dependencies, build output and test artifacts are excluded.

```text
api_adapter/main.py
api_adapter/worker.py
frontend/.env.example
frontend/.gitignore
frontend/.npmrc
frontend/components.json
frontend/eslint.config.js
frontend/index.html
frontend/package-lock.json
frontend/package.json
frontend/public/compare.svg
frontend/public/court.svg
frontend/public/folder.svg
frontend/public/research.svg
frontend/src/App.tsx
frontend/src/components/layout/Modal.tsx
frontend/src/components/shared/Grid.tsx
frontend/src/components/shared/Report.tsx
frontend/src/components/ui/button.tsx
frontend/src/components/ui/skeleton.tsx
frontend/src/features/Pdf.tsx
frontend/src/features/Result.tsx
frontend/src/hooks/useSearch.ts
frontend/src/lib/utils.ts
frontend/src/main.tsx
frontend/src/pages/Admin.tsx
frontend/src/pages/Compare.tsx
frontend/src/pages/Document.tsx
frontend/src/pages/Library.tsx
frontend/src/pages/Research.tsx
frontend/src/services/api.ts
frontend/src/stores/work.ts
frontend/src/styles/app.css
frontend/src/types/index.ts
frontend/src/utils/files.ts
frontend/tests/browser/workspace.spec.ts
frontend/tests/unit/workspace.test.tsx
frontend/tests/verify_adapter.py
frontend/tsconfig.json
frontend/vite.config.ts
frontend/README.md
```
