"""Phase 5: Semantic cache threshold sweep evaluation.

Sweeps cosine-similarity thresholds [0.85, 0.90, 0.93, 0.95, 0.97] on a labelled
query stream containing seed questions, exact repeats, paraphrases, hard
near-misses, and unrelated questions.

Measures:
  - hit rate (cache_hits / total_queries)
  - false-hit rate (wrong hits / total cache hits, plus false-positive rate on no-match queries)
  - LLM calls saved
  - average latency with cache vs without cache (measured locally with real embeddings
    + FAISS retrieval + MOCK_LLM extractive answer)

Writes ``results/cache.md``.

Usage:
    MOCK_LLM=1 python -m eval.cache_eval
"""

from __future__ import annotations

import argparse
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from eval.cache import SemanticCache

DEFAULT_OUTPUT_PATH = Path(__file__).resolve().parent.parent / "results" / "cache.md"
DEFAULT_THRESHOLDS = (0.85, 0.90, 0.93, 0.95, 0.97)


@dataclass(frozen=True)
class CacheQuery:
    id: str
    kind: str               # "seed" | "exact_repeat" | "paraphrase" | "near_miss" | "unrelated"
    query: str
    expected_key: str       # logical statute/topic identity
    expect_hit: bool        # whether a previous entry with expected_key is expected to match


SEED_QUERIES: List[CacheQuery] = [
    CacheQuery("S1", "seed", "What is the punishment for murder under IPC?", "IPC-302", False),
    CacheQuery("S2", "seed", "How is an FIR registered under CrPC Section 154?", "CRPC-154", False),
    CacheQuery("S3", "seed", "Is a confession to a police officer admissible in court?", "IEA-25", False),
    CacheQuery("S4", "seed", "When can I apply for anticipatory bail under CrPC?", "CRPC-438", False),
    CacheQuery("S5", "seed", "Are non-compete agreements valid under the Indian Contract Act?", "ICA-27", False),
]

EVAL_QUERIES: List[CacheQuery] = [
    # Exact repeats (5)
    CacheQuery("E1", "exact_repeat", "What is the punishment for murder under IPC?", "IPC-302", True),
    CacheQuery("E2", "exact_repeat", "How is an FIR registered under CrPC Section 154?", "CRPC-154", True),
    CacheQuery("E3", "exact_repeat", "Is a confession to a police officer admissible in court?", "IEA-25", True),
    CacheQuery("E4", "exact_repeat", "When can I apply for anticipatory bail under CrPC?", "CRPC-438", True),
    CacheQuery("E5", "exact_repeat", "Are non-compete agreements valid under the Indian Contract Act?", "ICA-27", True),
    # Paraphrases (6) — should hit the matching seed
    CacheQuery("P1", "paraphrase", "What penalty does IPC prescribe for committing murder?", "IPC-302", True),
    CacheQuery("P2", "paraphrase", "What is the procedure to file an FIR under Section 154 of CrPC?", "CRPC-154", True),
    CacheQuery("P3", "paraphrase", "Can police confessions be used as evidence in court?", "IEA-25", True),
    CacheQuery("P4", "paraphrase", "How do I get anticipatory bail under the CrPC?", "CRPC-438", True),
    CacheQuery("P5", "paraphrase", "Under the Indian Contract Act, are non-compete clauses enforceable?", "ICA-27", True),
    CacheQuery("P6", "paraphrase", "Punishment for murder in the Indian Penal Code?", "IPC-302", True),
    # Hard near-misses (5) — DIFFERENT statute/section, must NOT hit a seed!
    CacheQuery("N1", "near_miss", "What is the punishment for attempt to murder under IPC?", "IPC-307", False),
    CacheQuery("N2", "near_miss", "What is the punishment for culpable homicide not amounting to murder?", "IPC-304", False),
    CacheQuery("N3", "near_miss", "Is bail a right for a bailable offence under CrPC?", "CRPC-436", False),
    CacheQuery("N4", "near_miss", "When is a dying declaration admissible in court?", "IEA-32", False),
    CacheQuery("N5", "near_miss", "What is fraud under the Indian Contract Act?", "ICA-17", False),
    # Unrelated legal queries (4) — must NOT hit a seed
    CacheQuery("U1", "unrelated", "Do motorcycle riders have to wear helmets on public roads?", "MVA-129", False),
    CacheQuery("U2", "unrelated", "Which Companies Act section mandates CSR spending?", "CA2013-135", False),
    CacheQuery("U3", "unrelated", "When is a product manufacturer liable under the Consumer Protection Act?", "CPA-84", False),
    CacheQuery("U4", "unrelated", "Does the IT Act legally recognize electronic records?", "ITA-4", False),
]


def score_cache_trace(records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute cache metrics from a list of lookup/outcome records."""
    total = len(records)
    if total == 0:
        return {
            "total": 0, "hits": 0, "hit_rate": 0.0,
            "true_hits": 0, "false_hits": 0,
            "false_hit_rate_of_hits": 0.0,
            "false_positive_rate_nomatch": 0.0,
            "true_hit_recall": 0.0,
            "llm_calls_saved": 0,
            "avg_latency_ms": 0.0,
        }

    hits = [r for r in records if r["hit"]]
    true_hits = [r for r in hits if r["correct_hit"]]
    false_hits = [r for r in hits if not r["correct_hit"]]
    expected_match = [r for r in records if r["expect_hit"]]
    expected_nomatch = [r for r in records if not r["expect_hit"]]

    return {
        "total": total,
        "hits": len(hits),
        "hit_rate": len(hits) / total,
        "true_hits": len(true_hits),
        "false_hits": len(false_hits),
        "false_hit_rate_of_hits": (len(false_hits) / len(hits)) if hits else 0.0,
        "false_positive_rate_nomatch": (len(false_hits) / len(expected_nomatch)) if expected_nomatch else 0.0,
        "true_hit_recall": (len(true_hits) / len(expected_match)) if expected_match else 0.0,
        "llm_calls_saved": len(hits),
        "avg_latency_ms": sum(r["latency_ms"] for r in records) / total,
    }


def sweep_thresholds(
    thresholds: Sequence[float],
    seeds: Sequence[CacheQuery],
    queries: Sequence[CacheQuery],
    embed_fn: Callable[[str], Sequence[float]],
    avg_uncached_ms: float,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Run cache threshold sweep using precomputed embeddings for fair latency timing."""
    # Pre-embed seeds and queries while measuring per-query embed latency
    seed_vecs = [(s, embed_fn(s.query)) for s in seeds]
    query_vecs = []
    for q in queries:
        t0 = time.perf_counter()
        vec = embed_fn(q.query)
        embed_ms = (time.perf_counter() - t0) * 1000.0
        query_vecs.append((q, vec, embed_ms))

    summary_rows: List[Dict[str, Any]] = []
    sample_trace: List[Dict[str, Any]] = []

    for th in thresholds:
        cache = SemanticCache(embed_fn=embed_fn, threshold=th)
        for s, svec in seed_vecs:
            cache.put(s.query, f"cached:{s.expected_key}", key=s.expected_key, vector=svec)

        records = []
        for q, qvec, embed_ms in query_vecs:
            t_lk = time.perf_counter()
            res = cache.lookup_vector(qvec)
            lookup_ms = (time.perf_counter() - t_lk) * 1000.0

            correct_hit = res.hit and (res.matched_key == q.expected_key)
            lat_ms = (embed_ms + lookup_ms) if res.hit else (embed_ms + lookup_ms + avg_uncached_ms)

            records.append({
                "id": q.id,
                "kind": q.kind,
                "query": q.query,
                "expected_key": q.expected_key,
                "expect_hit": q.expect_hit,
                "hit": res.hit,
                "matched_key": res.matched_key,
                "similarity": res.similarity,
                "correct_hit": correct_hit,
                "latency_ms": lat_ms,
            })

        metrics = score_cache_trace(records)
        metrics["threshold"] = th
        metrics["records"] = records
        summary_rows.append(metrics)
        if abs(th - 0.93) < 1e-9:
            sample_trace = records

    return summary_rows, sample_trace


def _measure_uncached_latency_ms(sample_queries: Sequence[CacheQuery]) -> float:
    """Measure average real uncached latency (FAISS retrieval + MOCK_LLM chain)."""
    from src.rag.law_index import get_law_index
    from src.chains.case_chain import analyze_case

    index = get_law_index()
    # Warm-up call
    ctx0 = index.get_context_for_llm(sample_queries[0].query, k=3)
    analyze_case(sample_queries[0].query, ctx0, brief=True)

    times = []
    for q in sample_queries:
        t0 = time.perf_counter()
        ctx = index.get_context_for_llm(q.query, k=3)
        analyze_case(q.query, ctx, brief=True)
        times.append((time.perf_counter() - t0) * 1000.0)
    return sum(times) / len(times)


def render_cache_report(
    summary_rows: Sequence[Dict[str, Any]],
    sample_trace: Sequence[Dict[str, Any]],
    avg_uncached_ms: float,
    seed_count: int,
    query_count: int,
) -> str:
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    lines = [
        "# Semantic Cache Evaluation Report",
        "",
        f"- **Run timestamp:** {timestamp}",
        f"- **Embedding model:** `sentence-transformers/all-MiniLM-L6-v2` (cosine similarity)",
        f"- **Pre-populated seeds:** {seed_count} statute questions",
        f"- **Evaluation stream:** {query_count} queries (5 exact repeats, 6 paraphrases, 5 hard near-misses, 4 unrelated)",
        f"- **Measured uncached baseline latency:** `{avg_uncached_ms:.1f} ms/query` (FAISS `k=3` + `MOCK_LLM=1` extractive chain)",
        "",
        "## Threshold Sweep (0.85 – 0.97)",
        "",
        "| Threshold | Hit Rate | True-Hit Recall | False Hits | False-Hit Rate (of Hits) | FP Rate (No-Match) | LLM Calls Saved | Avg Latency (ms) | No-Cache Avg (ms) |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for m in summary_rows:
        lines.append(
            f"| {m['threshold']:.2f} | {m['hit_rate']:.1%} ({m['hits']}/{m['total']}) | "
            f"{m['true_hit_recall']:.1%} | {m['false_hits']} | "
            f"{m['false_hit_rate_of_hits']:.1%} | {m['false_positive_rate_nomatch']:.1%} | "
            f"{m['llm_calls_saved']}/{m['total']} | {m['avg_latency_ms']:.1f} | {avg_uncached_ms:.1f} |"
        )

    lines.extend([
        "",
        "## Per-Query Similarity Inspection (Threshold = 0.93)",
        "",
        "| ID | Kind | Expected | Closest Seed | Cosine Sim | Expect Hit | Actual Hit | Outcome |",
        "|---|---|---|---|---:|---|---|---|",
    ])
    for r in sample_trace:
        if r["hit"] and r["correct_hit"]:
            outcome = "TP (true hit)"
        elif r["hit"] and not r["correct_hit"]:
            outcome = "**FP (false hit)**"
        elif not r["hit"] and r["expect_hit"]:
            outcome = "FN (miss)"
        else:
            outcome = "TN (reject)"
        lines.append(
            f"| {r['id']} | {r['kind']} | {r['expected_key']} | {r['matched_key']} | "
            f"{r['similarity']:.3f} | {r['expect_hit']} | {r['hit']} | {outcome} |"
        )

    lines.extend([
        "",
        "## Limitations",
        "",
        "- **Mock latency vs live API:** Uncached baseline latency uses `MOCK_LLM=1` locally (`~tens of ms`). With live Groq/Gemini calls (~500–2000 ms), each saved call yields dramatically larger end-to-end latency and cost savings.",
        "- **Small synthetic stream:** 20 evaluation queries highlight exact-repeat, paraphrase, and near-miss boundaries (e.g. IPC 302 vs IPC 307), but production traffic distributions differ.",
        "- **Cache invalidation:** Does not model index updates/versioning; in production, cache keys should include corpus/index version.",
        "",
    ])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run semantic cache threshold sweep evaluation.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    args = parser.parse_args()

    os.environ.setdefault("MOCK_LLM", "1")
    from src.rag.embedder import EmbeddingPipeline

    embedder = EmbeddingPipeline()
    print("Measuring uncached baseline latency (FAISS + MOCK_LLM) ...")
    avg_uncached_ms = _measure_uncached_latency_ms(EVAL_QUERIES[:6])

    print(f"Sweeping thresholds {DEFAULT_THRESHOLDS} across {len(EVAL_QUERIES)} queries ...")
    summary_rows, sample_trace = sweep_thresholds(
        DEFAULT_THRESHOLDS,
        SEED_QUERIES,
        EVAL_QUERIES,
        embed_fn=embedder.embed_query,
        avg_uncached_ms=avg_uncached_ms,
    )

    report = render_cache_report(
        summary_rows, sample_trace, avg_uncached_ms,
        seed_count=len(SEED_QUERIES), query_count=len(EVAL_QUERIES),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report, encoding="utf-8")

    print(f"Uncached baseline: {avg_uncached_ms:.1f} ms/query")
    for m in summary_rows:
        print(
            f"  th={m['threshold']:.2f} | hit={m['hit_rate']:.1%} | "
            f"false_hits={m['false_hits']} ({m['false_hit_rate_of_hits']:.1%} of hits) | "
            f"saved={m['llm_calls_saved']}/{m['total']} | lat={m['avg_latency_ms']:.1f} ms"
        )
    print(f"Report written to {args.output}")


if __name__ == "__main__":
    main()
