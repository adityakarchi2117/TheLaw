"""Regression tests for LOW_MEMORY_MODE=1 (<=512 MB Render Free profile)."""

import sys

from src.classification import ClassifierPipeline
from src.rag.law_index import LawIndexBuilder
from src.rag.retriever import LegalRetriever


def test_low_memory_classifier_uses_fallback_without_torch(monkeypatch):
    monkeypatch.setenv("LOW_MEMORY_MODE", "1")
    clf = ClassifierPipeline()
    clf.load_model()
    assert clf.using_fallback is True
    res = clf.classify_clause("The Vendor accepts unlimited liability for all claims.")
    assert res["type"] == "Cap On Liability"
    assert res["risk_level"] == "High"


def test_low_memory_retriever_ingests_and_retrieves(monkeypatch):
    monkeypatch.setenv("LOW_MEMORY_MODE", "1")
    retriever = LegalRetriever(top_k=2)
    text = (
        "This Master Services Agreement establishes payment terms of net 30 days. "
        "The Client may terminate the agreement with 30 days written notice. "
        "Confidential information must be protected for five years after expiry."
    )
    retriever.ingest(text, "text")
    assert retriever.is_ready is True
    hits = retriever.retrieve("confidential information", k=1)
    assert len(hits) == 1
    assert "confidential" in hits[0].page_content.lower()
    scored = retriever.retrieve_with_scores("payment terms", k=1)
    assert len(scored) == 1
    assert 0.0 < scored[0][1] <= 1.0


def test_low_memory_law_index_searches_corpus(monkeypatch):
    monkeypatch.setenv("LOW_MEMORY_MODE", "1")
    builder = LawIndexBuilder()
    builder.build_index()
    assert builder.is_ready is True
    assert builder.stats()["law_count"] > 100
    results = builder.search_laws("punishment for cheating and fraud IPC 420", k=3)
    assert len(results) == 3
    assert any("420" in str(r.get("section", "")) or "cheat" in str(r.get("full_text", "")).lower() for r in results)
    assert "torch" not in sys.modules or builder._low_mem is True
