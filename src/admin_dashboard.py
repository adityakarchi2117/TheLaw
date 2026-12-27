"""Phase 7: Administrator Security & Audit Dashboard (Streamlit).

Run standalone:
    streamlit run src/admin_dashboard.py

Displays active suspicious-activity alerts, SHA-256 hash-chain integrity status,
authentication/authorization activity, and filtered audit events (never raw
contracts, passwords, tokens, or API keys).
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from src.security.audit import AuditLogger
from src.security.config import get_security_settings
from src.security.database import SecurityDatabase

st.set_page_config(page_title="TheLaw Security Admin Dashboard", page_icon="🛡️", layout="wide")
st.title("🛡️ TheLaw — Administrator Security Dashboard")

settings = get_security_settings()
db = SecurityDatabase(settings.db_path)
audit = AuditLogger(db)

col1, col2, col3 = st.columns(3)
valid, bad_seq, total = audit.verify_chain()
alerts = audit.detect_suspicious_activity(window_minutes=60)

with col1:
    st.metric("Audit Records", total)
with col2:
    st.metric("Hash Chain Integrity", "VALID" if valid else f"TAMPERED (seq {bad_seq})")
with col3:
    st.metric("Active Alerts (60m)", len(alerts))

if not valid:
    st.error(f"CRITICAL: Audit hash chain integrity failed at seq={bad_seq}.")

st.subheader("Active Security Alerts (last 60 minutes)")
if alerts:
    st.dataframe(pd.DataFrame(alerts), use_container_width=True)
else:
    st.success("No suspicious activity rules triggered in the selected window.")

st.subheader("Audit Event Explorer")
fcol1, fcol2 = st.columns(2)
with fcol1:
    sev_filter = st.selectbox("Severity", ["ALL", "CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"])
with fcol2:
    limit = st.slider("Max rows", min_value=20, max_value=500, value=100, step=20)

events = audit.query_events(
    severity=None if sev_filter == "ALL" else sev_filter,
    limit=limit,
)
if events:
    rows = [
        {
            "seq": e["seq"],
            "timestamp": e["timestamp"],
            "severity": e["severity"],
            "event_type": e["event_type"],
            "outcome": e["outcome"],
            "actor_id": e["actor_id"],
            "org_id": e["org_id"],
            "correlation_id": e["correlation_id"],
            "resource": f"{e['resource_type']}:{e['resource_id']}" if e["resource_id"] else "",
            "hash_prefix": e["entry_hash"][:12],
        }
        for e in events
    ]
    st.dataframe(pd.DataFrame(rows), use_container_width=True)
else:
    st.info("No audit events recorded yet. Use the FastAPI v1 endpoints or run security tests to populate events.")
