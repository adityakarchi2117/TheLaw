"""Phase 2 tests: Recall@k, MRR on toy rankings, and golden dataset integrity."""

from __future__ import annotations

from pathlib import Path

import pytest

from eval.retrieval_eval import (
    compute_metrics,
    load_golden,
    normalize_key,
    recall_at_k,
    reciprocal_rank,
)
from src.rag.law_corpus import load_all_laws


def test_recall_at_k_toy_rankings():
    ranked = [("IPC", "307"), ("IPC", "304"), ("IPC", "302"), ("CrPC", "154"), ("IEA", "25")]

    assert recall_at_k(ranked, ("IPC", "302"), k=5) == 1.0
    assert recall_at_k(ranked, ("ipc", "302"), k=3) == 1.0  # case-insensitive
    assert recall_at_k(ranked, ("IPC", "302"), k=2) == 0.0
    assert recall_at_k(ranked, ("COI", "21"), k=5) == 0.0


def test_reciprocal_rank_toy_rankings():
    ranked = [("IPC", "307"), ("IPC", "304"), ("IPC", "302"), ("CrPC", "154"), ("IEA", "25")]

    assert reciprocal_rank(ranked, ("IPC", "307"), k=5) == pytest.approx(1.0)
    assert reciprocal_rank(ranked, ("IPC", "304"), k=5) == pytest.approx(0.5)
    assert reciprocal_rank(ranked, ("IPC", "302"), k=5) == pytest.approx(1.0 / 3.0)
    assert reciprocal_rank(ranked, ("IEA", "25"), k=5) == pytest.approx(0.2)
    assert reciprocal_rank(ranked, ("IEA", "25"), k=3) == pytest.approx(0.0)
    assert reciprocal_rank(ranked, ("COI", "21"), k=5) == pytest.approx(0.0)


def test_compute_metrics_aggregation():
    rows = [
        {"query_type": "direct", "recall": 1.0, "rr": 1.0, "latency_ms": 10.0},
        {"query_type": "direct", "recall": 1.0, "rr": 0.5, "latency_ms": 20.0},
        {"query_type": "near_miss", "recall": 0.0, "rr": 0.0, "latency_ms": 30.0},
    ]
    m = compute_metrics(rows, k=5)

    assert m["total"] == 3
    assert m["hits"] == 2
    assert m["recall_at_k"] == pytest.approx(2.0 / 3.0)
    assert m["mrr"] == pytest.approx(0.5)
    assert m["avg_latency_ms"] == pytest.approx(20.0)
    assert m["by_type"]["direct"]["recall_at_k"] == pytest.approx(1.0)
    assert m["by_type"]["direct"]["mrr"] == pytest.approx(0.75)
    assert m["by_type"]["near_miss"]["recall_at_k"] == pytest.approx(0.0)


_CORPUS_DIR = Path(__file__).resolve().parent.parent / "data" / "legal_corpus"


def test_golden_dataset_structure_and_corpus_coverage():
    golden = load_golden()
    assert len(golden) == 30

    required_fields = {
        "id", "query_type", "question",
        "expected_abbreviation", "expected_section",
        "topic", "reference_answer",
    }
    valid_types = {"direct", "paraphrased", "near_miss"}
    ids = set()

    check_corpus = _CORPUS_DIR.exists() and any(_CORPUS_DIR.iterdir())
    indexed_keys = (
        {normalize_key(l.abbreviation, l.section) for l in load_all_laws()}
        if check_corpus
        else set()
    )
    for item in golden:
        assert required_fields.issubset(item.keys())
        assert item["query_type"] in valid_types
        assert item["id"] not in ids
        ids.add(item["id"])
        assert item["question"].strip()
        assert item["reference_answer"].strip()

        if check_corpus:
            key = normalize_key(item["expected_abbreviation"], item["expected_section"])
            assert key in indexed_keys, f"Golden item {item['id']} expects missing section {key}"
