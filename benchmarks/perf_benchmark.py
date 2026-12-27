"""Reproducible repository-wide performance benchmark (baseline & post-optimization).

Measures real latencies (P50 / P95 / P99), startup/load times, memory (RSS MB),
and throughput locally with ``MOCK_LLM=1`` (zero paid API cost).

Usage:
    MOCK_LLM=1 python -m benchmarks.perf_benchmark --label baseline
    MOCK_LLM=1 python -m benchmarks.perf_benchmark --label optimized
    python -m benchmarks.perf_benchmark --compare
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import secrets
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List

import psutil

os.environ.setdefault("MOCK_LLM", "1")

BENCH_DIR = Path(__file__).resolve().parent
SAMPLE_CONTRACT = (
    "SERVICE AGREEMENT\n\n"
    "This Service Agreement is entered into on 15 January 2026 between Acme Technologies Pvt. Ltd. "
    "(\"Client\") and Zenith Consulting LLP (\"Vendor\").\n\n"
    "1. Scope of Services and Payment\n"
    "Vendor shall provide software development and maintenance services to Client for a term of 12 months. "
    "Client shall pay Vendor INR 5,00,000 per month within 60 days of receipt of an undisputed invoice. "
    "Late payments shall not accrue interest.\n\n"
    "2. Intellectual Property Rights\n"
    "All deliverables, source code, inventions, and pre-existing tools used or created by Vendor during the "
    "term shall automatically become the exclusive property of Client without additional compensation.\n\n"
    "3. Confidentiality\n"
    "Vendor shall maintain strict confidentiality of all Client information in perpetuity, including after "
    "termination of this Agreement. Contact legal@acme.example, PAN ABCDE1234F, +91 9876543210.\n\n"
    "4. Limitation of Liability and Indemnification\n"
    "Vendor accepts unlimited liability for all direct, indirect, incidental, and consequential damages, "
    "including loss of profits. Vendor shall indemnify, defend, and hold harmless Client from any and all "
    "claims, penalties, and legal expenses arising out of this Agreement. Client's total aggregate liability "
    "under this Agreement is capped at INR 10,000.\n\n"
    "5. Termination\n"
    "Client may terminate this Agreement immediately at any time, for any reason, without prior notice or "
    "penalty. Vendor may terminate this Agreement only upon 90 days' prior written notice and must pay an "
    "early termination penalty of INR 10,00,000.\n\n"
    "6. Non-Compete\n"
    "For a period of 5 years following termination, Vendor shall not provide similar software services to any "
    "business anywhere in India.\n\n"
    "7. Governing Law and Jurisdiction\n"
    "This Agreement shall be governed by the laws of India, and courts in Mumbai shall have exclusive "
    "jurisdiction over any disputes. Force majeure and severability clauses apply hereunder.\n"
)

CASE_QUERY = "A business partner was deceived by a fake promise to transfer ownership of a car and handed over cash."


def _pct(samples: List[float], p: float) -> float:
    if not samples:
        return 0.0
    s = sorted(samples)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[idx], 3)


def _measure(fn: Callable[[], object], runs: int, warmup: int = 1) -> Dict[str, float]:
    for _ in range(warmup):
        fn()
    times: List[float] = []
    for _ in range(runs):
        t0 = time.perf_counter()
        fn()
        times.append((time.perf_counter() - t0) * 1000.0)
    avg = sum(times) / len(times)
    return {
        "runs": runs,
        "avg_ms": round(avg, 3),
        "p50_ms": _pct(times, 50),
        "p95_ms": _pct(times, 95),
        "p99_ms": _pct(times, 99),
    }


def _rss_mb() -> float:
    return round(psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024), 2)


def run_benchmarks(label: str) -> Dict[str, object]:
    results: Dict[str, object] = {
        "label": label,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "env": {
            "python": sys.version.split()[0],
            "os": platform.platform(),
            "cpu_count": os.cpu_count(),
            "ram_total_gb": round(psutil.virtual_memory().total / (1024 ** 3), 2),
        },
        "memory_mb": {"start_rss": _rss_mb()},
        "metrics": {},
    }
    m = results["metrics"]
    mem = results["memory_mb"]

    # 1. Legal detection (pure CPU regex)
    from src.legal_detector import detect_legal_document
    m["legal_detect"] = _measure(lambda: detect_legal_document(SAMPLE_CONTRACT), runs=100, warmup=5)

    # 2. Clause segmentation
    from src.segmentation import segment_into_clauses
    m["clause_segment"] = _measure(lambda: segment_into_clauses(SAMPLE_CONTRACT), runs=100, warmup=5)
    clauses = [c["text"] for c in segment_into_clauses(SAMPLE_CONTRACT)]

    # 3. Law index cold load
    from src.rag.law_index import LawIndexBuilder, reset_law_index
    reset_law_index()
    t0 = time.perf_counter()
    law_idx = LawIndexBuilder()
    law_idx.build_index()
    m["law_index_cold_load_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
    mem["after_law_index_rss"] = _rss_mb()

    # 4. Law FAISS search (warm)
    m["law_search"] = _measure(lambda: law_idx.search(CASE_QUERY, k=5), runs=20, warmup=2)

    # 5. Repeated query embedding (cache benefit check)
    from src.rag.embedder import EmbeddingPipeline
    emb = EmbeddingPipeline()
    m["embed_query_warm"] = _measure(lambda: emb.embed_query(CASE_QUERY), runs=20, warmup=2)

    # 6. BERT clause classifier cold load + batch inference
    from src.classification import ClassifierPipeline
    clf = ClassifierPipeline()
    t1 = time.perf_counter()
    clf.load_model()
    m["bert_cold_load_ms"] = round((time.perf_counter() - t1) * 1000.0, 2)
    mem["after_bert_rss"] = _rss_mb()
    m["bert_classify_batch_8"] = _measure(lambda: clf.classify_batch(clauses), runs=10, warmup=1)

    # 7. Full LangGraph Contract Analysis workflow (warm, MOCK_LLM=1)
    from src.graph.workflow import run_full_analysis, run_case_research
    m["workflow_full_analysis_warm"] = _measure(
        lambda: run_full_analysis(SAMPLE_CONTRACT, "text"), runs=5, warmup=1
    )

    # 8. Case Research workflow (warm, MOCK_LLM=1)
    m["workflow_case_research_warm"] = _measure(
        lambda: run_case_research(CASE_QUERY), runs=10, warmup=1
    )

    # 9. PDF export generation
    from src.utils.pdf_export import generate_analysis_report
    sample_result = run_full_analysis(SAMPLE_CONTRACT, "text")
    m["pdf_export"] = _measure(lambda: generate_analysis_report(sample_result), runs=20, warmup=2)

    # 10. FastAPI v1 API benchmarks (Auth, Upload, List, Analyze, Audit Verify)
    from fastapi.testclient import TestClient
    from src.api.app import create_app
    from src.security.config import SecuritySettings

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        cfg = SecuritySettings(
            app_env="development",
            db_path=tmp_path / "perf.db",
            local_storage_dir=tmp_path / "store",
            jwt_secret_key=secrets.token_urlsafe(48),
            encryption_master_key=secrets.token_bytes(32),
            api_rate_limit_per_min=5000,
            auth_rate_limit_per_min=500,
        )
        client = TestClient(create_app(settings=cfg))
        client.post("/api/v1/auth/register", json={
            "email": "perf@firm.com", "password": "StrongPassword123!", "role": "admin", "org_name": "PerfOrg"
        })
        tok = client.post("/api/v1/auth/login", json={
            "email": "perf@firm.com", "password": "StrongPassword123!"
        }).json()["access_token"]
        client.cookies.clear()
        hdr = {"Authorization": f"Bearer {tok}"}

        doc_id = client.post(
            "/api/v1/documents",
            headers=hdr,
            files={"file": ("contract.txt", SAMPLE_CONTRACT.encode("utf-8"), "text/plain")},
        ).json()["document_id"]

        m["api_list_docs"] = _measure(lambda: client.get("/api/v1/documents", headers=hdr), runs=30, warmup=3)
        m["api_analyze_doc"] = _measure(
            lambda: client.post(f"/api/v1/analyze/document/{doc_id}", headers=hdr, json={"mode": "both"}),
            runs=20, warmup=2,
        )
        m["api_laws_search"] = _measure(
            lambda: client.post("/api/v1/laws/search", headers=hdr, json={"query": CASE_QUERY, "k": 5}),
            runs=20, warmup=2,
        )
        m["api_audit_verify"] = _measure(
            lambda: client.get("/api/v1/admin/audit/verify", headers=hdr),
            runs=20, warmup=2,
        )
        client.app.state.container.db.close()

    mem["end_rss"] = _rss_mb()

    out_file = BENCH_DIR / f"{label}.json"
    out_file.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"Saved benchmark to {out_file}")
    print(json.dumps(results, indent=2))
    return results


def compare() -> None:
    base_path = BENCH_DIR / "baseline.json"
    opt_path = BENCH_DIR / "optimized.json"
    if not base_path.exists() or not opt_path.exists():
        print("Run both --label baseline and --label optimized first.")
        return
    base = json.loads(base_path.read_text(encoding="utf-8"))
    opt = json.loads(opt_path.read_text(encoding="utf-8"))

    print("\n| Metric | Before (P50 / val) | After (P50 / val) | Change |")
    print("|---|---:|---:|---:|")
    bm, om = base["metrics"], opt["metrics"]
    for key in sorted(bm.keys()):
        bv, ov = bm[key], om.get(key)
        if isinstance(bv, dict) and isinstance(ov, dict):
            b50, o50 = bv["p50_ms"], ov["p50_ms"]
            pct = ((b50 - o50) / b50 * 100.0) if b50 else 0.0
            print(f"| {key} | {b50:.2f} ms (P95 {bv['p95_ms']:.2f}) | {o50:.2f} ms (P95 {ov['p95_ms']:.2f}) | {pct:+.1f}% |")
        elif isinstance(bv, (int, float)) and isinstance(ov, (int, float)):
            pct = ((bv - ov) / bv * 100.0) if bv else 0.0
            print(f"| {key} | {bv:.2f} ms | {ov:.2f} ms | {pct:+.1f}% |")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", default="baseline")
    parser.add_argument("--compare", action="store_true")
    args = parser.parse_args()
    if args.compare:
        compare()
    else:
        run_benchmarks(args.label)


if __name__ == "__main__":
    main()
