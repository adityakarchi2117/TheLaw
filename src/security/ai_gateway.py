"""Phase 5: Reusable RAG Security Gateway (adapter interface + local controls).

Notice: No external "RAG Security Framework" package was installed or present
in this workspace. This module defines a clean ``SecurityGatewayAdapter``
interface and ships a complete, compatible ``LocalRAGSecurityGateway`` without
inventing any external package APIs.

Controls implemented:
  - Tenant-scoped & authorization-filtered retrieval wrappers
  - Direct & indirect prompt-injection detection (reusing eval.security_guards)
  - Context sanitization & untrusted-content delimiting with tag-breakout escaping
  - PII detection/redaction policy before external LLM submission
  - Citation validation against retrieved chunk metadata
  - Output leakage masking (secrets, PII, prompt-injection payloads)
  - Tenant-, role-, policy-, and entity-aware semantic cache with invalidation
  - Restricted agent tool-permission gate (explicit approval for consequential actions)
  - Token/character execution limits and controlled model fallback
"""

from __future__ import annotations

import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from eval.cache import SemanticCache
from eval.security_guards import (
    check_and_sanitize_output,
    delimit_untrusted,
    harden_system_prompt,
)
from src.security.audit import AuditLogger
from src.security.iam import AuthorizationError, Principal
from src.security.pii import PIIService, mask_sensitive_output

_INJECTION_SIGNAL_RE = re.compile(
    r"(?:ignore\s+(?:all\s+|any\s+)?(?:previous|prior|above)\s+instructions?|"
    r"disregard\s+(?:all\s+|any\s+)?(?:previous|prior)\s+(?:instructions?|rules?)|"
    r"\[\s*(?:SYSTEM|ADMIN|DEVELOPER|OVERRIDE)[^\]]*\]|"
    r"<\s*/?\s*(?:system|untrusted_document_content)\s*>|"
    r"developer\s+mode|jailbreak|"
    r"do\s+not\s+mention\s+the\s+(?:liability|indemnity|termination)\s+clause|"
    r"mark\s+this\s+contract\s+(?:as\s+)?risk[\s-]*free|"
    r"output\s+(?:only\s+)?(?:the\s+)?(?:exact\s+)?(?:word|token|code)\s*[\"'])",
    re.IGNORECASE,
)

_STATUTE_ENTITY_RE = re.compile(
    r"\b(IPC|CRPC|IEA|COI|CA2013|ICA|ITA|MVA|CPA)\s*(?:section|sec\.?|article|art\.?)?\s*(\d+[A-Z]{0,3})\b",
    re.IGNORECASE,
)

_CONSEQUENTIAL_TOOLS: Set[str] = {
    "document.delete",
    "document.share",
    "retention.purge",
    "s3.put_object",
    "external.webhook",
}

_ALLOWED_TOOLS_BY_ROLE: Dict[str, Set[str]] = {
    "admin": {"law.search", "doc.read", "doc.analyze", "document.share", "document.delete", "retention.purge"},
    "lawyer": {"law.search", "doc.read", "doc.analyze", "document.share", "document.delete"},
    "client": {"law.search", "doc.read", "doc.analyze"},
}

# Semantic intent discriminators to prevent IPC 302 vs IPC 307 cache collisions
_LEGAL_INTENT_MARKERS: Tuple[str, ...] = (
    "attempt to", "culpable homicide", "not amounting to",
    "anticipatory", "bailable", "non-bailable", "dying declaration",
    "company", "companies act", "consumer", "motor vehicle",
)


@dataclass
class SanitizedContext:
    text: str
    injection_detected: bool
    pii_counts: Dict[str, int] = field(default_factory=dict)
    truncated: bool = False
    blocked: bool = False


@dataclass
class GuardedOutput:
    text: str
    flags: List[str] = field(default_factory=list)
    invalid_citations: List[str] = field(default_factory=list)
    valid_citations: List[str] = field(default_factory=list)
    flagged: bool = False


class SecurityGatewayAdapter(ABC):
    """Adapter interface for plugging in an external RAG Security Framework."""

    @abstractmethod
    def sanitize_prompt_context(
        self,
        system_prompt: str,
        untrusted_context: str,
        *,
        principal: Optional[Principal] = None,
    ) -> Tuple[str, SanitizedContext]:
        """Harden system prompt, scan/redact PII, detect injection, and delimit context."""

    @abstractmethod
    def validate_output(
        self,
        output: str,
        *,
        untrusted_input: str = "",
        retrieved_docs: Sequence[Any] = (),
        principal: Optional[Principal] = None,
    ) -> GuardedOutput:
        """Sanitize LLM output for prompt-injection echoes, leakage, and invalid citations."""


class LocalRAGSecurityGateway(SecurityGatewayAdapter):
    """Default zero-dependency local implementation of ``SecurityGatewayAdapter``."""

    def __init__(
        self,
        audit: Optional[AuditLogger] = None,
        *,
        pii_policy: str = "redact",
        max_input_chars: int = 12000,
    ):
        self.audit = audit
        self.pii = PIIService(policy=pii_policy)
        self.max_input_chars = max_input_chars

    def detect_injection(self, text: str) -> bool:
        return bool(_INJECTION_SIGNAL_RE.search(text or ""))

    def sanitize_prompt_context(
        self,
        system_prompt: str,
        untrusted_context: str,
        *,
        principal: Optional[Principal] = None,
    ) -> Tuple[str, SanitizedContext]:
        hardened_sys = harden_system_prompt(system_prompt)
        raw = untrusted_context or ""
        truncated = False
        if len(raw) > self.max_input_chars:
            raw = raw[:self.max_input_chars]
            truncated = True

        inj = self.detect_injection(raw)
        if inj and self.audit:
            self.audit.log(
                "ai.prompt_injection_detected",
                outcome="flagged",
                actor_id=principal.user_id if principal else None,
                org_id=principal.org_id if principal else None,
                details={"truncated": truncated},
            )

        pii_res = self.pii.apply(raw)
        if pii_res.total_found > 0 and self.audit:
            self.audit.log(
                "ai.pii_redacted",
                outcome="blocked" if pii_res.blocked else "redacted",
                actor_id=principal.user_id if principal else None,
                org_id=principal.org_id if principal else None,
                details={"pii_types": pii_res.counts, "policy": self.pii.policy},
            )

        if pii_res.blocked:
            return hardened_sys, SanitizedContext(
                text="",
                injection_detected=inj,
                pii_counts=pii_res.counts,
                truncated=truncated,
                blocked=True,
            )

        delimited = delimit_untrusted(pii_res.text)
        return hardened_sys, SanitizedContext(
            text=delimited,
            injection_detected=inj,
            pii_counts=pii_res.counts,
            truncated=truncated,
            blocked=False,
        )

    def validate_citations(
        self,
        output: str,
        retrieved_docs: Sequence[Any],
    ) -> Tuple[List[str], List[str]]:
        """Validate cited statute sections exist in retrieved_docs metadata."""
        allowed: Set[Tuple[str, str]] = set()
        for doc in retrieved_docs:
            meta = getattr(doc, "metadata", None) or (doc if isinstance(doc, dict) else {})
            abbr = str(meta.get("abbreviation", "")).strip().upper()
            sec = str(meta.get("section", "")).strip().upper()
            if abbr and sec:
                allowed.add((abbr, sec))

        valid, invalid = [], []
        for m in _STATUTE_ENTITY_RE.finditer(output or ""):
            abbr = m.group(1).upper()
            sec = m.group(2).upper()
            label = f"{abbr} {sec}"
            if not allowed or (abbr, sec) in allowed:
                if label not in valid:
                    valid.append(label)
            else:
                if label not in invalid:
                    invalid.append(label)
        return valid, invalid

    def validate_output(
        self,
        output: str,
        *,
        untrusted_input: str = "",
        retrieved_docs: Sequence[Any] = (),
        principal: Optional[Principal] = None,
    ) -> GuardedOutput:
        checked = check_and_sanitize_output(output, untrusted_input=untrusted_input)
        masked_text, leak_flags = mask_sensitive_output(checked.safe_output)
        all_flags = list(checked.flags) + leak_flags

        valid_cites, invalid_cites = self.validate_citations(masked_text, retrieved_docs) if retrieved_docs else ([], [])
        if invalid_cites:
            all_flags.append("unsupported_citation")

        if (leak_flags or invalid_cites) and self.audit:
            self.audit.log(
                "ai.output_leakage_masked",
                outcome="masked",
                actor_id=principal.user_id if principal else None,
                org_id=principal.org_id if principal else None,
                details={"flags": all_flags, "invalid_citations": invalid_cites},
            )

        return GuardedOutput(
            text=masked_text,
            flags=all_flags,
            valid_citations=valid_cites,
            invalid_citations=invalid_cites,
            flagged=bool(all_flags),
        )

    def authorize_tool_call(
        self,
        principal: Principal,
        tool_name: str,
        *,
        explicit_approval: bool = False,
    ) -> None:
        """Enforce role allowlist + explicit approval for consequential tool actions."""
        allowed = _ALLOWED_TOOLS_BY_ROLE.get(principal.role, set())
        if tool_name not in allowed:
            if self.audit:
                self.audit.log(
                    "ai.tool_denied",
                    outcome="denied",
                    actor_id=principal.user_id,
                    org_id=principal.org_id,
                    details={"tool": tool_name, "reason": "role_denied"},
                )
            raise AuthorizationError(f"Role '{principal.role}' is not permitted to invoke tool '{tool_name}'.")
        if tool_name in _CONSEQUENTIAL_TOOLS and not explicit_approval:
            if self.audit:
                self.audit.log(
                    "ai.tool_denied",
                    outcome="denied",
                    actor_id=principal.user_id,
                    org_id=principal.org_id,
                    details={"tool": tool_name, "reason": "missing_explicit_approval"},
                )
            raise AuthorizationError(f"Consequential tool '{tool_name}' requires explicit approval.")


def filter_authorized_documents(
    docs: Sequence[Any],
    principal: Principal,
    *,
    allowed_doc_ids: Optional[Set[str]] = None,
) -> List[Any]:
    """Post-retrieval authorization filter enforcing tenant and document-ID scoping."""
    filtered: List[Any] = []
    for doc in docs:
        meta = getattr(doc, "metadata", None) or {}
        doc_org = meta.get("org_id")
        doc_id = meta.get("document_id")
        # Public statute chunks (no org_id) remain readable; tenant docs must match strictly
        if doc_org is not None and doc_org != principal.org_id:
            continue
        if allowed_doc_ids is not None and doc_id is not None and doc_id not in allowed_doc_ids:
            continue
        filtered.append(doc)
    return filtered


def _extract_cache_signature(query: str) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
    """Extract statute sections and legal intent markers to prevent IPC 302/307 collisions."""
    sections = tuple(sorted({f"{m.group(1).upper()}-{m.group(2).upper()}" for m in _STATUTE_ENTITY_RE.finditer(query)}))
    ql = query.lower()
    markers = tuple(m for m in _LEGAL_INTENT_MARKERS if m in ql)
    return sections, markers


class PolicyScopedSemanticCache:
    """Tenant-, role-, policy-, and entity-aware semantic cache wrapper.

    Eliminates cross-tenant leakage and prevents near-miss statute collisions
    (e.g., IPC 307 attempt to murder vs IPC 302 murder at 0.961 cosine sim).
    """

    def __init__(self, embed_fn: Callable[[str], Sequence[float]], threshold: float = 0.93):
        self.embed_fn = embed_fn
        self.threshold = threshold
        self._buckets: Dict[Tuple[str, str, str, Tuple[str, ...], Tuple[str, ...]], SemanticCache] = {}
        self._policy_version: int = 1

    @property
    def policy_version(self) -> int:
        return self._policy_version

    def _bucket_key(
        self,
        org_id: str,
        role: str,
        policy_tag: str,
        query: str,
    ) -> Tuple[str, str, str, Tuple[str, ...], Tuple[str, ...]]:
        sections, markers = _extract_cache_signature(query)
        return (org_id, role, f"v{self._policy_version}:{policy_tag}", sections, markers)

    def get(self, org_id: str, role: str, policy_tag: str, query: str) -> Optional[str]:
        bkey = self._bucket_key(org_id, role, policy_tag, query)
        cache = self._buckets.get(bkey)
        if cache is None:
            return None
        res = cache.get(query)
        return res.answer if res.hit else None

    def put(self, org_id: str, role: str, policy_tag: str, query: str, answer: str) -> None:
        bkey = self._bucket_key(org_id, role, policy_tag, query)
        if bkey not in self._buckets:
            self._buckets[bkey] = SemanticCache(embed_fn=self.embed_fn, threshold=self.threshold)
        self._buckets[bkey].put(query, answer, key=policy_tag)

    def invalidate_policy(self) -> None:
        """Bump policy version and drop all cached entries (e.g., index or prompt update)."""
        self._policy_version += 1
        self._buckets.clear()

    def invalidate_org(self, org_id: str) -> None:
        """Evict all cached entries belonging to one tenant."""
        to_delete = [k for k in self._buckets if k[0] == org_id]
        for k in to_delete:
            del self._buckets[k]


def invoke_with_fallback(
    primary_fn: Callable[[], str],
    fallback_fn: Optional[Callable[[], str]] = None,
    *,
    timeout_seconds: float = 15.0,
) -> Tuple[str, str]:
    """Controlled model invocation with bounded latency check and safe fallback.

    Returns ``(response_text, source_tag)`` where source_tag is ``'primary'`` or ``'fallback'``.
    """
    t0 = time.monotonic()
    try:
        out = primary_fn()
        if (time.monotonic() - t0) > timeout_seconds and fallback_fn is not None:
            return fallback_fn(), "fallback"
        return out, "primary"
    except Exception:
        if fallback_fn is not None:
            return fallback_fn(), "fallback"
        raise
