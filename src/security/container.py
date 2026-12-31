"""Framework-agnostic service container for TheLaw security layer.

Shared by both FastAPI (``src/api/deps.py``) and Streamlit (``streamlit_app.py``)
so the Streamlit app does not require FastAPI to be installed.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from src.security.ai_gateway import LocalRAGSecurityGateway, PolicyScopedSemanticCache
from src.security.audit import AuditLogger
from src.security.config import SecuritySettings
from src.security.database import SecurityDatabase
from src.security.documents import DocumentService, MalwareScanner
from src.security.iam import AccessControl, AuthService
from src.security.storage import StorageBackend, build_storage_backend


@dataclass
class ServiceContainer:
    settings: SecuritySettings
    db: SecurityDatabase
    audit: AuditLogger
    auth: AuthService
    access: AccessControl
    storage: StorageBackend
    documents: DocumentService
    gateway: LocalRAGSecurityGateway
    cache: Optional[PolicyScopedSemanticCache] = None


def build_container(
    settings: SecuritySettings,
    *,
    storage: Optional[StorageBackend] = None,
    scanner: Optional[MalwareScanner] = None,
) -> ServiceContainer:
    db = SecurityDatabase(settings.db_path)
    audit = AuditLogger(db)
    auth = AuthService(db, audit, settings)
    access = AccessControl(db, audit)
    store = storage or build_storage_backend(settings)
    docs = DocumentService(db, store, access, audit, settings, scanner=scanner)
    gateway = LocalRAGSecurityGateway(
        audit=audit,
        pii_policy=settings.pii_policy,
        max_input_chars=settings.max_llm_input_chars,
    )
    return ServiceContainer(
        settings=settings,
        db=db,
        audit=audit,
        auth=auth,
        access=access,
        storage=store,
        documents=docs,
        gateway=gateway,
    )
