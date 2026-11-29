# Capstone Proof of Concept: Field Ops Mobile-to-AI BFF

**Classification:** `Proof of Concept`  
**Track:** `06-ai-system-architecture`  
**Status:** `Completed`  
**Last Updated:** `2026-11-29`

---

## 1. Problem Statement

This Capstone POC implements the runnable **Mobile-to-AI Backend-for-Frontend (BFF)** specified in [ref-01-mobile-ai-gateway-architecture.md](../ref-01-mobile-ai-gateway-architecture.md) and [architecture/dataflow-rag-and-hitl-approval.md](../../architecture/dataflow-rag-and-hitl-approval.md). It unifies the core capabilities from Tracks `01`–`05` behind one typed FastAPI service:
1. Mobile cloud-fallback summarization (`POST /v1/summarize`) with automatic PII masking.
2. Tenant-scoped Hybrid RAG (`POST /v1/rag/query`) with SQLite `FTS5` + NumPy cosine RRF and citation verification.
3. Persisted Human-in-the-Loop (HITL) agent workflow (`POST /v1/agent/runs` -> `/approvals/pending` -> `/resume`).

---

## 2. API Endpoints & Architecture

```mermaid
flowchart LR
    Mobile["Android Field App (05)"] -->|"POST /v1/summarize (X-Correlation-ID)"| BFF["FastAPI BFF"]
    Supervisor["Supervisor App / CLI"] -->|"POST /v1/rag/query & /v1/agent/runs/*"| BFF
    BFF --> Sec["redact_pii() + Correlation Middleware"]
    BFF --> Store["SqliteBffStore (Tenant Chunks + FTS5 + AgentRunState)"]
    BFF --> Providers["Switchable LLM & Embedder (gemini / openai / anthropic / ollama)"]
```

| Endpoint | Purpose | Key Controls |
| --- | --- | --- |
| `GET /health` | Liveness & active provider inspection | Non-secret metadata only |
| `POST /v1/summarize` | Android `CloudFallbackPort` endpoint | `redact_pii()` before upstream LLM call |
| `POST /v1/rag/query` | Tenant-scoped hybrid RAG Q&A | `WHERE tenant_id = ?` pre-filter, `verify_citations()`, abstention |
| `POST /v1/agent/runs` | Start bounded HITL operations run | Persists `AgentRunState` in SQLite; halts on mutating tools |
| `GET /v1/agent/approvals/pending` | List runs awaiting supervisor decision | Optional `tenant_id` filter |
| `POST /v1/agent/runs/{run_id}/resume` | Approve or reject pending action | `409 Conflict` on mismatched `action_id` |

---

## 3. Prerequisites & Setup

```bash
cd 06-ai-system-architecture/poc-01-field-ops-ai-bff
uv sync
cp .env.example .env

# Run FastAPI locally (optional)
uv run uvicorn field_ops_bff.app:app --reload --port 8000
```

---

## 4. Running & Testing

```bash
uv run ruff check .
uv run pytest -v
```

### Observed Test Scope
- `uv run ruff check .` — Passed (`All checks passed!`).
- `uv run pytest -v` — `8 passed in 4.13s` (offline `httpx.ASGITransport` + `MockTransport` tests covering `/health`, PII redaction & `X-Correlation-ID` on `/v1/summarize`, strict `tenant_id` isolation & citation verification on `/v1/rag/query`, and SQLite-persisted HITL `/v1/agent/runs` -> `/approvals/pending` -> `/resume` lifecycle).

---

## 5. Limitations & Production Hardening Path

- **In-process SQLite:** Designed for single-node POC verification; production deployments replace `SqliteBffStore` with `Postgres + pgvector` + Redis (`deployment-edge-cloud-topology.md`).
- **Authentication:** Assumes upstream API Gateway handles OAuth2/OIDC JWT validation and passes verified `tenant_id` / `reviewer` claims.
