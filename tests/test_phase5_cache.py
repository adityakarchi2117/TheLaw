"""Phase 5 tests: semantic cache threshold hit/miss and false-hit metrics."""

from __future__ import annotations

import pytest

from eval.cache import SemanticCache, cosine_similarity
from eval.cache_eval import score_cache_trace


def _toy_embed(text: str) -> list[float]:
    mapping = {
        "murder": [1.0, 0.0],
        "murder_close": [0.96, 0.28],   # cos ~ 0.96
        "murder_mid": [0.90, 0.4359],   # cos ~ 0.90
        "unrelated": [0.0, 1.0],        # cos = 0.0
    }
    return mapping[text]


def test_cosine_similarity_and_zero_vector_safety():
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert cosine_similarity([0.0, 0.0], [1.0, 0.0]) == pytest.approx(0.0)


def test_cache_hit_miss_across_thresholds():
    # At 0.93: murder_close (0.96) hits, murder_mid (0.90) misses
    cache = SemanticCache(embed_fn=_toy_embed, threshold=0.93)
    cache.put("murder", "IPC 302", key="IPC-302")

    exact = cache.get("murder")
    assert exact.hit is True and exact.answer == "IPC 302"

    close = cache.get("murder_close")
    assert close.hit is True and close.matched_key == "IPC-302"

    mid = cache.get("murder_mid")
    assert mid.hit is False and mid.answer is None

    unrel = cache.get("unrelated")
    assert unrel.hit is False

    # Lower threshold to 0.88: murder_mid now hits
    cache_low = SemanticCache(embed_fn=_toy_embed, threshold=0.88)
    cache_low.put("murder", "IPC 302", key="IPC-302")
    assert cache_low.get("murder_mid").hit is True

    # Raise threshold to 0.97: murder_close misses
    cache_high = SemanticCache(embed_fn=_toy_embed, threshold=0.97)
    cache_high.put("murder", "IPC 302", key="IPC-302")
    assert cache_high.get("murder_close").hit is False


def test_get_or_compute_saves_calls_on_hit():
    calls = {"n": 0}

    def compute(q: str) -> str:
        calls["n"] += 1
        return f"ans:{q}"

    cache = SemanticCache(embed_fn=_toy_embed, threshold=0.93)
    a1, r1, _ = cache.get_or_compute("murder", compute, key="IPC-302")
    a2, r2, _ = cache.get_or_compute("murder_close", compute, key="IPC-302")
    assert r1.hit is False and a1 == "ans:murder"
    assert r2.hit is True and a2 == "ans:murder"
    assert calls["n"] == 1


def test_score_cache_trace_false_hit_logic():
    records = [
        {"hit": True, "correct_hit": True, "expect_hit": True, "latency_ms": 5.0},   # TP
        {"hit": True, "correct_hit": False, "expect_hit": False, "latency_ms": 5.0}, # FP (false hit!)
        {"hit": False, "correct_hit": False, "expect_hit": True, "latency_ms": 20.0}, # FN
        {"hit": False, "correct_hit": False, "expect_hit": False, "latency_ms": 20.0}, # TN
    ]
    m = score_cache_trace(records)
    assert m["total"] == 4
    assert m["hits"] == 2
    assert m["hit_rate"] == pytest.approx(0.5)
    assert m["true_hits"] == 1
    assert m["false_hits"] == 1
    assert m["false_hit_rate_of_hits"] == pytest.approx(0.5)
    assert m["false_positive_rate_nomatch"] == pytest.approx(0.5)
    assert m["true_hit_recall"] == pytest.approx(0.5)
    assert m["llm_calls_saved"] == 2
    assert m["avg_latency_ms"] == pytest.approx(12.5)
