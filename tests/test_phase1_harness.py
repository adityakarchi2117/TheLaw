"""Phase 1 tests: MOCK_LLM path and statute FAISS retrieval metadata."""

from __future__ import annotations

import numbers
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from eval.mock_llm import MockExtractiveLLM
from src.chains.qa_chain import answer_question
from src.chains.case_chain import analyze_case
from src.rag.law_index import get_law_index
from src.utils.config import get_llm


def test_mock_llm_path_requires_no_api_key(monkeypatch):
    """When MOCK_LLM=1, get_llm() returns MockExtractiveLLM with no API keys set."""
    monkeypatch.setenv("MOCK_LLM", "1")
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    llm = get_llm()
    assert isinstance(llm, MockExtractiveLLM)

    msg = llm.invoke("Say OK")
    assert isinstance(msg, AIMessage)
    assert msg.content == "OK"


def test_mock_llm_is_deterministic_and_extracts_citations(monkeypatch):
    """Mock LLM returns identical extractive output with statute citations."""
    monkeypatch.setenv("MOCK_LLM", "1")

    context = (
        "--- Law 1 ---\n"
        "Act: Indian Penal Code, 1860 (IPC)\n"
        "Section: 302\n"
        "Crime: Murder\n"
        "Punishment: Death or imprisonment for life, and fine.\n"
    )
    out1 = analyze_case("Punishment for murder", context, brief=True)
    out2 = analyze_case("Punishment for murder", context, brief=True)

    assert out1 == out2
    assert "IPC Section 302" in out1
    assert "Murder" in out1


def test_mock_llm_works_in_langchain_pipe_and_qa_chain(monkeypatch):
    """Mock LLM integrates with LCEL pipes and existing qa_chain.answer_question."""
    monkeypatch.setenv("MOCK_LLM", "1")

    prompt = ChatPromptTemplate.from_messages([
        ("system", "Answer concisely."),
        ("human", "DOCUMENT CONTEXT:\n---\nTermination requires 30 days written notice.\n---\nQUESTION: Notice period?"),
    ])
    chain = prompt | get_llm() | StrOutputParser()
    assert "30 days written notice" in chain.invoke({})

    qa_out = answer_question("What is the notice period?", "Termination requires 30 days written notice.")
    assert "30 days written notice" in qa_out


_INDEX_FILE = Path(__file__).resolve().parent.parent / "data" / "law_index" / "index.faiss"


@pytest.mark.skipif(not _INDEX_FILE.exists(), reason="data/law_index/ is gitignored and not present in CI")
def test_statute_retrieval_returns_chunks_with_metadata():
    """Prebuilt FAISS statute index returns top-k chunks with required metadata."""
    index = get_law_index()
    assert index.is_ready

    results = index.search("punishment for murder", k=5)
    assert len(results) == 5

    required_keys = ("act_name", "abbreviation", "section", "title", "source")
    for doc, score in results:
        assert doc.page_content.strip()
        assert isinstance(score, numbers.Real)
        for key in required_keys:
            assert key in doc.metadata, f"Missing metadata key: {key}"
            assert str(doc.metadata[key]).strip(), f"Empty metadata value for: {key}"
