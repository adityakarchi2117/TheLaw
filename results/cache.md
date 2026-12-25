# Semantic Cache Evaluation Report

- **Run timestamp:** 2026-12-25 04:33:28 UTC
- **Embedding model:** `sentence-transformers/all-MiniLM-L6-v2` (cosine similarity)
- **Pre-populated seeds:** 5 statute questions
- **Evaluation stream:** 20 queries (5 exact repeats, 6 paraphrases, 5 hard near-misses, 4 unrelated)
- **Measured uncached baseline latency:** `14.6 ms/query` (FAISS `k=3` + `MOCK_LLM=1` extractive chain)

## Threshold Sweep (0.85 – 0.97)

| Threshold | Hit Rate | True-Hit Recall | False Hits | False-Hit Rate (of Hits) | FP Rate (No-Match) | LLM Calls Saved | Avg Latency (ms) | No-Cache Avg (ms) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.85 | 45.0% (9/20) | 72.7% | 1 | 11.1% | 11.1% | 9/20 | 16.2 | 14.6 |
| 0.90 | 40.0% (8/20) | 63.6% | 1 | 12.5% | 11.1% | 8/20 | 16.9 | 14.6 |
| 0.93 | 30.0% (6/20) | 45.5% | 1 | 16.7% | 11.1% | 6/20 | 18.4 | 14.6 |
| 0.95 | 30.0% (6/20) | 45.5% | 1 | 16.7% | 11.1% | 6/20 | 18.4 | 14.6 |
| 0.97 | 25.0% (5/20) | 45.5% | 0 | 0.0% | 0.0% | 5/20 | 19.1 | 14.6 |

## Per-Query Similarity Inspection (Threshold = 0.93)

| ID | Kind | Expected | Closest Seed | Cosine Sim | Expect Hit | Actual Hit | Outcome |
|---|---|---|---|---:|---|---|---|
| E1 | exact_repeat | IPC-302 | IPC-302 | 1.000 | True | True | TP (true hit) |
| E2 | exact_repeat | CRPC-154 | CRPC-154 | 1.000 | True | True | TP (true hit) |
| E3 | exact_repeat | IEA-25 | IEA-25 | 1.000 | True | True | TP (true hit) |
| E4 | exact_repeat | CRPC-438 | CRPC-438 | 1.000 | True | True | TP (true hit) |
| E5 | exact_repeat | ICA-27 | ICA-27 | 1.000 | True | True | TP (true hit) |
| P1 | paraphrase | IPC-302 | IPC-302 | 0.905 | True | False | FN (miss) |
| P2 | paraphrase | CRPC-154 | CRPC-154 | 0.822 | True | False | FN (miss) |
| P3 | paraphrase | IEA-25 | IEA-25 | 0.803 | True | False | FN (miss) |
| P4 | paraphrase | CRPC-438 | CRPC-438 | 0.890 | True | False | FN (miss) |
| P5 | paraphrase | ICA-27 | ICA-27 | 0.910 | True | False | FN (miss) |
| P6 | paraphrase | IPC-302 | IPC-302 | 0.752 | True | False | FN (miss) |
| N1 | near_miss | IPC-307 | IPC-302 | 0.961 | False | True | **FP (false hit)** |
| N2 | near_miss | IPC-304 | IPC-302 | 0.748 | False | False | TN (reject) |
| N3 | near_miss | CRPC-436 | CRPC-438 | 0.755 | False | False | TN (reject) |
| N4 | near_miss | IEA-32 | IEA-25 | 0.358 | False | False | TN (reject) |
| N5 | near_miss | ICA-17 | ICA-27 | 0.591 | False | False | TN (reject) |
| U1 | unrelated | MVA-129 | IEA-25 | 0.188 | False | False | TN (reject) |
| U2 | unrelated | CA2013-135 | CRPC-154 | 0.389 | False | False | TN (reject) |
| U3 | unrelated | CPA-84 | ICA-27 | 0.354 | False | False | TN (reject) |
| U4 | unrelated | ITA-4 | CRPC-154 | 0.306 | False | False | TN (reject) |

## Limitations

- **Mock latency vs live API:** Uncached baseline latency uses `MOCK_LLM=1` locally (`~tens of ms`). With live Groq/Gemini calls (~500–2000 ms), each saved call yields dramatically larger end-to-end latency and cost savings.
- **Small synthetic stream:** 20 evaluation queries highlight exact-repeat, paraphrase, and near-miss boundaries (e.g. IPC 302 vs IPC 307), but production traffic distributions differ.
- **Cache invalidation:** Does not model index updates/versioning; in production, cache keys should include corpus/index version.
