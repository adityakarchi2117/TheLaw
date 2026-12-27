"""Performance optimization & regression tests."""

from __future__ import annotations

import secrets
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from src.api.app import create_app
from src.legal_detector import detect_legal_document
from src.rag.embedder import EmbeddingPipeline, clear_embedding_cache, get_embedding_cache_stats
from src.rag.law_index import LawIndexBuilder
from src.security.config import SecuritySettings
from src.security.observability import get_metrics


def test_precompiled_legal_detector_accuracy_and_speed():
    text = (
        "This Service Agreement establishes liability, indemnification, termination upon written notice, "
        "confidentiality, governing law, jurisdiction, arbitration, force majeure, and severability."
    )
    res = detect_legal_document(text)
    assert res.is_legal is True
    assert res.confidence >= 0.75

    t0 = time.perf_counter()
    for _ in range(100):
        detect_legal_document(text)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 500.0  # comfortably under 5 ms/call


def test_embedding_query_lru_cache_hits():
    clear_embedding_cache()
    try:
        pipe = EmbeddingPipeline()
        fake_model = MagicMock()
        fake_model.embed_query.return_value = [0.1, 0.2, 0.3]
        pipe._model = fake_model

        v1 = pipe.embed_query("punishment for murder")
        v2 = pipe.embed_query("punishment for murder")
        assert v1 == v2
        assert fake_model.embed_query.call_count == 1
        stats = get_embedding_cache_stats()
        assert stats["hits"] == 1 and stats["misses"] == 1
    finally:
        clear_embedding_cache()


@pytest.mark.skipif(
    not (Path(__file__).resolve().parent.parent / "data" / "law_index" / "index.faiss").exists(),
    reason="data/law_index/ is gitignored and not present in CI",
)
def test_law_index_lazy_load_skips_corpus_reparse():
    builder = LawIndexBuilder()
    builder.load_index()
    assert builder._laws is None  # did not re-parse 12 statute JSON/TXT files
    stats = builder.stats()
    assert stats["index_ready"] is True
    assert stats["law_count"] > 2000


def test_admin_metrics_endpoint_rbac_and_tracking(tmp_path, monkeypatch):
    monkeypatch.setenv("MOCK_LLM", "1")
    get_metrics().reset()
    cfg = SecuritySettings(
        db_path=tmp_path / "m.db",
        local_storage_dir=tmp_path / "store",
        jwt_secret_key=secrets.token_urlsafe(48),
        encryption_master_key=secrets.token_bytes(32),
    )
    client = TestClient(create_app(settings=cfg))
    r1 = client.post("/api/v1/auth/register", json={"email": "adm@o.com", "password": "StrongPassword123!", "role": "admin", "org_name": "OrgOne"})
    assert r1.status_code == 201, r1.text
    adm_tok = client.post("/api/v1/auth/login", json={"email": "adm@o.com", "password": "StrongPassword123!"}).json()["access_token"]
    client.cookies.clear()

    r2 = client.post("/api/v1/auth/register", json={"email": "usr@o.com", "password": "StrongPassword123!", "role": "client", "org_name": "OrgTwo"})
    assert r2.status_code == 201, r2.text
    usr_tok = client.post("/api/v1/auth/login", json={"email": "usr@o.com", "password": "StrongPassword123!"}).json()["access_token"]
    client.cookies.clear()

    assert client.get("/api/v1/admin/metrics", headers={"Authorization": f"Bearer {usr_tok}"}).status_code == 403
    resp = client.get("/api/v1/admin/metrics", headers={"Authorization": f"Bearer {adm_tok}"})
    assert resp.status_code == 200
    body = resp.json()
    assert "routes" in body and "embedding_cache" in body
    client.app.state.container.db.close()
