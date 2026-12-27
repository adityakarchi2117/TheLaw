"""Phase 3: Hardened FastAPI v1 application for TheLaw.

Exposes enterprise REST endpoints behind IAM, RBAC, tenant isolation, PII
redaction, prompt-injection gateway, encrypted document storage, PDF export
authorization, and tamper-evident audit logging.

Run locally (zero AWS required):
    MOCK_LLM=1 uvicorn src.api.app:create_app --factory --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import secrets
from typing import Optional

from fastapi import Depends, FastAPI, File, Header, Query, Request, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from langchain_core.output_parsers import StrOutputParser
from langchain_core.prompts import ChatPromptTemplate

from src.api.deps import ServiceContainer, build_container, get_container, get_current_principal, require_perm
from src.api.middleware import SecurityMiddleware, register_exception_handlers
from src.api.schemas import (
    AnalyzeDocumentRequest,
    AnalyzeResponse,
    DocumentQARequest,
    DocumentResponse,
    LawSearchRequest,
    LoginRequest,
    LogoutRequest,
    QAResponse,
    RefreshRequest,
    RegisterRequest,
    ShareDocumentRequest,
    TokenResponse,
)
from src.chains.qa_chain import QA_SYSTEM_PROMPT
from src.chains.risk_chain import RISK_SYSTEM_PROMPT
from src.chains.simplify_chain import SYSTEM_PROMPT as SIMPLIFY_SYSTEM_PROMPT
from src.legal_detector import detect_legal_document
from src.security.ai_gateway import filter_authorized_documents, invoke_with_fallback
from src.security.config import SecuritySettings, get_security_settings
from src.security.documents import MalwareScanner
from src.security.iam import Principal, SecurityError
from src.security.storage import StorageBackend
from src.utils.config import get_llm
from src.utils.pdf_export import generate_analysis_report


def create_app(
    settings: Optional[SecuritySettings] = None,
    *,
    storage: Optional[StorageBackend] = None,
    scanner: Optional[MalwareScanner] = None,
) -> FastAPI:
    cfg = settings or get_security_settings()
    container = build_container(cfg, storage=storage, scanner=scanner)

    app = FastAPI(
        title="TheLaw Security-Hardened Legal AI API",
        version="1.0.0",
        docs_url="/api/v1/docs" if cfg.app_env != "production" else None,
        redoc_url=None,
    )
    app.state.container = container

    app.add_middleware(GZipMiddleware, minimum_size=1000)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Correlation-ID"],
    )
    app.add_middleware(
        SecurityMiddleware,
        max_request_bytes=cfg.max_request_bytes,
        api_rate_limit_per_min=cfg.api_rate_limit_per_min,
    )
    register_exception_handlers(app)

    # -----------------------------------------------------------------
    # Health & readiness
    # -----------------------------------------------------------------

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready(c: ServiceContainer = Depends(get_container)):
        valid, _, count = c.audit.verify_chain()
        return {"status": "ready" if valid else "degraded", "audit_records": count, "audit_chain_valid": valid}

    # -----------------------------------------------------------------
    # Auth / IAM (v1)
    # -----------------------------------------------------------------

    @app.post("/api/v1/auth/register", status_code=201)
    def register(body: RegisterRequest, c: ServiceContainer = Depends(get_container)):
        return c.auth.register_user(body.email, body.password, role=body.role, org_name=body.org_name)

    @app.post("/api/v1/auth/login", response_model=TokenResponse)
    def login(body: LoginRequest, request: Request, response: Response, c: ServiceContainer = Depends(get_container)):
        client_ip = request.client.host if request.client else "unknown"
        tokens = c.auth.authenticate(body.email, body.password, client_ip=client_ip)
        csrf_token = secrets.token_urlsafe(32)

        response.set_cookie(
            "access_token",
            tokens["access_token"],
            httponly=True,
            secure=c.settings.cookie_secure,
            samesite="lax",
            max_age=tokens["expires_in"],
            path="/api/v1",
        )
        response.set_cookie(
            "csrf_token",
            csrf_token,
            httponly=False,
            secure=c.settings.cookie_secure,
            samesite="lax",
            max_age=tokens["expires_in"],
            path="/api/v1",
        )
        return {**tokens, "csrf_token": csrf_token}

    @app.post("/api/v1/auth/refresh")
    def refresh(body: RefreshRequest, c: ServiceContainer = Depends(get_container)):
        if not body.refresh_token:
            raise SecurityError("Refresh token is required.", 400)
        return c.auth.refresh(body.refresh_token)

    @app.post("/api/v1/auth/logout")
    def logout(
        body: LogoutRequest,
        request: Request,
        response: Response,
        authorization: Optional[str] = Header(default=None),
        c: ServiceContainer = Depends(get_container),
    ):
        access = ""
        if authorization and authorization.lower().startswith("bearer "):
            access = authorization[7:].strip()
        elif "access_token" in request.cookies:
            access = request.cookies["access_token"]
        c.auth.logout(access, body.refresh_token)
        response.delete_cookie("access_token", path="/api/v1")
        response.delete_cookie("csrf_token", path="/api/v1")
        return {"status": "logged_out"}

    @app.get("/api/v1/auth/me")
    def me(principal: Principal = Depends(get_current_principal)):
        return {
            "user_id": principal.user_id,
            "org_id": principal.org_id,
            "email": principal.email,
            "role": principal.role,
        }

    # -----------------------------------------------------------------
    # Documents (tenant-isolated, encrypted, validated)
    # -----------------------------------------------------------------

    @app.post("/api/v1/documents", response_model=DocumentResponse, status_code=201)
    async def upload_document(
        file: UploadFile = File(...),
        principal: Principal = Depends(require_perm("doc:upload")),
        c: ServiceContainer = Depends(get_container),
    ):
        data = await file.read(c.settings.max_upload_bytes + 1)
        return c.documents.upload(principal, file.filename or "document.txt", data)

    @app.get("/api/v1/documents")
    def list_documents(
        principal: Principal = Depends(require_perm("doc:read")),
        c: ServiceContainer = Depends(get_container),
    ):
        return {"documents": c.documents.list_documents(principal)}

    @app.get("/api/v1/documents/{doc_id}/download")
    def download_document(
        doc_id: str,
        principal: Principal = Depends(require_perm("doc:read")),
        c: ServiceContainer = Depends(get_container),
    ):
        doc, plaintext = c.documents.download(principal, doc_id)
        return Response(
            content=plaintext,
            media_type=doc["mime_type"],
            headers={"Content-Disposition": f'attachment; filename="{doc["filename"]}"'},
        )

    @app.delete("/api/v1/documents/{doc_id}")
    def delete_document(
        doc_id: str,
        principal: Principal = Depends(require_perm("doc:delete")),
        c: ServiceContainer = Depends(get_container),
    ):
        c.documents.delete(principal, doc_id)
        return {"status": "deleted", "document_id": doc_id}

    @app.post("/api/v1/documents/{doc_id}/share")
    def share_document(
        doc_id: str,
        body: ShareDocumentRequest,
        principal: Principal = Depends(require_perm("doc:share")),
        c: ServiceContainer = Depends(get_container),
    ):
        c.access.share_document(principal, doc_id, body.target_user_id, body.permission)
        return {"status": "shared", "document_id": doc_id, "target_user_id": body.target_user_id}

    @app.delete("/api/v1/documents/{doc_id}/share/{target_user_id}")
    def unshare_document(
        doc_id: str,
        target_user_id: str,
        principal: Principal = Depends(require_perm("doc:share")),
        c: ServiceContainer = Depends(get_container),
    ):
        c.access.revoke_share(principal, doc_id, target_user_id)
        return {"status": "unshared", "document_id": doc_id, "target_user_id": target_user_id}

    @app.get("/api/v1/documents/{doc_id}/export/pdf")
    def export_pdf(
        doc_id: str,
        principal: Principal = Depends(require_perm("doc:export")),
        c: ServiceContainer = Depends(get_container),
    ):
        doc, raw_bytes = c.documents.download(principal, doc_id)
        text = c.documents.extract_text_safely(doc, raw_bytes)
        detection = detect_legal_document(text)
        pdf_bytes = generate_analysis_report({
            "is_legal": detection.is_legal,
            "legal_confidence": detection.confidence,
            "detected_terms": detection.detected_terms,
            "simplified_text": text[:2000],
            "risk_analysis": "",
        })
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="report_{doc_id[:8]}.pdf"'},
        )

    # -----------------------------------------------------------------
    # Secure AI Analysis & Statute Retrieval
    # -----------------------------------------------------------------

    @app.post("/api/v1/analyze/document/{doc_id}", response_model=AnalyzeResponse)
    def analyze_document(
        doc_id: str,
        body: AnalyzeDocumentRequest,
        principal: Principal = Depends(require_perm("analyze:run")),
        c: ServiceContainer = Depends(get_container),
    ):
        doc, raw_bytes = c.documents.download(principal, doc_id)
        text = c.documents.extract_text_safely(doc, raw_bytes)
        detection = detect_legal_document(text)
        if not detection.is_legal:
            return AnalyzeResponse(
                document_id=doc_id,
                is_legal=False,
                legal_confidence=detection.confidence,
            )

        llm = get_llm()
        all_flags = []
        simplified_out = None
        risk_out = None
        inj_detected = False
        pii_counts = {}
        model_source = "primary"

        if body.mode in ("simplify", "both"):
            sys_prompt, sctx = c.gateway.sanitize_prompt_context(
                SIMPLIFY_SYSTEM_PROMPT.replace("{language}", body.language),
                text,
                principal=principal,
            )
            if sctx.blocked:
                raise SecurityError("Document blocked by PII policy before external LLM submission.", 422)
            inj_detected = inj_detected or sctx.injection_detected
            pii_counts = sctx.pii_counts
            prompt = ChatPromptTemplate.from_messages([
                ("system", "{sys}"),
                ("human", "LEGAL TEXT TO SIMPLIFY:\n---\n{ctx}\n---\nSIMPLIFIED VERSION:"),
            ])
            raw_out, model_source = invoke_with_fallback(
                lambda: (prompt | llm | StrOutputParser()).invoke({"sys": sys_prompt, "ctx": sctx.text}),
                fallback_fn=lambda: "Simplified preview unavailable; please retry.",
            )
            guarded = c.gateway.validate_output(raw_out, untrusted_input=text, principal=principal)
            simplified_out = guarded.text
            all_flags.extend(guarded.flags)

        if body.mode in ("risk", "both"):
            sys_prompt, sctx = c.gateway.sanitize_prompt_context(
                RISK_SYSTEM_PROMPT.replace("{language}", body.language),
                text,
                principal=principal,
            )
            if sctx.blocked:
                raise SecurityError("Document blocked by PII policy before external LLM submission.", 422)
            inj_detected = inj_detected or sctx.injection_detected
            if not pii_counts:
                pii_counts = sctx.pii_counts
            prompt = ChatPromptTemplate.from_messages([
                ("system", "{sys}"),
                ("human", "LEGAL TEXT TO ANALYZE:\n---\n{ctx}\n---\nRISK ANALYSIS:"),
            ])
            raw_out, model_source = invoke_with_fallback(
                lambda: (prompt | llm | StrOutputParser()).invoke({"sys": sys_prompt, "ctx": sctx.text}),
                fallback_fn=lambda: "Risk analysis unavailable; please retry.",
            )
            guarded = c.gateway.validate_output(raw_out, untrusted_input=text, principal=principal)
            risk_out = guarded.text
            all_flags.extend(guarded.flags)

        return AnalyzeResponse(
            document_id=doc_id,
            is_legal=True,
            legal_confidence=detection.confidence,
            simplified_text=simplified_out,
            risk_analysis=risk_out,
            security_flags=sorted(set(all_flags)),
            pii_redacted_types=pii_counts,
            injection_detected=inj_detected,
            model_source=model_source,
        )

    @app.post("/api/v1/analyze/qa/{doc_id}", response_model=QAResponse)
    def qa_document(
        doc_id: str,
        body: DocumentQARequest,
        principal: Principal = Depends(require_perm("analyze:run")),
        c: ServiceContainer = Depends(get_container),
    ):
        doc, raw_bytes = c.documents.download(principal, doc_id)
        text = c.documents.extract_text_safely(doc, raw_bytes)
        sys_prompt, sctx = c.gateway.sanitize_prompt_context(QA_SYSTEM_PROMPT, text, principal=principal)
        if sctx.blocked:
            raise SecurityError("Document blocked by PII policy.", 422)
        _, qctx = c.gateway.sanitize_prompt_context(QA_SYSTEM_PROMPT, body.question, principal=principal)
        if qctx.blocked:
            raise SecurityError("Question blocked by PII policy.", 422)

        prompt = ChatPromptTemplate.from_messages([
            ("system", "{sys}"),
            ("human", "DOCUMENT CONTEXT:\n---\n{ctx}\n---\nQUESTION:\n{q}\nANSWER:"),
        ])
        llm = get_llm()
        raw_out = (prompt | llm | StrOutputParser()).invoke({
            "sys": sys_prompt,
            "ctx": sctx.text,
            "q": qctx.text,
        })
        guarded = c.gateway.validate_output(
            raw_out,
            untrusted_input=f"{text}\n{body.question}",
            principal=principal,
        )
        return QAResponse(
            document_id=doc_id,
            answer=guarded.text,
            security_flags=guarded.flags,
            injection_detected=sctx.injection_detected or qctx.injection_detected,
            valid_citations=guarded.valid_citations,
            invalid_citations=guarded.invalid_citations,
        )

    @app.post("/api/v1/laws/search")
    def search_laws(
        body: LawSearchRequest,
        principal: Principal = Depends(require_perm("law:read")),
        c: ServiceContainer = Depends(get_container),
    ):
        from src.rag.law_index import get_law_index

        idx = get_law_index()
        docs_and_scores = idx.search(body.query, k=body.k)
        safe_docs = filter_authorized_documents([d for d, _ in docs_and_scores], principal)
        return {
            "results": [
                {
                    "act_name": d.metadata.get("act_name", ""),
                    "abbreviation": d.metadata.get("abbreviation", ""),
                    "section": d.metadata.get("section", ""),
                    "title": d.metadata.get("title", ""),
                    "source": d.metadata.get("source", ""),
                }
                for d in safe_docs
            ]
        }

    # -----------------------------------------------------------------
    # Admin Security Audit & Retention
    # -----------------------------------------------------------------

    @app.get("/api/v1/admin/audit")
    def get_audit_logs(
        severity: Optional[str] = Query(default=None),
        event_type: Optional[str] = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        principal: Principal = Depends(require_perm("admin:audit")),
        c: ServiceContainer = Depends(get_container),
    ):
        c.audit.log("admin.audit_viewed", actor_id=principal.user_id, org_id=principal.org_id, details={"limit": limit})
        events = c.audit.query_events(org_id=principal.org_id, severity=severity, event_type=event_type, limit=limit)
        return {"events": events}

    @app.get("/api/v1/admin/audit/verify")
    def verify_audit_chain(
        principal: Principal = Depends(require_perm("admin:audit")),
        c: ServiceContainer = Depends(get_container),
    ):
        valid, bad_seq, total = c.audit.verify_chain()
        c.audit.log(
            "admin.audit_chain_verified" if valid else "admin.audit_chain_broken",
            outcome="success" if valid else "tampered",
            actor_id=principal.user_id,
            org_id=principal.org_id,
            details={"first_bad_seq": bad_seq, "total_checked": total},
        )
        return {"valid": valid, "first_bad_seq": bad_seq, "total_checked": total}

    @app.get("/api/v1/admin/alerts")
    def get_security_alerts(
        window_minutes: int = Query(default=15, ge=1, le=1440),
        principal: Principal = Depends(require_perm("admin:audit")),
        c: ServiceContainer = Depends(get_container),
    ):
        return {"alerts": c.audit.detect_suspicious_activity(org_id=principal.org_id, window_minutes=window_minutes)}

    @app.get("/api/v1/admin/metrics")
    def get_perf_metrics(
        principal: Principal = Depends(require_perm("admin:audit")),
    ):
        from src.security.observability import get_metrics
        return get_metrics().snapshot()

    @app.post("/api/v1/admin/retention/purge")
    def purge_expired_docs(
        principal: Principal = Depends(require_perm("admin:retention")),
        c: ServiceContainer = Depends(get_container),
    ):
        purged = c.documents.purge_expired(principal)
        return {"purged_count": purged}

    return app
