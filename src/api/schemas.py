"""Strict Pydantic v2 request/response schemas (extra='forbid' blocks mass assignment)."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterRequest(StrictModel):
    email: str = Field(..., min_length=5, max_length=254)
    password: str = Field(..., min_length=10, max_length=128)
    role: Literal["admin", "lawyer", "client"] = "client"
    org_name: Optional[str] = Field(default=None, min_length=2, max_length=120)


class LoginRequest(StrictModel):
    email: str = Field(..., min_length=5, max_length=254)
    password: str = Field(..., min_length=1, max_length=128)


class RefreshRequest(StrictModel):
    refresh_token: Optional[str] = Field(default=None, min_length=10, max_length=2048)


class LogoutRequest(StrictModel):
    refresh_token: Optional[str] = Field(default=None, min_length=10, max_length=2048)


class ShareDocumentRequest(StrictModel):
    target_user_id: str = Field(..., min_length=1, max_length=64)
    permission: Literal["read", "write"] = "read"


class DocumentQARequest(StrictModel):
    question: str = Field(..., min_length=2, max_length=1000)


class AnalyzeDocumentRequest(StrictModel):
    mode: Literal["simplify", "risk", "both"] = "both"
    language: str = Field(default="English", min_length=2, max_length=32)


class LawSearchRequest(StrictModel):
    query: str = Field(..., min_length=3, max_length=1000)
    k: int = Field(default=5, ge=1, le=10)


class UserSummary(BaseModel):
    user_id: str
    org_id: str
    email: str
    role: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    csrf_token: str
    user: UserSummary


class DocumentResponse(BaseModel):
    document_id: str
    filename: str
    mime_type: str
    size_bytes: int
    sha256: str
    owner_id: Optional[str] = None
    org_id: Optional[str] = None
    encrypted: bool = True
    retention_until: Optional[str] = None
    provenance: Optional[Dict[str, Any]] = None


class AnalyzeResponse(BaseModel):
    document_id: str
    is_legal: bool
    legal_confidence: float
    simplified_text: Optional[str] = None
    risk_analysis: Optional[str] = None
    security_flags: List[str] = Field(default_factory=list)
    pii_redacted_types: Dict[str, int] = Field(default_factory=dict)
    injection_detected: bool = False
    model_source: str = "primary"


class QAResponse(BaseModel):
    document_id: str
    answer: str
    security_flags: List[str] = Field(default_factory=list)
    injection_detected: bool = False
    valid_citations: List[str] = Field(default_factory=list)
    invalid_citations: List[str] = Field(default_factory=list)


class ErrorResponse(BaseModel):
    error: str
    correlation_id: str
