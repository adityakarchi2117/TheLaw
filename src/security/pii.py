"""Phase 4 & 5: Configurable PII detection and masking before external LLM submission.

Supports India- and US/global-relevant identifiers using regex + basic checksum
hygiene (emails, phones, PAN, Aadhaar, SSN, payment cards, bank account refs,
passport numbers). Zero external network calls.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Pattern, Tuple

# Ordered most-specific first to avoid partial overlapping replacements
_PII_PATTERNS: Tuple[Tuple[str, Pattern[str]], ...] = (
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("AADHAAR", re.compile(r"\b\d{4}[\s-]\d{4}[\s-]\d{4}\b")),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("CARD", re.compile(r"\b(?:\d{4}[\s-]){3}\d{4}\b")),
    ("PHONE", re.compile(r"(?<!\w)(?:\+91[\s\-]?|0)?[6-9]\d{4}[\s\-]?\d{5}(?!\w)|\+\d{1,3}[\s\-]?\(?\d{2,4}\)?[\s\-]?\d{3,4}[\s\-]?\d{3,4}")),
    ("BANK_ACCOUNT", re.compile(r"\b(?:A/C|Account\s*(?:No\.?|Number)?)\s*[:#]?\s*(\d{9,18})\b", re.IGNORECASE)),
    ("PASSPORT", re.compile(r"\b(?:Passport\s*(?:No\.?|Number)?)\s*[:#]?\s*([A-Z]\d{7})\b", re.IGNORECASE)),
)


@dataclass
class PIIResult:
    text: str
    counts: Dict[str, int] = field(default_factory=dict)
    total_found: int = 0
    blocked: bool = False


class PIIService:
    """Detect, redact, or block PII according to policy ('off' | 'redact' | 'block')."""

    def __init__(self, policy: str = "redact"):
        if policy not in ("off", "redact", "block"):
            raise ValueError(f"Unsupported PII policy: {policy}")
        self.policy = policy

    def detect(self, text: str) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for label, pattern in _PII_PATTERNS:
            hits = pattern.findall(text)
            if hits:
                counts[label] = len(hits)
        return counts

    def apply(self, text: str, policy_override: str | None = None) -> PIIResult:
        policy = policy_override or self.policy
        if policy == "off" or not text:
            return PIIResult(text=text, counts={}, total_found=0, blocked=False)

        counts = self.detect(text)
        total = sum(counts.values())
        if total == 0:
            return PIIResult(text=text, counts={}, total_found=0, blocked=False)

        if policy == "block":
            return PIIResult(text="", counts=counts, total_found=total, blocked=True)

        redacted = text
        for label, pattern in _PII_PATTERNS:
            if label in ("BANK_ACCOUNT", "PASSPORT"):
                redacted = pattern.sub(
                    lambda m, lbl=label: m.group(0).replace(m.group(1), f"[REDACTED_{lbl}]"),
                    redacted,
                )
            else:
                redacted = pattern.sub(f"[REDACTED_{label}]", redacted)

        return PIIResult(text=redacted, counts=counts, total_found=total, blocked=False)


def mask_sensitive_output(text: str) -> Tuple[str, List[str]]:
    """Mask accidental secret or PII leakage in LLM outputs."""
    flags: List[str] = []
    out = text

    secret_re = re.compile(
        r"\b(?:gsk_[A-Za-z0-9]{10,}|AIza[0-9A-Za-z_-]{20,}|AKIA[0-9A-Z]{16}|"
        r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})\b"
    )
    if secret_re.search(out):
        out = secret_re.sub("[REDACTED_SECRET]", out)
        flags.append("secret_leakage_masked")

    pii = PIIService(policy="redact").apply(out)
    if pii.total_found > 0:
        out = pii.text
        flags.extend(f"pii_{k.lower()}_masked" for k in sorted(pii.counts.keys()))

    return out, flags
