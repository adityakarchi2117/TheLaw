# Performance Audit — TheLaw

**Environment:** Windows 10 (64-bit), Python 3.11.9, 12 CPU cores, 15.73 GB RAM (`MOCK_LLM=1`, local CPU).  
**Baseline artifact:** `benchmarks/baseline.json`

## Feature-Wise Bottleneck Map

| Feature | Baseline P50 | Severity | Root Cause | File / Function |
|---|---:|---|---|---|
| **Contract Analysis (`run_full_analysis`)** | `505.65 ms` (P95 `547.21 ms`) | **Critical** | BERT clause classification (`370.69 ms`, 73% of total) ran uncached with `torch.no_grad()`; LangGraph graph recompiled per request; `risk_node` ran 4 sequential `embed_query` + FAISS calls. | `src/graph/workflow.py`, `src/classification.py` |
| **Statute Index Cold Load** | `11,041.47 ms` | **High** | `load_index()` unconditionally called `load_all_laws()`, re-parsing all 12 JSON/TXT statute files (~4.2 MB) even when loading the prebuilt `data/law_index/` FAISS index. | `src/rag/law_index.py:load_index` |
| **Duplicate Law Index Singleton** | `+~500 MB RSS` | **High** | `workflow.py:_get_law_index()` instantiated a separate `LawIndexBuilder()` instead of reusing `src.rag.law_index.get_law_index()`. | `src/graph/workflow.py:_get_law_index` |
| **BERT Clause Batch Inference** | `370.69 ms` (P95 `381.65 ms`) | **High** | Used `torch.no_grad()` instead of `torch.inference_mode()`; no clause-level SHA-256 cache for repeated clauses or Streamlit reruns. | `src/classification.py` |
| **Case Research (`run_case_research`)** | `35.27 ms` (P95 `41.14 ms`) | **Medium** | `law_search_node` ran **two identical FAISS searches** (`search_laws(desc, k=8)` + `get_context_for_llm(desc, k=6)`) and recompiled the LangGraph workflow on every request. | `src/graph/workflow.py:law_search_node` |
| **Query Embedding & FAISS Search** | `9.30 ms` / `10.80 ms` | **Medium** | No LRU query embedding cache; `LawIndexBuilder.search()` bypassed `EmbeddingPipeline` and called LangChain's uncached `similarity_search_with_score`. | `src/rag/embedder.py`, `src/rag/law_index.py` |
| **Legal Document Gate** | `2.60 ms` (P95 `2.94 ms`) | **Low-Med** | `_find_terms()` dynamically compiled ~60 regexes (`re.findall(r'\b' + re.escape(term) + r'\b', ...)`) on every call. | `src/legal_detector.py:_find_terms` |
| **Streamlit Reruns** | `~370+ ms` / rerun | **High (UX)** | Every UI interaction re-segmented clauses, re-ran BERT `classify_batch()`, and regenerated ReportLab PDF bytes even for the exact same document. | `streamlit_app.py` |
| **SQLite Read Queries & API Compression** | `3.71–15.29 ms` | **Low** | Read-only queries (`verify_chain`, `query_events`, `list_documents`) used write transactions (`COMMIT`); no `GZipMiddleware` or endpoint latency telemetry. | `src/security/database.py`, `src/api/app.py` |

## Memory Observation
Baseline RSS rose from `32.06 MB` → `547.96 MB` (law index + `all-MiniLM-L6-v2` + PyTorch) → `595.06 MB` (BERT weights) → **`1,860.09 MB`** at end of benchmark (duplicate classifier + LangGraph recompilation + inference buffers).
