# Capstone Proof of Concept: Field Ops Mobile-to-AI BFF

**Classification:** `Proof of Concept`  
**Track:** `06-ai-system-architecture`  
**Status:** `Active`  
**Last Updated:** `2026-11-29`

---

## 1. Problem Statement

This POC implements the runnable **Mobile-to-AI Backend-for-Frontend (BFF)** specified in [ref-01-mobile-ai-gateway-architecture.md](../ref-01-mobile-ai-gateway-architecture.md). It unifies Tracks `01`–`05` behind one typed FastAPI service:

1. Mobile cloud-fallback summarization (`POST /v1/summarize`) with server-side PII masking.
2. Tenant-scoped hybrid RAG (`POST /v1/rag/query`): SQLite `FTS5` + NumPy cosine via RRF, with citation verification.
3. A persisted human-in-the-loop (HITL) agent (`/v1/agent/runs` → `/approvals/pending` → `/resume`).

It is consumed by the Android app ([05-android](../../05-android-on-device-ai/exp-01-android-on-device-summarizer/)) and by AI clients through the [MCP server](../poc-02-field-ops-mcp-server/).

---

## 2. Architecture & Security Model

```mermaid
flowchart LR
    Mobile["Android field app"] -->|"Bearer JWT (field_agent)"| BFF
    Sup["Supervisor ops app"] -->|"Bearer JWT (supervisor)"| BFF
    MCP["MCP server (poc-02)"] -->|"Bearer JWT (field_agent only)"| BFF
    subgraph BFF["FastAPI BFF"]
      Auth["auth.py: verify JWT → Principal(subject, tenant, roles)"]
      PII["labkit.redaction: UPI / PAN / Aadhaar / phone / card / email"]
      OTel["telemetry.py: GenAI semconv spans"]
    end
    BFF --> Store["SqliteBffStore (tenant chunks + FTS5 + AgentRunState)"]
    BFF --> Providers["gemini / openai / anthropic / ollama"]
```

**Authorization matrix ([ADR-0005](../adr-0005-bff-authn-authz-and-tenant-binding.md)).** The tenant always comes from the token. Request bodies that include `tenant_id` are rejected with `422`.

| Endpoint | Role | Key controls |
| --- | --- | --- |
| `GET /health` | public | Non-secret metadata only |
| `POST /v1/summarize` | `field_agent` | PII always redacted server-side; categories returned (`pii_categories`) |
| `POST /v1/rag/query` | `field_agent` | `WHERE tenant_id = principal.tenant_id`, query redacted, `verify_citations()`, abstention |
| `POST /v1/agent/runs` | `field_agent` | `initiated_by` recorded; halts at `PENDING_APPROVAL` on mutating tools |
| `GET /v1/agent/runs/{id}` | any | Foreign-tenant IDs → `404` (no enumeration) |
| `GET /v1/agent/approvals/pending` | `supervisor` | Own tenant only; unscoped listing removed |
| `POST /v1/agent/runs/{id}/resume` | `supervisor` | `403` if reviewer started the run (separation of duties); reviewer = token `sub` in audit log |

Other boundary controls:
- The app **fails closed**: it won't start without `AUTH_JWT_SECRET` of at least 32 characters.
- Upstream provider error bodies are logged server-side and replaced with generic messages for clients.
- `X-Correlation-ID` is restricted to `[A-Za-z0-9._:-]{1,64}`, which blocks log and header injection.
- Traces carry token counts, model IDs, tenant and subject, but **never prompt or completion text**.

---

## 3. Run Locally

```bash
cd 06-ai-system-architecture/poc-01-field-ops-ai-bff
cp .env.example .env            # set AUTH_JWT_SECRET (and a provider key for live calls)
uv run uvicorn field_ops_bff.app:create_app --factory --reload --port 8000

# Mint dev tokens (same AUTH_JWT_SECRET as the server)
AGENT=$(uv run python -m field_ops_bff.devtoken --sub ravi --tenant tenant-alpha --role field_agent)
SUP=$(uv run python -m field_ops_bff.devtoken --sub meera --tenant tenant-alpha --role supervisor)

curl -s localhost:8000/v1/summarize -H "Authorization: Bearer $AGENT" \
  -H 'content-type: application/json' -d '{"note_text":"Call +91 98765 43210 re SHP-1042"}'
```

### Tracing

```bash
OTEL_TRACES_EXPORTER=console uv run uvicorn field_ops_bff.app:create_app --factory
# or ship to any OTLP collector (Jaeger, Tempo, Honeycomb, Langfuse):
OTEL_TRACES_EXPORTER=otlp OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318 uv run uvicorn ...
```

### Container (Cloud Run / any OCI runtime)

```bash
# from the repo root: the image needs the workspace's labkit package and root uv.lock
docker build -f 06-ai-system-architecture/poc-01-field-ops-ai-bff/Dockerfile -t field-ops-bff .
docker run -p 8080:8080 -e AUTH_JWT_SECRET="$(openssl rand -base64 48)" -e GEMINI_API_KEY=... field-ops-bff

# Cloud Run (asia-south1 = Mumbai), secrets from Secret Manager:
gcloud run deploy field-ops-bff --source . --region asia-south1 \
  --set-secrets AUTH_JWT_SECRET=bff-jwt:latest,GEMINI_API_KEY=gemini-key:latest
```

The image is multi-stage, runs as a non-root user, has a `/health` `HEALTHCHECK`, and honours `$PORT`. CI builds it and smoke-tests fail-closed startup plus a `401` on unauthenticated calls.

---

## 4. Tests

```bash
uv run ruff check . && uv run pytest -v
```

17 offline tests (`httpx.ASGITransport` + `MockTransport`):
- **Happy paths:** summarize with UPI and email redaction, tenant-scoped RAG with citations, the full HITL pause → list → approve lifecycle, and the approver recorded in the audit log.
- **Negative auth paths:** missing, forged, expired, `alg=none` and malformed tokens, plus `tenant_id` smuggled in the body. Also: a field agent trying to approve, a supervisor approving their own run, and a cross-tenant supervisor's listing, read and approve attempts. The app also refuses to start without a secret.
- **Storage:** tenant isolation, plus the embedding-matrix cache being invalidated on write and never crossing tenants.
- **Telemetry:** server span annotated with correlation ID, tenant and subject; chat and embedding spans with token usage nested under it; no prompt text anywhere.

---

## 5. Limitations & Production Path

- **HS256 shared secret** keeps the POC offline. Production verifies RS256/ES256 against the IdP JWKS (only `auth._decode` changes).
- **In-process SQLite.** Production replaces `SqliteBffStore` with Postgres + pgvector and adds Redis for rate limits ([deployment topology](../../architecture/deployment-edge-cloud-topology.md)).
- **Regex PII redaction** catches structured identifiers, not names or street addresses. Pair it with an NER-based DLP service before handling real customer data.
- **No rate limiting yet** (OWASP LLM06:2026). The next step is a per-tenant and per-subject token bucket in the auth dependency layer.
