# Architecture, Data-Flow & Trust Boundaries

## 1. Enterprise Security Architecture

```mermaid
flowchart TB
    subgraph Client["Untrusted Clients"]
        UI["Streamlit UI (:8501)"]
        ADM["Admin Security Dashboard"]
        EXT["API Clients / Lawyers / Clients"]
    end

    subgraph Edge["Hardened FastAPI v1 Edge (:8000)"]
        MW["SecurityMiddleware<br/>Headers · Correlation ID · Size Cap · Rate Limit"]
        AUTH["Auth / RBAC / CSRF Deps<br/>JWT · Argon2id · Tenant Scope"]
    end

    subgraph Core["Security & AI Services"]
        DOCS["DocumentService<br/>Magic Bytes · Zip-Bomb · SHA-256 · Malware Hook"]
        PII["PIIService<br/>Redact / Block Policy"]
        GW["LocalRAGSecurityGateway<br/>Hierarchy · Delimiters · Citations · Output Mask"]
        CACHE["PolicyScopedSemanticCache<br/>Tenant · Role · Policy · Entity Keys"]
        WF["Existing LangGraph / Chains / Law Index<br/>(all-MiniLM-L6-v2 · FAISS · BERT)"]
        AUD["AuditLogger<br/>SHA-256 Hash Chain · Alerts"]
    end

    subgraph Store["Encrypted Persistence"]
        DB["SQLite (prod: Encrypted RDS Postgres)<br/>Bound Params Only"]
        ST["StorageBackend<br/>Local AES-256-GCM / Hardened S3 KMS"]
    end

    subgraph LLM["External Model Providers"]
        PROV["Groq / Google Gemini<br/>(dev: MOCK_LLM=1)"]
    end

    EXT --> MW --> AUTH
    UI --> WF
    ADM --> AUD
    AUTH --> DOCS --> ST
    AUTH --> DOCS --> DB
    DOCS --> PII --> GW --> WF --> PROV
    GW --> CACHE
    AUTH --> AUD --> DB
    DOCS --> AUD
    GW --> AUD
```

## 2. Trust Boundaries & Data Flow

```mermaid
flowchart LR
    subgraph Z1["Zone 1 — Untrusted"]
        U["User Request / File Bytes"]
    end

    subgraph Z2["Zone 2 — Validated API Boundary"]
        V["Pydantic extra=forbid + Signature Check + JWT/CSRF"]
    end

    subgraph Z3["Zone 3 — Tenant-Isolated Application Core"]
        T["org_id Ownership Filter + AES-256-GCM + PII Masking + Delimiters"]
    end

    subgraph Z4["Zone 4 — External Third Parties"]
        L["Groq / Gemini API"]
        S["AWS S3 (SSE-KMS)"]
    end

    U --> V --> T
    T -->|"Redacted & Delimited Text Only"| L
    T -->|"Envelope-Encrypted Ciphertext"| S
```

## 3. AWS Deployment Architecture (`infra/terraform/`)

```mermaid
flowchart TB
    USR["HTTPS Clients"] --> WAF["AWS WAFv2<br/>Managed Rules + IP Rate Limit"]
    WAF --> ALB["ALB (TLS 1.2+)"]
    subgraph VPC["Isolated VPC (10.20.0.0/16)"]
        subgraph PRIV["Private Subnets (AZ-a / AZ-b)"]
            ECS["ECS Fargate Tasks<br/>Non-Root Container (uid 10001)"]
            RDS["Optional RDS Postgres 16<br/>KMS Encrypted · IAM Auth"]
        end
        VPCE["S3 Gateway VPC Endpoint"]
    end
    ECS --> VPCE --> S3["Private S3 Documents<br/>Block Public Access · SSE-KMS · TLS-Only"]
    ECS --> SM["AWS Secrets Manager<br/>(KMS Encrypted)"]
    ECS --> RDS
    CT["CloudTrail (Multi-Region)<br/>Log Validation + KMS"] --> CTS3["CloudTrail S3"]
    ECS --> CW["CloudWatch Logs + Alarms"] --> SNS["SNS Security Alerts"]
    GD["GuardDuty (S3 Logs)"] --> CW
    BK["AWS Backup (Daily, 35d)"] --> RDS
```
