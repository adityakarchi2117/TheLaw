# Performance Optimizations Implemented — TheLaw

| Optimization | File | Change & Rationale | Trade-Off |
|---|---|---|---|
| **Lazy corpus loading** | `src/rag/law_index.py` | Removed eager `load_all_laws()` from `load_index()`; derive `law_count` from `self._store.index.ntotal`. Avoids re-parsing 12 statute files on every startup. | First caller needing raw `LawSection` objects would call `load_all_laws()` explicitly (none do at query time). |
| **Single-search case research** | `src/rag/law_index.py`, `src/graph/workflow.py` | Added `search_laws_from_results()` and `format_results_for_llm()`. `law_search_node` runs one `search(desc, k=8)` instead of two duplicate FAISS searches. | None — identical outputs. |
| **Global law index singleton reuse** | `src/graph/workflow.py` | `_get_law_index()` delegates to `src.rag.law_index.get_law_index()` instead of instantiating a second `LawIndexBuilder`. | None — saves ~500 MB RSS when both paths execute in-process. |
| **Compiled LangGraph workflow reuse** | `src/graph/workflow.py` | Cached `_COMPILED_WORKFLOW` and `_COMPILED_CASE_WORKFLOW` at module level instead of recompiling graphs per request. | None — LangGraph compiled graphs are stateless between invocations. |
| **Batch risk-query embedding** | `src/graph/workflow.py` | `risk_node` calls `embed_texts(risk_queries)` once (4 queries in one PyTorch batch) + `similarity_search_by_vector`. | None — identical nearest-neighbor semantics. |
| **Bounded LRU query embedding cache** | `src/rag/embedder.py`, `src/rag/law_index.py` | Thread-safe `OrderedDict` cache (`maxsize=2048`) with hit/miss counters; `LawIndexBuilder.search()` routes through `embedder.embed_query()` + `similarity_search_with_score_by_vector()`. | Bounded RAM (~3 MB max for 2,048 × 384-d vectors). Tests using fake vector dims must clear cache in `finally`. |
| **BERT `inference_mode()` + clause SHA-256 cache** | `src/classification.py` | Replaced `torch.no_grad()` with faster `torch.inference_mode()` and added thread-safe SHA-256 LRU cache (`maxsize=2048`) for repeated clauses. | Only uncached unique clauses incur full forward pass. |
| **Precompiled regexes** | `src/legal_detector.py` | Precompiled all ~60 legal-term regexes into `_COMPILED_TERMS` at import time. | Negligible one-time import cost (<1 ms). |
| **Streamlit rerun caching** | `streamlit_app.py` | Cached `cached_clauses` (segmented + BERT-classified) and `pdf_report_bytes` inside `st.session_state.analysis_result`. | Memory holds one active document's report bytes per session. |
| **SQLite WAL tuning + read-only scope** | `src/security/database.py`, `src/security/audit.py`, `src/security/documents.py` | Added `PRAGMA synchronous=NORMAL`, `cache_size=-16000`, `temp_store=MEMORY`, and `read_connection()` for read-only SELECTs (no spurious `COMMIT`). | `synchronous=NORMAL` is WAL-crash-safe for application crashes (standard SQLite WAL recommendation). |
| **GZip + lightweight observability** | `src/security/observability.py`, `src/api/middleware.py`, `src/api/app.py` | Added `GZipMiddleware(minimum_size=1000)`, ring-buffer P50/P95/P99 tracker (zero PII/secrets), and admin-only `GET /api/v1/admin/metrics`. | Tiny per-request deque append overhead (<0.05 ms). |

## Configuration
All optimizations work out of the box with zero extra dependencies or infrastructure. Inspect live API route latencies and embedding cache hit/miss stats via `GET /api/v1/admin/metrics` (requires `admin:audit` permission).
