"""Phase 2: Retrieval evaluation over the 30-question Indian statute golden set.

Compares FAISS dense retrieval (reranking OFF) vs FAISS + local cross-encoder
reranking (``cross-encoder/ms-marco-MiniLM-L-6-v2``, reranking ON).
Writes ``results/retrieval.md`` with Recall@5, MRR@5, breakdowns, and failures.

Usage:
    MOCK_LLM=1 python -m eval.retrieval_eval
"""

from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from src.rag.law_index import get_law_index

DEFAULT_GOLDEN_PATH = Path(__file__).resolve().parent / "data" / "golden.json"
DEFAULT_OUTPUT_PATH = Path(__file__).resolve().parent.parent / "results" / "retrieval.md"
DEFAULT_RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"


# ---------------------------------------------------------------------
# Pure metric functions (unit-tested in tests/test_phase2_retrieval.py)
# ---------------------------------------------------------------------

def normalize_key(abbreviation: str, section: str) -> Tuple[str, str]:
    """Normalize a (statute abbreviation, section) tuple for matching."""
    return (str(abbreviation).strip().upper(), str(section).strip().upper())


def recall_at_k(
    ranked_keys: Sequence[Tuple[str, str]],
    expected_key: Tuple[str, str],
    k: int = 5,
) -> float:
    """Return 1.0 if expected_key appears in the top-k ranked_keys, else 0.0."""
    target = normalize_key(*expected_key)
    top_k = [normalize_key(*rk) for rk in ranked_keys[:k]]
    return 1.0 if target in top_k else 0.0


def reciprocal_rank(
    ranked_keys: Sequence[Tuple[str, str]],
    expected_key: Tuple[str, str],
    k: Optional[int] = 5,
) -> float:
    """Return 1/rank (1-indexed) of expected_key within top-k (or full list if k=None)."""
    target = normalize_key(*expected_key)
    slice_keys = ranked_keys if k is None else ranked_keys[:k]
    for rank, rk in enumerate(slice_keys, start=1):
        if normalize_key(*rk) == target:
            return 1.0 / rank
    return 0.0


def compute_metrics(rows: Sequence[Dict[str, Any]], k: int = 5) -> Dict[str, Any]:
    """Aggregate Recall@k, MRR@k, and per-query-type breakdowns."""
    total = len(rows)
    if total == 0:
        return {"total": 0, "hits": 0, "recall_at_k": 0.0, "mrr": 0.0, "by_type": {}}

    hits = sum(1 for r in rows if r["recall"] >= 1.0)
    mean_recall = sum(r["recall"] for r in rows) / total
    mean_mrr = sum(r["rr"] for r in rows) / total

    by_type_buckets: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_type_buckets[r["query_type"]].append(r)

    by_type = {}
    for qtype, items in sorted(by_type_buckets.items()):
        n = len(items)
        by_type[qtype] = {
            "total": n,
            "hits": sum(1 for x in items if x["recall"] >= 1.0),
            "recall_at_k": sum(x["recall"] for x in items) / n,
            "mrr": sum(x["rr"] for x in items) / n,
        }

    avg_latency_ms = sum(r.get("latency_ms", 0.0) for r in rows) / total
    return {
        "total": total,
        "hits": hits,
        "recall_at_k": mean_recall,
        "mrr": mean_mrr,
        "avg_latency_ms": avg_latency_ms,
        "by_type": by_type,
    }


def load_golden(path: Path = DEFAULT_GOLDEN_PATH) -> List[Dict[str, Any]]:
    """Load the golden evaluation dataset from JSON."""
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _format_key(key: Tuple[str, str]) -> str:
    return f"{key[0]} {key[1]}"


def _load_cross_encoder(model_name: str) -> Tuple[Optional[Any], Optional[str]]:
    """Try loading a local/HF sentence-transformers CrossEncoder.

    Returns ``(model, None)`` on success or ``(None, error_message)`` on failure.
    Never fakes scores.
    """
    try:
        from sentence_transformers import CrossEncoder
        model = CrossEncoder(model_name)
        return model, None
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"


def evaluate_retrieval(
    golden: List[Dict[str, Any]],
    search_fn: Callable[[str, int], List[Tuple[Any, float]]],
    k: int = 5,
    candidate_k: int = 20,
    reranker: Optional[Any] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Run baseline FAISS retrieval and (if reranker provided) cross-encoder reranking."""
    baseline_rows: List[Dict[str, Any]] = []
    reranked_rows: List[Dict[str, Any]] = []

    for item in golden:
        query = item["question"]
        expected = normalize_key(item["expected_abbreviation"], item["expected_section"])

        t0 = time.perf_counter()
        candidates = search_fn(query, candidate_k)
        faiss_ms = (time.perf_counter() - t0) * 1000.0

        cand_keys = [
            normalize_key(doc.metadata.get("abbreviation", ""), doc.metadata.get("section", ""))
            for doc, _ in candidates
        ]
        cand_full_rank = next(
            (i for i, ck in enumerate(cand_keys, start=1) if ck == expected),
            None,
        )

        baseline_rows.append({
            "id": item["id"],
            "query_type": item["query_type"],
            "question": query,
            "expected": expected,
            "top_k": cand_keys[:k],
            "rank_in_pool": cand_full_rank,
            "recall": recall_at_k(cand_keys, expected, k=k),
            "rr": reciprocal_rank(cand_keys, expected, k=k),
            "latency_ms": faiss_ms,
        })

        if reranker is not None and candidates:
            t1 = time.perf_counter()
            pairs = [(query, doc.page_content) for doc, _ in candidates]
            scores = reranker.predict(pairs)
            rerank_ms = (time.perf_counter() - t1) * 1000.0

            scored = sorted(
                zip(cand_keys, scores),
                key=lambda x: float(x[1]),
                reverse=True,
            )
            reranked_keys = [ck for ck, _ in scored]
            rr_full_rank = next(
                (i for i, ck in enumerate(reranked_keys, start=1) if ck == expected),
                None,
            )

            reranked_rows.append({
                "id": item["id"],
                "query_type": item["query_type"],
                "question": query,
                "expected": expected,
                "top_k": reranked_keys[:k],
                "rank_in_pool": rr_full_rank,
                "recall": recall_at_k(reranked_keys, expected, k=k),
                "rr": reciprocal_rank(reranked_keys, expected, k=k),
                "latency_ms": faiss_ms + rerank_ms,
            })

    return baseline_rows, reranked_rows


def render_markdown_report(
    baseline_rows: List[Dict[str, Any]],
    reranked_rows: List[Dict[str, Any]],
    *,
    k: int,
    candidate_k: int,
    index_stats: Dict[str, Any],
    reranker_model: str,
    reranker_error: Optional[str],
) -> str:
    """Render a concise, honest Markdown evaluation report."""
    base_m = compute_metrics(baseline_rows, k=k)
    rr_m = compute_metrics(reranked_rows, k=k) if reranked_rows else None
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    lines: List[str] = [
        "# Retrieval Evaluation Report",
        "",
        f"- **Run timestamp:** {timestamp}",
        f"- **Golden set:** `eval/data/golden.json` ({len(baseline_rows)} questions across 9 Indian statutes)",
        f"- **Index:** `data/law_index/` ({index_stats.get('law_count', '?')} indexed sections)",
        f"- **Dense retriever:** `sentence-transformers/all-MiniLM-L6-v2` + FAISS (L2 distance)",
        f"- **Reranker:** `{reranker_model}` (top-{candidate_k} candidate pool → top-{k})",
        "",
        "## Overall Results (Top-5)",
        "",
        "| Mode | Recall@5 | MRR@5 | Hits / Total | Avg Latency (ms/query) |",
        "|---|---:|---:|---:|---:|",
        f"| Reranking OFF (FAISS) | {base_m['recall_at_k']:.3f} | {base_m['mrr']:.3f} | {base_m['hits']}/{base_m['total']} | {base_m['avg_latency_ms']:.1f} |",
    ]

    if rr_m is not None:
        lines.append(
            f"| Reranking ON (Cross-Encoder) | {rr_m['recall_at_k']:.3f} | {rr_m['mrr']:.3f} | {rr_m['hits']}/{rr_m['total']} | {rr_m['avg_latency_ms']:.1f} |"
        )
    else:
        lines.append(f"| Reranking ON (Cross-Encoder) | unavailable | unavailable | N/A | N/A |")
        lines.extend([
            "",
            f"> **Reranker note:** Could not load `{reranker_model}` ({reranker_error}). No reranked metrics are reported.",
        ])

    # Per query-type breakdown
    lines.extend(["", "## Breakdown by Query Type", ""])
    lines.append("| Query Type | n | Recall@5 (OFF) | MRR@5 (OFF) | Recall@5 (ON) | MRR@5 (ON) |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    for qtype, bm in base_m["by_type"].items():
        if rr_m is not None and qtype in rr_m["by_type"]:
            rm = rr_m["by_type"][qtype]
            lines.append(
                f"| {qtype} | {bm['total']} | {bm['recall_at_k']:.3f} | {bm['mrr']:.3f} | {rm['recall_at_k']:.3f} | {rm['mrr']:.3f} |"
            )
        else:
            lines.append(
                f"| {qtype} | {bm['total']} | {bm['recall_at_k']:.3f} | {bm['mrr']:.3f} | N/A | N/A |"
            )

    # Rank changes summary when reranker ran
    if reranked_rows:
        improved, regressed, unchanged = [], [], []
        for b, r in zip(baseline_rows, reranked_rows):
            br = b["rank_in_pool"] or 999
            rr = r["rank_in_pool"] or 999
            if rr < br:
                improved.append((b["id"], _format_key(b["expected"]), br, rr))
            elif rr > br:
                regressed.append((b["id"], _format_key(b["expected"]), br, rr))
            else:
                unchanged.append(b["id"])

        lines.extend([
            "",
            "## Reranking Impact (Rank in Candidate Pool)",
            "",
            f"- **Improved:** {len(improved)} questions",
            f"- **Regressed:** {len(regressed)} questions",
            f"- **Unchanged:** {len(unchanged)} questions",
        ])

        if improved:
            lines.extend(["", "### Largest Improvements", ""])
            for qid, exp, br, rr in sorted(improved, key=lambda x: x[3] - x[2])[:10]:
                br_s = str(br) if br < 999 else f">{candidate_k}"
                lines.append(f"- **{qid}** (`{exp}`): rank {br_s} → {rr}")

        if regressed:
            lines.extend(["", "### Regressions", ""])
            for qid, exp, br, rr in sorted(regressed, key=lambda x: x[3] - x[2], reverse=True)[:10]:
                rr_s = str(rr) if rr < 999 else f">{candidate_k}"
                lines.append(f"- **{qid}** (`{exp}`): rank {br} → {rr_s}")

    # Per-question failures (baseline)
    base_failures = [r for r in baseline_rows if r["recall"] < 1.0]
    lines.extend(["", f"## Baseline Failures — Reranking OFF ({len(base_failures)}/{len(baseline_rows)})", ""])
    if not base_failures:
        lines.append("None.")
    else:
        lines.append("| ID | Type | Expected | Pool Rank | Top-5 Retrieved | Question |")
        lines.append("|---|---|---|---:|---|---|")
        for f in base_failures:
            top5 = ", ".join(_format_key(x) for x in f["top_k"])
            pr = str(f["rank_in_pool"]) if f["rank_in_pool"] is not None else f">{candidate_k}"
            lines.append(f"| {f['id']} | {f['query_type']} | {_format_key(f['expected'])} | {pr} | {top5} | {f['question']} |")

    # Per-question failures (reranked)
    if reranked_rows:
        rr_failures = [r for r in reranked_rows if r["recall"] < 1.0]
        lines.extend(["", f"## Reranked Failures — Reranking ON ({len(rr_failures)}/{len(reranked_rows)})", ""])
        if not rr_failures:
            lines.append("None.")
        else:
            lines.append("| ID | Type | Expected | Pool Rank | Top-5 Retrieved | Question |")
            lines.append("|---|---|---|---:|---|---|")
            for f in rr_failures:
                top5 = ", ".join(_format_key(x) for x in f["top_k"])
                pr = str(f["rank_in_pool"]) if f["rank_in_pool"] is not None else f">{candidate_k}"
                lines.append(f"| {f['id']} | {f['query_type']} | {_format_key(f['expected'])} | {pr} | {top5} | {f['question']} |")

    lines.extend([
        "",
        "## Corpus Notes",
        "",
        "- Golden questions were verified against the 2,310 indexed sections in `data/law_index/`.",
        "- During corpus inspection, the TXT parser captured only 30 sections for `ITA` (missing later sections such as 43/66/79), and certain sections in other acts (e.g. `ICA 73`, `COI 226`, `CrPC 41A`) were absent from the index. Questions were chosen only from indexed sections; fixing the TXT parser is out of scope for this harness.",
        "",
    ])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run retrieval evaluation (FAISS vs Cross-Encoder rerank).")
    parser.add_argument("--golden", type=Path, default=DEFAULT_GOLDEN_PATH)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--candidate-k", type=int, default=20)
    parser.add_argument("--reranker-model", default=DEFAULT_RERANKER_MODEL)
    parser.add_argument("--no-rerank", action="store_true", help="Skip loading the cross-encoder reranker.")
    args = parser.parse_args()

    golden = load_golden(args.golden)
    index = get_law_index()

    reranker = None
    reranker_error = None
    if args.no_rerank:
        reranker_error = "skipped via --no-rerank"
    else:
        print(f"Loading cross-encoder reranker: {args.reranker_model} ...")
        reranker, reranker_error = _load_cross_encoder(args.reranker_model)
        if reranker_error:
            print(f"WARNING: cross-encoder unavailable ({reranker_error})")

    print(f"Evaluating {len(golden)} questions (k={args.k}, candidate_k={args.candidate_k}) ...")
    baseline_rows, reranked_rows = evaluate_retrieval(
        golden,
        search_fn=index.search,
        k=args.k,
        candidate_k=args.candidate_k,
        reranker=reranker,
    )

    report = render_markdown_report(
        baseline_rows,
        reranked_rows,
        k=args.k,
        candidate_k=args.candidate_k,
        index_stats=index.stats(),
        reranker_model=args.reranker_model,
        reranker_error=reranker_error,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report, encoding="utf-8")

    bm = compute_metrics(baseline_rows, k=args.k)
    print(f"\nReranking OFF: Recall@{args.k}={bm['recall_at_k']:.3f}, MRR@{args.k}={bm['mrr']:.3f} ({bm['hits']}/{bm['total']})")
    if reranked_rows:
        rm = compute_metrics(reranked_rows, k=args.k)
        print(f"Reranking ON : Recall@{args.k}={rm['recall_at_k']:.3f}, MRR@{args.k}={rm['mrr']:.3f} ({rm['hits']}/{rm['total']})")
    print(f"Report written to {args.output}")


if __name__ == "__main__":
    main()
