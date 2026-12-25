# Retrieval Evaluation Report

- **Run timestamp:** 2026-12-25 04:26:25 UTC
- **Golden set:** `eval/data/golden.json` (30 questions across 9 Indian statutes)
- **Index:** `data/law_index/` (2310 indexed sections)
- **Dense retriever:** `sentence-transformers/all-MiniLM-L6-v2` + FAISS (L2 distance)
- **Reranker:** `cross-encoder/ms-marco-MiniLM-L-6-v2` (top-20 candidate pool → top-5)

## Overall Results (Top-5)

| Mode | Recall@5 | MRR@5 | Hits / Total | Avg Latency (ms/query) |
|---|---:|---:|---:|---:|
| Reranking OFF (FAISS) | 0.900 | 0.783 | 27/30 | 16.2 |
| Reranking ON (Cross-Encoder) | 0.900 | 0.833 | 27/30 | 1014.7 |

## Breakdown by Query Type

| Query Type | n | Recall@5 (OFF) | MRR@5 (OFF) | Recall@5 (ON) | MRR@5 (ON) |
|---|---:|---:|---:|---:|---:|
| direct | 10 | 1.000 | 0.883 | 1.000 | 1.000 |
| near_miss | 10 | 0.700 | 0.583 | 0.700 | 0.550 |
| paraphrased | 10 | 1.000 | 0.883 | 1.000 | 0.950 |

## Reranking Impact (Rank in Candidate Pool)

- **Improved:** 6 questions
- **Regressed:** 2 questions
- **Unchanged:** 22 questions

### Largest Improvements

- **Q03** (`IPC 304`): rank 18 → 7
- **Q01** (`IPC 302`): rank 3 → 1
- **Q04** (`IPC 378`): rank 2 → 1
- **Q10** (`CRPC 164`): rank 2 → 1
- **Q12** (`CRPC 438`): rank 3 → 2
- **Q21** (`CA2013 166`): rank 3 → 2

### Regressions

- **Q05** (`IPC 406`): rank 8 → 14
- **Q19** (`COI 356`): rank 1 → 2

## Baseline Failures — Reranking OFF (3/30)

| ID | Type | Expected | Pool Rank | Top-5 Retrieved | Question |
|---|---|---|---:|---|---|
| Q03 | near_miss | IPC 304 | 18 | IPC 307, IPC 352, IPC 334, IPC 302, IPC 337 | When someone kills a person without premeditation in a sudden fit of rage, what penalty applies? |
| Q05 | near_miss | IPC 406 | 8 | CA2013 36, CA2013 339, IPC 405, CA2013 57, CA2013 337 | A business partner was entrusted with company funds and used them for himself. What offence is this? |
| Q06 | near_miss | IPC 420 | >20 | MVA 51, CRPC 453, MVA 50, ICA 238, IEA 115 | Someone deceived a buyer with a fake promise to transfer ownership of a car and took the cash. What section applies? |

## Reranked Failures — Reranking ON (3/30)

| ID | Type | Expected | Pool Rank | Top-5 Retrieved | Question |
|---|---|---|---:|---|---|
| Q03 | near_miss | IPC 304 | 7 | IPC 352, IPC 334, IPC 300, IPC 303, IPC 302 | When someone kills a person without premeditation in a sudden fit of rage, what penalty applies? |
| Q05 | near_miss | IPC 406 | 14 | IPC 405, CA2013 339, CA2013 439, CA2013 57, CA2013 213 | A business partner was entrusted with company funds and used them for himself. What offence is this? |
| Q06 | near_miss | IPC 420 | >20 | MVA 50, CA2013 36, MVA 51, CA2013 238, CRPC 453 | Someone deceived a buyer with a fake promise to transfer ownership of a car and took the cash. What section applies? |

## Corpus Notes

- Golden questions were verified against the 2,310 indexed sections in `data/law_index/`.
- During corpus inspection, the TXT parser captured only 30 sections for `ITA` (missing later sections such as 43/66/79), and certain sections in other acts (e.g. `ICA 73`, `COI 226`, `CrPC 41A`) were absent from the index. Questions were chosen only from indexed sections; fixing the TXT parser is out of scope for this harness.
