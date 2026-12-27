"""Lightweight, thread-safe performance observability (zero PII/secrets stored)."""

from __future__ import annotations

import threading
from collections import defaultdict, deque
from typing import Any, Deque, Dict

from src.rag.embedder import get_embedding_cache_stats


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[idx], 2)


class MetricsRegistry:
    """In-memory ring-buffer latency/status tracker per endpoint."""

    def __init__(self, max_samples: int = 500):
        self.max_samples = max_samples
        self._lock = threading.Lock()
        self._latencies: Dict[str, Deque[float]] = defaultdict(lambda: deque(maxlen=max_samples))
        self._counts: Dict[str, int] = defaultdict(int)
        self._errors: Dict[str, int] = defaultdict(int)

    def record(self, route: str, elapsed_ms: float, status_code: int) -> None:
        with self._lock:
            self._counts[route] += 1
            self._latencies[route].append(elapsed_ms)
            if status_code >= 400:
                self._errors[route] += 1

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            routes = {}
            for route, count in sorted(self._counts.items()):
                vals = list(self._latencies[route])
                routes[route] = {
                    "count": count,
                    "errors": self._errors.get(route, 0),
                    "p50_ms": _pct(vals, 50),
                    "p95_ms": _pct(vals, 95),
                    "p99_ms": _pct(vals, 99),
                }
        return {
            "routes": routes,
            "embedding_cache": get_embedding_cache_stats(),
        }

    def reset(self) -> None:
        with self._lock:
            self._latencies.clear()
            self._counts.clear()
            self._errors.clear()


_GLOBAL_METRICS = MetricsRegistry()


def get_metrics() -> MetricsRegistry:
    return _GLOBAL_METRICS
