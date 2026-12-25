"""Phase 1 smoke test: verify statute FAISS retrieval, metadata, and MOCK_LLM.

Usage:
    MOCK_LLM=1 python -m eval.smoke
    MOCK_LLM=1 python -m eval.smoke --query "What is the punishment for murder under IPC?" --k 5
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

# Default to MOCK_LLM=1 if caller didn't explicitly disable it
os.environ.setdefault("MOCK_LLM", "1")

from src.rag.law_index import get_law_index  # noqa: E402
from src.chains.case_chain import analyze_case  # noqa: E402


REQUIRED_METADATA_KEYS = ("act_name", "abbreviation", "section", "title", "source")


def run_smoke(query: str, k: int = 5) -> int:
    print(f"=== Smoke Check (MOCK_LLM={os.environ.get('MOCK_LLM')}) ===")
    print(f"Query: {query}")
    print(f"Top-k: {k}\n")

    index = get_law_index()
    print(f"Index stats: {index.stats()}\n")

    results = index.search(query, k=k)
    if not results:
        print("FAIL: retrieval returned 0 documents.")
        return 1

    missing_any = False
    for rank, (doc, score) in enumerate(results, 1):
        meta = doc.metadata or {}
        missing = [key for key in REQUIRED_METADATA_KEYS if not str(meta.get(key, "")).strip()]
        if missing:
            missing_any = True
        print(
            f"[{rank}] L2={score:.4f} | "
            f"{meta.get('abbreviation', '?')} Sec {meta.get('section', '?')} | "
            f"act={meta.get('act_name', '?')} | "
            f"source={meta.get('source', '?')} | "
            f"title={str(meta.get('title', ''))[:60]}"
        )
        if missing:
            print(f"    WARNING: missing metadata keys: {missing}")

    print("\n--- Metadata check ---")
    print("PASS: all top-k chunks contain required metadata." if not missing_any else "WARN: some chunks missing metadata.")

    print("\n--- Mock LLM chain check (analyze_case) ---")
    context = index.get_context_for_llm(query, k=min(k, 3))
    answer = analyze_case(query, context, brief=True)
    print(answer)

    results_dir = Path(__file__).resolve().parent.parent / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Smoke-test statute retrieval and mock LLM.")
    parser.add_argument(
        "--query",
        default="What is the punishment for murder?",
        help="Statute question to retrieve against the FAISS index.",
    )
    parser.add_argument("--k", type=int, default=5, help="Number of chunks to retrieve.")
    args = parser.parse_args()
    raise SystemExit(run_smoke(args.query, k=args.k))


if __name__ == "__main__":
    main()
