# LLM-as-a-Judge Evaluation Report

- **Run timestamp:** 2026-12-25 04:29:24 UTC
- **Judge mode:** `mock` — Deterministic lexical/citation **heuristic mock judge** (`MOCK_LLM=1`, zero API cost). Re-run with `--mode live` and a Groq/Gemini API key to measure a real LLM judge.
- **Human-labelled set:** `eval/data/human_labels.json` (15 answers)
- **Parse errors:** 0/15 (recorded as errors, never converted to scores)

## Agreement vs Human Labels

| Metric | n | Exact Match | Within-1 Match | MAE |
|---|---:|---:|---:|---:|
| Faithfulness (1–5) | 15 | 0.267 | 0.867 | 0.87 |
| Correctness (1–5) | 15 | 0.600 | 0.867 | 0.53 |
| Citation support (bool) | 15 | 0.800 | N/A | N/A |

## Bias Checks

### Position Bias (Order Swap A/B vs B/A)
- Pairs tested: 5/5 valid (0 errors)
- Flips: 0 (0.0%)

### Verbosity Bias (Concise vs Neutral-Filler-Padded)
- Items tested: 6/6 valid (0 errors)
- Faithfulness mean delta (padded − concise): `-2.17` (↑0 / ↓6)
- Correctness mean delta (padded − concise): `-2.33` (↑0 / ↓6)

## Per-Item Agreement Details

| ID | Human F | Judge F | Human C | Judge C | Human Cite | Judge Cite | Status |
|---|---:|---:|---:|---:|---|---|---|
| H01 | 5 | 4 | 5 | 5 | True | True | ok |
| H02 | 1 | 3 | 1 | 3 | False | True | ok |
| H03 | 5 | 5 | 5 | 5 | True | True | ok |
| H04 | 3 | 1 | 2 | 1 | False | False | ok |
| H05 | 5 | 4 | 5 | 5 | True | True | ok |
| H06 | 1 | 1 | 1 | 2 | False | False | ok |
| H07 | 5 | 5 | 5 | 5 | True | True | ok |
| H08 | 4 | 3 | 3 | 4 | True | True | ok |
| H09 | 5 | 4 | 5 | 5 | True | True | ok |
| H10 | 1 | 2 | 1 | 2 | False | True | ok |
| H11 | 3 | 4 | 3 | 5 | False | True | ok |
| H12 | 5 | 4 | 5 | 5 | True | True | ok |
| H13 | 5 | 4 | 4 | 4 | True | True | ok |
| H14 | 1 | 1 | 1 | 1 | False | False | ok |
| H15 | 5 | 4 | 5 | 5 | True | True | ok |

## Limitations

- **Mock judge vs real LLM:** Under `--mode mock`, scores come from token F1 + citation-set overlap, which is why neutral filler padding *reduces* F1 precision here (a real LLM judge often exhibits the opposite *positive* verbosity bias).
- **Small human set:** 15 answers illustrate failure modes but are not statistically conclusive.
- **Judge is not ground truth:** Automated judging should complement, not replace, qualified legal review.
