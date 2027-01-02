"""Pure-stdlib lexical search fallback for low-memory environments (<= 512 MB RAM).

Used only when ``LOW_MEMORY_MODE=1`` so the API can run without loading PyTorch,
sentence-transformers, or FAISS while preserving full corpus and document Q&A flows.
"""

from __future__ import annotations

import math
import os
import re
from collections import Counter
from typing import List, Tuple

from langchain_core.documents import Document

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset({
    "the", "and", "for", "that", "with", "this", "from", "are", "was", "were",
    "have", "has", "had", "not", "but", "what", "when", "where", "which", "who",
    "will", "would", "shall", "should", "may", "might", "can", "could", "into",
    "under", "upon", "any", "all", "its", "their", "our", "your", "about", "than",
    "then", "there", "here", "such", "been", "being", "also", "more", "most",
})


def is_low_memory_mode() -> bool:
    return os.getenv("LOW_MEMORY_MODE", "").strip().lower() in ("1", "true", "yes", "on")


def _tokenize(text: str) -> List[str]:
    return [t for t in _TOKEN_RE.findall(text.lower()) if len(t) > 1 and t not in _STOPWORDS]


class LexicalIndex:
    """Lightweight BM25-style index over LangChain Documents using only Python stdlib."""

    def __init__(self, documents: List[Document], k1: float = 1.5, b: float = 0.75):
        self._docs = list(documents)
        self._k1 = k1
        self._b = b
        self._tf: List[Counter[str]] = []
        self._lens: List[int] = []
        df: Counter[str] = Counter()

        for doc in self._docs:
            meta_text = " ".join(
                str(doc.metadata.get(k, ""))
                for k in ("act_name", "abbreviation", "section", "title", "crime", "category")
            )
            tokens = _tokenize(f"{meta_text} {doc.page_content}")
            tf = Counter(tokens)
            self._tf.append(tf)
            self._lens.append(len(tokens))
            for term in tf:
                df[term] += 1

        n = len(self._docs)
        self._avg_len = (sum(self._lens) / n) if n else 1.0
        self._idf = {
            term: math.log(1.0 + (n - freq + 0.5) / (freq + 0.5))
            for term, freq in df.items()
        }

    @property
    def is_ready(self) -> bool:
        return bool(self._docs)

    @property
    def count(self) -> int:
        return len(self._docs)

    def similarity_search_with_score(self, query: str, k: int = 5) -> List[Tuple[Document, float]]:
        """Return top-k ``(Document, distance)`` tuples; lower distance = better match."""
        if not self._docs:
            return []
        q_terms = _tokenize(query)
        if not q_terms:
            return [(doc, 1.0) for doc in self._docs[:k]]

        scored: List[Tuple[float, int]] = []
        for idx, tf in enumerate(self._tf):
            dl = self._lens[idx]
            norm = self._k1 * (1.0 - self._b + self._b * (dl / self._avg_len))
            bm25 = 0.0
            for term in q_terms:
                freq = tf.get(term)
                if freq:
                    idf = self._idf.get(term, 0.0)
                    bm25 += idf * (freq * (self._k1 + 1.0)) / (freq + norm)
            if bm25 > 0.0:
                scored.append((bm25, idx))

        scored.sort(key=lambda item: item[0], reverse=True)
        top = scored[:k]
        if not top:
            return [(doc, 1.0) for doc in self._docs[:k]]

        # Convert BM25 relevance score into pseudo-distance in (0, 1] matching FAISS ordering
        return [(self._docs[idx], round(1.0 / (1.0 + bm25), 4)) for bm25, idx in top]

    def similarity_search(self, query: str, k: int = 5) -> List[Document]:
        return [doc for doc, _ in self.similarity_search_with_score(query, k=k)]
