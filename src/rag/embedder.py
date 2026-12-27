"""Embedding Pipeline — sentence-transformers via LangChain.

Wraps HuggingFaceEmbeddings for compatibility with FAISS and LangChain
retrieval chains.  Embeddings are cached per-model to avoid reloading.
"""

import logging
import threading
from collections import OrderedDict
from typing import Dict, List, Optional
from functools import lru_cache

from langchain_huggingface import HuggingFaceEmbeddings

logger = logging.getLogger(__name__)

# Defaults

DEFAULT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DEFAULT_DEVICE = "cpu"
DEFAULT_BATCH_SIZE = 64
DEFAULT_QUERY_CACHE_SIZE = 2048

_QUERY_CACHE: "OrderedDict[tuple[str, str], List[float]]" = OrderedDict()
_QUERY_CACHE_LOCK = threading.Lock()
_CACHE_HITS = 0
_CACHE_MISSES = 0


def get_embedding_cache_stats() -> Dict[str, int]:
    """Return thread-safe query embedding cache hit/miss statistics."""
    with _QUERY_CACHE_LOCK:
        return {"size": len(_QUERY_CACHE), "hits": _CACHE_HITS, "misses": _CACHE_MISSES}


def clear_embedding_cache() -> None:
    """Clear the cached query embeddings."""
    global _CACHE_HITS, _CACHE_MISSES
    with _QUERY_CACHE_LOCK:
        _QUERY_CACHE.clear()
        _CACHE_HITS = 0
        _CACHE_MISSES = 0


@lru_cache(maxsize=4)
def _get_embeddings_model(
    model_name: str = DEFAULT_MODEL,
    device: str = DEFAULT_DEVICE,
) -> HuggingFaceEmbeddings:
    """Singleton factory — loads model once and caches it."""
    logger.info(f"Loading embedding model: {model_name} on {device}")
    return HuggingFaceEmbeddings(
        model_name=model_name,
        model_kwargs={"device": device},
        encode_kwargs={
            "normalize_embeddings": True,
            "batch_size": DEFAULT_BATCH_SIZE,
        },
    )


class EmbeddingPipeline:
    """Produces dense vector embeddings for text using sentence-transformers."""

    def __init__(
        self,
        model_name: str = DEFAULT_MODEL,
        device: str = DEFAULT_DEVICE,
    ):
        self.model_name = model_name
        self.device = device
        self._model: Optional[HuggingFaceEmbeddings] = None

    @property
    def model(self) -> HuggingFaceEmbeddings:
        """Lazy-loaded, cached embedding model."""
        if self._model is None:
            self._model = _get_embeddings_model(self.model_name, self.device)
        return self._model

    def embed_texts(self, texts: List[str]) -> List[List[float]]:
        """Embed a batch of strings → list of float vectors."""
        if not texts:
            return []
        return self.model.embed_documents(texts)

    def embed_query(self, query: str) -> List[float]:
        """Embed a single query string with a bounded LRU cache."""
        global _CACHE_HITS, _CACHE_MISSES
        key = (self.model_name, query)
        with _QUERY_CACHE_LOCK:
            cached = _QUERY_CACHE.get(key)
            if cached is not None:
                _QUERY_CACHE.move_to_end(key)
                _CACHE_HITS += 1
                return cached
            _CACHE_MISSES += 1

        vec = self.model.embed_query(query)
        with _QUERY_CACHE_LOCK:
            _QUERY_CACHE[key] = vec
            if len(_QUERY_CACHE) > DEFAULT_QUERY_CACHE_SIZE:
                _QUERY_CACHE.popitem(last=False)
        return vec

    @property
    def dimension(self) -> int:
        """Return the embedding vector dimensionality."""
        sample = self.embed_query("dimension probe")
        return len(sample)

    def get_langchain_embeddings(self) -> HuggingFaceEmbeddings:
        """Return the underlying LangChain-compatible embeddings object.

        Use this when constructing a FAISS vector store directly.
        """
        return self.model
