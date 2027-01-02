"""Additive routes on the original FastAPI factory. Run from the repository root."""

import base64
import multiprocessing
import os
import threading
import time
from concurrent.futures import ProcessPoolExecutor
from typing import Literal

from fastapi import Depends
from pydantic import Field

from eval.security_guards import UNTRUSTED_CLOSE, UNTRUSTED_OPEN
from src.api.app import create_app
from src.api.deps import get_container, require_perm
from src.api.schemas import StrictModel
from src.rag.lexical import is_low_memory_mode
from src.security.iam import SecurityError
from src.utils.config import AVAILABLE_MODELS, get_active_provider_and_model
from src.utils.pdf_export import generate_analysis_report, generate_case_report

from .worker import execute

app = create_app()
container = Depends(get_container)
# In LOW_MEMORY_MODE (<=512 MB hosts), run serially in-process under a lock to avoid
# spawning a second Python interpreter alongside FastAPI.
_LOW_MEMORY = is_low_memory_mode()
_EXEC_LOCK = threading.Lock()
pool = None if _LOW_MEMORY else ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn"))
access = Depends(require_perm("analyze:run"))


class Work(StrictModel):
    provider: Literal["groq", "gemini"]
    model: str = Field(min_length=1, max_length=150, pattern=r"^[a-zA-Z0-9._:/-]+$")
    language: Literal[
        "English",
        "Hindi",
        "Tamil",
        "Bengali",
        "Telugu",
        "Marathi",
        "Gujarati",
        "Kannada",
    ] = "English"
    document_id: str = Field(default="", max_length=64)
    text: str = Field(default="", max_length=100000)
    other: str = Field(default="", max_length=100000)
    high: bool = False


@app.get("/api/v1/workspace")
def options(c=container):
    provider, model = get_active_provider_and_model()
    return {
        "models": AVAILABLE_MODELS,
        "provider": provider,
        "model": model,
        "mock": os.getenv("MOCK_LLM", "").strip() == "1",
        "limit": c.settings.max_upload_bytes,
        "chars": c.settings.max_llm_input_chars,
    }


@app.post("/api/v1/workspace/{mode}")
def work(
    mode: Literal["document", "research", "compare", "ask", "clauses", "connect"],
    body: Work,
    principal=access,
    c=container,
):
    start = time.monotonic()
    flags = set()
    security = {"pii_counts": {}, "injection_detected": False, "truncated": False}

    def clean(value):
        if not value.strip():
            raise SecurityError("Text is required.", 422)
        _, ctx = c.gateway.sanitize_prompt_context("system", value, principal=principal)
        if ctx.blocked:
            raise SecurityError("Blocked by workspace privacy policy.", 422)
        security["injection_detected"] |= ctx.injection_detected
        security["truncated"] |= ctx.truncated
        for key, n in ctx.pii_counts.items():
            security["pii_counts"][key] = security["pii_counts"].get(key, 0) + n
        return (
            ctx.text.removeprefix(UNTRUSTED_OPEN).removesuffix(UNTRUSTED_CLOSE).strip()
        )

    raw = body.text
    if mode in ("document", "ask", "clauses"):
        doc, data = c.documents.download(principal, body.document_id)
        raw = c.documents.extract_text_safely(doc, data)
        security["sha256_prefix"] = doc["sha256"][:16]
    if mode == "research":
        c.access.require_permission(principal, "law:read")
    if mode == "ask" and not 2 <= len(body.other.strip()) <= 1000:
        raise SecurityError("Use 2–1000 characters.", 422)
    text = clean(raw) if mode != "connect" else ""
    other = clean(body.other) if mode in ("ask", "compare") else ""
    try:
        if _LOW_MEMORY:
            with _EXEC_LOCK:
                result = execute(
                    mode,
                    body.provider,
                    body.model,
                    text,
                    other,
                    body.language,
                    body.high,
                )
        else:
            result = pool.submit(
                execute,
                mode,
                body.provider,
                body.model,
                text,
                other,
                body.language,
                body.high,
            ).result(timeout=270)
    except Exception as exc:
        raise SecurityError(
            "Processing failed. Check server dependencies and model availability.", 503
        ) from exc
    if result.get("error"):
        raise SecurityError(
            "Could not process input. Check the file and embedding model.", 422
        )
    result.pop("input_data", None)
    result.pop("law_context", None)
    for record in [result, *result.get("clauses", [])]:
        for key in (
            "simplified_text",
            "risk_analysis",
            "summary",
            "negotiation_tip",
            "answer",
            "case_analysis",
        ):
            value = record.get(key)
            if not value:
                continue
            if value.lower().startswith(
                (
                    "[error",
                    "[simplification failed",
                    "[risk analysis failed",
                    "[case analysis failed",
                    "failed to answer",
                    "[failed",
                )
            ):
                record[key] = (
                    "Generation failed. Check your model connection and retry."
                )
                flags.add("Generation failed")
                continue
            guarded = c.gateway.validate_output(
                value, untrusted_input=text + " " + other, principal=principal
            )
            record[key] = guarded.text
            flags.update(guarded.flags)
            if key == "answer":
                result.update(
                    valid=guarded.valid_citations, invalid=guarded.invalid_citations
                )
    result.update(
        security=security,
        flags=sorted(flags),
        processing_time_ms=round((time.monotonic() - start) * 1000),
    )
    if mode in ("document", "research") and principal.has_permission("doc:export"):
        report = (
            generate_case_report if mode == "research" else generate_analysis_report
        )
        try:
            result["pdf"] = base64.b64encode(report(result)).decode("ascii")
        except Exception:  # noqa: BLE001 - third-party PDF errors must not discard analysis
            result["flags"].append("PDF unavailable")
    return result
