"""Phase 5: Embedding-keyed semantic cache.

Lives in ``eval/cache.py`` to keep existing ``src/`` modules untouched during
harness development; can be promoted to ``src/`` later as a thin wrapper.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass
from typing import Any, Callable, List, Optional, Sequence, Tuple


EmbedFn = Callable[[str], Sequence[float]]


@dataclass(frozen=True)
class CacheLookupResult:
    hit: bool
    answer: Optional[str]
    similarity: float
    matched_query: Optional[str]
    matched_key: Optional[str]


@dataclass
class _CacheEntry:
    query: str
    vector: List[float]
    answer: str
    key: Optional[str]


def _l2_normalize(vec: Sequence[float]) -> List[float]:
    norm = math.sqrt(sum(float(x) * float(x) for x in vec))
    if norm == 0.0:
        return [0.0 for _ in vec]
    return [float(x) / norm for x in vec]


def cosine_similarity(a: Sequence[float], b: Sequence[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    if len(a) != len(b) or not a:
        return 0.0
    na = math.sqrt(sum(float(x) * float(x) for x in a))
    nb = math.sqrt(sum(float(x) * float(x) for x in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    dot = sum(float(x) * float(y) for x, y in zip(a, b))
    return dot / (na * nb)


class SemanticCache:
    """In-memory semantic cache keyed by cosine similarity of query embeddings."""

    def __init__(self, embed_fn: EmbedFn, threshold: float = 0.93):
        if not (0.0 < threshold <= 1.0):
            raise ValueError(f"threshold must be in (0, 1], got {threshold}")
        self.embed_fn = embed_fn
        self.threshold = threshold
        self._entries: List[_CacheEntry] = []

    def __len__(self) -> int:
        return len(self._entries)

    def clear(self) -> None:
        self._entries.clear()

    def lookup_vector(self, query_vec: Sequence[float]) -> CacheLookupResult:
        """Look up an already-embedded query vector."""
        if not self._entries:
            return CacheLookupResult(False, None, 0.0, None, None)

        q_norm = _l2_normalize(query_vec)
        best_sim = -1.0
        best_entry: Optional[_CacheEntry] = None
        for entry in self._entries:
            sim = sum(x * y for x, y in zip(q_norm, entry.vector))
            if sim > best_sim:
                best_sim = sim
                best_entry = entry

        if best_entry is not None and best_sim >= self.threshold:
            return CacheLookupResult(
                hit=True,
                answer=best_entry.answer,
                similarity=best_sim,
                matched_query=best_entry.query,
                matched_key=best_entry.key,
            )
        return CacheLookupResult(
            hit=False,
            answer=None,
            similarity=max(best_sim, 0.0),
            matched_query=best_entry.query if best_entry else None,
            matched_key=best_entry.key if best_entry else None,
        )

    def get(self, query: str) -> CacheLookupResult:
        """Embed ``query`` and return cached answer if similarity >= threshold."""
        vec = self.embed_fn(query)
        return self.lookup_vector(vec)

    def put(self, query: str, answer: str, key: Optional[str] = None, vector: Optional[Sequence[float]] = None) -> None:
        """Insert a query/answer entry into the cache."""
        vec = vector if vector is not None else self.embed_fn(query)
        self._entries.append(_CacheEntry(query=query, vector=_l2_normalize(vec), answer=answer, key=key))

    def get_or_compute(
        self,
        query: str,
        compute_fn: Callable[[str], str],
        key: Optional[str] = None,
    ) -> Tuple[str, CacheLookupResult, float]:
        """Return ``(answer, lookup_result, elapsed_ms)``."""
        t0 = time.perf_counter()
        vec = self.embed_fn(query)
        res = self.lookup_vector(vec)
        if res.hit and res.answer is not None:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return res.answer, res, elapsed_ms

        answer = compute_fn(query)
        self.put(query, answer, key=key, vector=vec)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return answer, res, elapsed_ms
