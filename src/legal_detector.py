"""Legal detection using weighted keyword matching."""

import re
import logging
from typing import Dict, List, Tuple, NamedTuple
from dataclasses import dataclass

logger = logging.getLogger(__name__)


# Legal terms database - organized by category with weights

LEGAL_TERMS_WEIGHTED: Dict[str, Dict[str, float]] = {
    # Core contract language (highest weight)
    "contract_core": {
        "agreement": 1.5,
        "contract": 1.5,
        "hereby": 1.5,
        "whereas": 1.5,
        "witnesseth": 2.0,
        "hereinafter": 1.5,
        "hereunder": 1.5,
        "hereto": 1.5,
        "thereof": 1.2,
        "therein": 1.2,
    },
    
    # Parties and obligations
    "parties_obligations": {
        "party": 1.0,
        "parties": 1.0,
        "shall": 1.3,
        "must": 0.8,
        "obligated": 1.2,
        "covenant": 1.5,
        "undertakes": 1.2,
        "agrees to": 1.0,
    },
    
    # Legal concepts
    "legal_concepts": {
        "liability": 1.3,
        "indemnify": 1.5,
        "indemnification": 1.5,
        "warranty": 1.3,
        "warranties": 1.3,
        "breach": 1.3,
        "termination": 1.2,
        "governing law": 1.5,
        "jurisdiction": 1.3,
        "arbitration": 1.4,
        "confidential": 1.1,
        "confidentiality": 1.2,
        "non-disclosure": 1.4,
        "intellectual property": 1.3,
        "force majeure": 1.8,
        "severability": 1.6,
        "assignment": 1.0,
        "waiver": 1.2,
        "amendment": 1.1,
        "entire agreement": 1.4,
    },
    
    # Remedies and enforcement
    "remedies": {
        "damages": 1.2,
        "remedy": 1.1,
        "remedies": 1.1,
        "injunctive": 1.5,
        "specific performance": 1.6,
        "penalty": 1.2,
        "liquidated damages": 1.6,
    },
    
    # Document structure
    "structure": {
        "section": 0.6,
        "article": 0.7,
        "clause": 0.8,
        "exhibit": 0.9,
        "schedule": 0.7,
        "appendix": 0.6,
        "recitals": 1.3,
        "definitions": 0.8,
    },
    
    # Time and notice
    "time_notice": {
        "effective date": 1.2,
        "term": 0.5,
        "notice": 0.8,
        "written notice": 1.1,
        "days": 0.3,
        "business days": 0.9,
    },
}

# Flatten for quick lookup
ALL_LEGAL_TERMS: Dict[str, float] = {}
for category_terms in LEGAL_TERMS_WEIGHTED.values():
    ALL_LEGAL_TERMS.update(category_terms)


# Detection thresholds

CONFIDENCE_THRESHOLDS = {
    "definitely_legal": 0.75,
    "likely_legal": 0.50,
    "possibly_legal": 0.30,
    "not_legal": 0.0,
}

# Minimum weighted score to classify as legal
MIN_LEGAL_SCORE = 5.0


@dataclass
class LegalDetectionResult:
    """Structured result from legal document detection."""
    is_legal: bool
    confidence: float
    detected_terms: List[str]
    category_scores: Dict[str, float]
    classification: str  # "definitely_legal", "likely_legal", etc.
    
    def to_dict(self) -> dict:
        return {
            "is_legal": self.is_legal,
            "confidence": self.confidence,
            "detected_terms": self.detected_terms,
            "category_scores": self.category_scores,
            "classification": self.classification,
        }


# Pre-compile all legal term regexes once at import time (avoids recompiling ~60 patterns per call)
_COMPILED_TERMS: List[Tuple[str, str, float, re.Pattern[str]]] = [
    (cat, term, weight, re.compile(r"\b" + re.escape(term) + r"\b"))
    for cat, terms in LEGAL_TERMS_WEIGHTED.items()
    for term, weight in terms.items()
]


def _normalize_text(text: str) -> str:
    """Normalize text for term matching."""
    text = text.lower()
    text = re.sub(r'\s+', ' ', text)
    return text


def _find_terms(text: str) -> Tuple[List[str], Dict[str, float]]:
    """Find legal terms and calculate category scores."""
    normalized = _normalize_text(text)
    detected = []
    category_scores = {cat: 0.0 for cat in LEGAL_TERMS_WEIGHTED}

    for category, term, weight, pattern in _COMPILED_TERMS:
        matches = pattern.findall(normalized)
        if matches:
            detected.append(term)
            # Diminishing returns for repeated terms
            effective_matches = min(len(matches), 3)
            category_scores[category] += weight * effective_matches

    return detected, category_scores


def _calculate_confidence(
    total_score: float,
    text_length: int,
    num_terms: int
) -> float:
    """Calculate confidence: score + length + diversity."""
    if text_length == 0:
        return 0.0
    
    # Normalize by text length (per 1000 chars)
    length_factor = min(text_length / 1000, 10)  # Cap at 10k chars
    normalized_score = total_score / max(length_factor, 1)
    
    # Term diversity bonus (more unique terms = higher confidence)
    diversity_bonus = min(num_terms / 10, 0.2)
    
    # Map score to 0-1 range with sigmoid-like curve
    base_confidence = min(normalized_score / 8.0, 0.8)
    final_confidence = min(base_confidence + diversity_bonus, 1.0)
    
    return round(final_confidence, 3)


def detect_legal_document(text: str) -> LegalDetectionResult:
    """Main detection: weighted keyword matching with confidence scoring."""
    if not text or len(text.strip()) < 20:
        return LegalDetectionResult(
            is_legal=False,
            confidence=0.0,
            detected_terms=[],
            category_scores={},
            classification="not_legal"
        )
    
    detected_terms, category_scores = _find_terms(text)
    total_score = sum(category_scores.values())
    
    confidence = _calculate_confidence(
        total_score,
        len(text),
        len(detected_terms)
    )
    
    # Determine classification
    if confidence >= CONFIDENCE_THRESHOLDS["definitely_legal"]:
        classification = "definitely_legal"
    elif confidence >= CONFIDENCE_THRESHOLDS["likely_legal"]:
        classification = "likely_legal"
    elif confidence >= CONFIDENCE_THRESHOLDS["possibly_legal"]:
        classification = "possibly_legal"
    else:
        classification = "not_legal"
    
    # Final determination uses both score and confidence
    is_legal = (
        total_score >= MIN_LEGAL_SCORE or 
        confidence >= CONFIDENCE_THRESHOLDS["likely_legal"]
    )
    
    return LegalDetectionResult(
        is_legal=is_legal,
        confidence=confidence,
        detected_terms=sorted(set(detected_terms)),
        category_scores={k: round(v, 2) for k, v in category_scores.items()},
        classification=classification
    )


# Legacy API (backward compatibility)

def is_legal_document(text: str) -> bool:
    """Legacy: returns True if legal."""
    result = detect_legal_document(text)
    return result.is_legal


def legal_confidence(text: str) -> float:
    """Legacy: returns confidence score 0-1."""
    result = detect_legal_document(text)
    return result.confidence


def legal_reasons(text: str) -> List[str]:
    """Legacy: returns detected legal terms."""
    result = detect_legal_document(text)
    return result.detected_terms
