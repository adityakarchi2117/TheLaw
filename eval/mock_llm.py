"""Deterministic mock LLM for offline, zero-cost evaluation and tests.

Activated automatically by ``src.utils.config.get_llm()`` when ``MOCK_LLM=1``.
Returns deterministic extractive answers grounded in the prompt's context.
"""

from __future__ import annotations

import re
from typing import Any, List, Optional

from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult


_SECTION_BLOCK_RE = re.compile(
    r"Act:[ \t]*(?P<act>[^\n]+?)(?:[ \t]*\((?P<abbr>[^)]+)\))?[ \t]*\n"
    r"Section:[ \t]*(?P<section>[^\n]+)"
    r"(?:\n(?:Title|Crime):[ \t]*(?P<title>[^\n]*))?"
    r"(?:\nPunishment:[ \t]*(?P<punishment>[^\n]*))?",
    re.MULTILINE,
)

_QUOTED_BLOCK_RE = re.compile(
    r"(?:RETRIEVED LAW SECTIONS|DOCUMENT CONTEXT|RELEVANT CONTEXT[^\n]*|LEGAL TEXT TO (?:ANALYZE|SIMPLIFY)|CLAUSE TEXT):\s*\n"
    r"(?:---|\"\"\")\s*\n(.*?)\n(?:---|\"\"\")",
    re.DOTALL,
)


def _extract_summary(prompt_text: str) -> str:
    """Build a deterministic extractive response from prompt text."""
    # Health-check prompt shortcut
    if prompt_text.strip().lower() == "say ok":
        return "OK"

    # Extract structured statute citations when present (deduplicated by label)
    matches = list(_SECTION_BLOCK_RE.finditer(prompt_text))
    if matches:
        lines = ["Extractive summary from retrieved statutory sections:"]
        seen: set[str] = set()
        for m in matches:
            act = m.group("act").strip()
            abbr = (m.group("abbr") or "").strip()
            section = m.group("section").strip()
            title = (m.group("title") or "").strip()
            punishment = (m.group("punishment") or "").strip()

            label = f"{abbr} Section {section}" if abbr and not section.startswith(abbr) else section
            if label in seen:
                continue
            seen.add(label)
            if len(seen) > 5:
                break

            header = f"{label} ({act})" if act else label

            detail_parts = []
            if title:
                detail_parts.append(title)
            if punishment:
                detail_parts.append(f"Punishment: {punishment}")

            detail = " — ".join(detail_parts) if detail_parts else "See retrieved section text."
            lines.append(f"- {header}: {detail}")

        lines.append("Disclaimer: Mock extractive output (MOCK_LLM=1); consult a qualified lawyer.")
        return "\n".join(lines)

    # Otherwise extract grounded sentences from delimited context/document blocks
    blocks = _QUOTED_BLOCK_RE.findall(prompt_text)
    source_text = "\n".join(blocks).strip() if blocks else prompt_text.strip()
    snippet_lines = [ln.strip() for ln in source_text.splitlines() if ln.strip()][:5]
    if not snippet_lines:
        return "I cannot find this information in the document."

    excerpt = " ".join(snippet_lines)
    if len(excerpt) > 500:
        excerpt = excerpt[:500].rstrip() + "..."
    return f"Based on the provided text: {excerpt}"


class MockExtractiveLLM(BaseChatModel):
    """LangChain-compatible mock chat model returning deterministic extractive text."""

    model_name: str = "mock-extractive-llm"

    @property
    def _llm_type(self) -> str:
        return "mock-extractive"

    def _generate(
        self,
        messages: List[BaseMessage],
        stop: Optional[List[str]] = None,
        run_manager: Optional[CallbackManagerForLLMRun] = None,
        **kwargs: Any,
    ) -> ChatResult:
        # Prefer the last human message content; fall back to joining all messages
        content = ""
        for msg in reversed(messages):
            if getattr(msg, "type", "") == "human":
                content = str(msg.content)
                break
        if not content:
            content = "\n".join(str(m.content) for m in messages)

        text = _extract_summary(content)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])


_MOCK_LLM_INSTANCE: Optional[MockExtractiveLLM] = None


def get_mock_llm() -> MockExtractiveLLM:
    """Return a singleton MockExtractiveLLM instance."""
    global _MOCK_LLM_INSTANCE
    if _MOCK_LLM_INSTANCE is None:
        _MOCK_LLM_INSTANCE = MockExtractiveLLM()
    return _MOCK_LLM_INSTANCE
