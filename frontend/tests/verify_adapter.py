"""Run from repository root with python -m frontend.tests.verify_adapter."""

import os
import secrets
import tempfile
from contextlib import ExitStack
from pathlib import Path


def verify(root):
    os.environ.update(
        MOCK_LLM="1",
        SECURITY_DB_PATH=str(root / "test.db"),
        LOCAL_STORAGE_DIR=str(root / "documents"),
        STORAGE_BACKEND="local",
    )
    from fastapi.testclient import TestClient

    from api_adapter.main import app, pool
    from src.graph.workflow import run_full_analysis

    text = (
        "This contract agreement between the parties shall govern termination, "
        "indemnification, liability, damages, confidentiality and breach. "
        "The tenant shall pay monthly rent to the landlord."
    )
    with ExitStack() as stack:
        stack.callback(app.state.container.db.close)
        stack.callback(pool.shutdown)
        client = stack.enter_context(TestClient(app))
        prefix = "/api/v1/"
        opts = client.get(prefix + "workspace").json()
        assert opts["mock"]
        url = prefix + "workspace/document"
        body = {"model": opts["model"], "provider": opts["provider"]}
        assert client.post(url, json=body).status_code == 401
        credentials = {
            "email": "example@example.org",
            "password": secrets.token_hex(16) + "Aa1!",
        }
        assert (
            client.post(prefix + "auth/register", json=credentials).status_code == 201
        )
        token = client.post(prefix + "auth/login", json=credentials).json()[
            "access_token"
        ]
        headers = {"Authorization": "Bearer " + token}
        doc = client.post(
            prefix + "documents", files={"file": ("lease.txt", text)}, headers=headers
        )
        assert doc.status_code == 201
        body["document_id"] = doc.json()["document_id"]
        response = client.post(url, json=body, headers=headers)
        assert response.status_code == 200
        direct = run_full_analysis(text, "text", output_language="English")
        assert direct["is_legal"]
        for key in (
            "raw_text",
            "is_legal",
            "legal_confidence",
            "detected_terms",
            "chunk_count",
            "simplified_text",
            "risk_analysis",
        ):
            assert direct[key] == response.json()[key], key
        print("Verified authentication, upload and seven workflow fields.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        verify(Path(folder))
