"""Law Index Builder — creates and manages the FAISS index for Indian laws.

Loads IPC, CrPC, Evidence Act sections from the corpus, embeds them,
and stores in a persistent FAISS index. The index is built once and
loaded from disk on subsequent runs for fast startup.
"""

import logging
import os
from pathlib import Path
from typing import List, Optional, Dict, Any, Tuple

from langchain_core.documents import Document

from src.rag.law_corpus import load_all_documents, load_all_laws, LawSection
from src.rag.lexical import LexicalIndex, is_low_memory_mode

logger = logging.getLogger(__name__)

# Paths

LAW_INDEX_DIR = Path(__file__).resolve().parent.parent.parent / "data" / "law_index"


class LawIndexBuilder:
    """Builds, persists, and searches the FAISS index of Indian law sections."""

    def __init__(
        self,
        embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2",
        index_dir: Optional[str] = None,
    ):
        self._low_mem = is_low_memory_mode()
        self.embedder = None
        if not self._low_mem:
            from src.rag.embedder import EmbeddingPipeline

            self.embedder = EmbeddingPipeline(model_name=embedding_model)
        self.index_dir = Path(index_dir) if index_dir else LAW_INDEX_DIR
        self._store = None
        self._lexical: Optional[LexicalIndex] = None
        self._laws: Optional[List[LawSection]] = None

    @property
    def is_ready(self) -> bool:
        if self._low_mem:
            return self._lexical is not None and self._lexical.is_ready
        return self._store is not None

    def build_index(self, force_rebuild: bool = False) -> "LawIndexBuilder":
        """Build or load the law index (lexical in LOW_MEMORY_MODE, else FAISS)."""
        if self._low_mem:
            logger.info("LOW_MEMORY_MODE enabled; building lexical law index from corpus.")
            documents = load_all_documents()
            if not documents:
                raise RuntimeError("No law documents loaded. Check corpus files in data/legal_corpus/.")
            self._lexical = LexicalIndex(documents)
            self._laws = None
            logger.info("Lexical law index ready with %d sections", self._lexical.count)
            return self

        index_file = self.index_dir / "index.faiss"

        if index_file.exists() and not force_rebuild:
            try:
                return self.load_index()
            except Exception as e:
                logger.warning(f"Failed to load saved index, rebuilding: {e}")

        logger.info("Building law FAISS index from corpus...")
        documents = load_all_documents()
        self._laws = load_all_laws()

        if not documents:
            raise RuntimeError("No law documents loaded. Check corpus files in data/legal_corpus/.")

        from langchain_community.vectorstores import FAISS

        embeddings = self.embedder.get_langchain_embeddings()
        self._store = FAISS.from_documents(documents, embeddings)

        # Persist to disk
        self.save_index()
        logger.info(f"Law index built with {len(documents)} sections")
        return self

    def save_index(self) -> None:
        """Persist index to disk."""
        if self._store is None:
            raise RuntimeError("No index to save. Build first.")
        self.index_dir.mkdir(parents=True, exist_ok=True)
        self._store.save_local(str(self.index_dir))
        logger.info(f"Law index saved to {self.index_dir}")

    def load_index(self) -> "LawIndexBuilder":
        """Load index from disk."""
        load_path = self.index_dir
        if not (load_path / "index.faiss").exists():
            raise FileNotFoundError(f"No law index at {load_path}. Run build_index() first.")

        from langchain_community.vectorstores import FAISS

        embeddings = self.embedder.get_langchain_embeddings()
        self._store = FAISS.load_local(
            str(load_path), embeddings, allow_dangerous_deserialization=True
        )
        # Lazy: avoid re-parsing all 12 JSON/TXT statute files when loading prebuilt index
        self._laws = None
        logger.info(f"Law index loaded from {load_path}")
        return self

    def search(
        self,
        query: str,
        k: int = 5,
    ) -> List[Tuple[Document, float]]:
        """Search the law index for relevant sections.

        Returns list of (Document, score) tuples sorted by relevance.
        Lower score = more relevant for FAISS L2 distance.
        """
        if not self.is_ready:
            self.build_index()

        if self._low_mem:
            return self._lexical.similarity_search_with_score(query, k=k)

        # Route through EmbeddingPipeline's bounded LRU query cache instead of re-embedding
        vec = self.embedder.embed_query(query)
        results = self._store.similarity_search_with_score_by_vector(vec, k=k)
        return results

    def search_laws_from_results(self, results: List[Tuple[Document, float]]) -> List[Dict[str, Any]]:
        """Convert (Document, score) search tuples into structured law result dicts."""
        if not results:
            return []

        max_score = max(score for _, score in results)
        structured = []
        for doc, score in results:
            confidence = max(0.0, 1.0 - (score / (max_score + 0.1)))
            confidence = round(float(confidence), 3)

            meta = doc.metadata
            structured.append({
                "act_name": meta.get("act_name", ""),
                "abbreviation": meta.get("abbreviation", ""),
                "section": meta.get("section", ""),
                "title": meta.get("title", ""),
                "crime": meta.get("crime", ""),
                "punishment": meta.get("punishment", ""),
                "jail_term": meta.get("jail_term", ""),
                "fine": meta.get("fine", ""),
                "bailable": meta.get("bailable", False),
                "cognizable": meta.get("cognizable", True),
                "category": meta.get("category", ""),
                "confidence": confidence,
                "relevance_score": round(float(score), 4),
                "full_text": doc.page_content,
            })

        return structured

    def search_laws(
        self,
        query: str,
        k: int = 5,
    ) -> List[Dict[str, Any]]:
        """Search and return structured law results with confidence scores."""
        return self.search_laws_from_results(self.search(query, k=k))

    def format_results_for_llm(self, results: List[Tuple[Document, float]]) -> str:
        """Format already-retrieved (Document, score) tuples into LLM context string."""
        if not results:
            return "No relevant law sections found."

        parts = []
        for i, (doc, _score) in enumerate(results, 1):
            meta = doc.metadata
            parts.append(
                f"--- Law {i} ---\n"
                f"Act: {meta.get('act_name', '')} ({meta.get('abbreviation', '')})\n"
                f"Section: {meta.get('section', '')}\n"
                f"Crime: {meta.get('crime', '')}\n"
                f"Punishment: {meta.get('punishment', '')}\n"
                f"Jail Term: {meta.get('jail_term', '')}\n"
                f"Fine: {meta.get('fine', '')}\n"
                f"Bailable: {'Yes' if meta.get('bailable') else 'No'}\n"
                f"Cognizable: {'Yes' if meta.get('cognizable') else 'No'}\n"
                f"Description: {doc.page_content[:500]}\n"
            )
        return "\n".join(parts)

    def get_context_for_llm(self, query: str, k: int = 5) -> str:
        """Get a formatted context string for the LLM explanation chain."""
        return self.format_results_for_llm(self.search(query, k=k))

    def stats(self) -> Dict[str, Any]:
        """Return index statistics without forcing a full corpus re-parse."""
        if self._laws is not None:
            count = len(self._laws)
        elif self._lexical is not None:
            count = self._lexical.count
        elif self._store is not None and hasattr(self._store, "index"):
            count = int(self._store.index.ntotal)
        else:
            count = 0
        return {
            "index_ready": self.is_ready,
            "index_path": str(self.index_dir),
            "law_count": count,
            "index_exists_on_disk": (self.index_dir / "index.faiss").exists(),
        }


# Singleton

_law_index: Optional[LawIndexBuilder] = None


def get_law_index() -> LawIndexBuilder:
    """Get or create the singleton law index."""
    global _law_index
    if _law_index is None:
        _law_index = LawIndexBuilder()
        _law_index.build_index()
    return _law_index


def reset_law_index() -> None:
    """Reset the singleton (forces rebuild on next access)."""
    global _law_index
    _law_index = None
