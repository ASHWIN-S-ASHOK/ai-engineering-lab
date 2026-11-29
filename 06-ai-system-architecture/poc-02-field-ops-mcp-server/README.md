# Proof of Concept 02: Field Ops MCP Server

**Classification:** `Proof of Concept`  
**Track:** `06-ai-system-architecture`  
**Status:** `Active`  
**Last Updated:** `2026-11-29`

---

## 1. Problem Statement

AI clients (Claude Desktop, Claude Code, IDE agents) increasingly reach enterprise systems through the [Model Context Protocol](https://modelcontextprotocol.io). The naive approach is an MCP server that talks straight to the database or holds admin credentials. That turns every connected AI client into a privileged insider and bypasses the controls built into the [BFF](../poc-01-field-ops-ai-bff/).

This POC exposes the BFF's capabilities over MCP **without widening its attack surface**.

## 2. Design

```mermaid
flowchart LR
    Client["AI client (Claude, IDE agent)"] -->|MCP stdio / streamable HTTP| MCP["field-ops MCP server"]
    MCP -->|"Bearer JWT, field_agent only"| BFF["Field Ops BFF (auth, tenant scope, PII, citations)"]
    Human["Supervisor (Ops app)"] -->|"supervisor JWT"| BFF
```

| Decision | Why |
| --- | --- |
| MCP server is a **BFF client**, never a DB client | All auth, tenant scoping, PII redaction and citation checks apply unchanged |
| Authenticates with a **`field_agent`** token; **refuses to start with a `supervisor` token** | Least privilege, enforced at startup rather than by convention |
| **No approve/reject tool** | A model must never clear its own HITL gate (OWASP LLM03:2026 Excessive Agency; agentic ASI list). Approvals stay in a human UI |
| Tool annotations (`read_only_hint`, `destructive_hint=False`) | Clients can auto-allow reads and prompt for `start_operations_run` |
| BFF errors → `ToolError` with the BFF's already-sanitized message | Provider internals never reach the model |
| Server `instructions` tell the model to report abstentions and pending approvals honestly | Reduces hallucinated "I've issued the refund" replies |

### Tools

| Tool | BFF call | Notes |
| --- | --- | --- |
| `search_policies(query, top_k)` | `POST /v1/rag/query` | Returns `answer`, `abstained`, verbatim `citations` |
| `summarize_field_note(note)` | `POST /v1/summarize` | PII masked server-side; returns detected categories |
| `start_operations_run(request)` | `POST /v1/agent/runs` | Refunds pause at `PENDING_APPROVAL` |
| `get_operations_run(run_id)` | `GET /v1/agent/runs/{id}` | Tenant-scoped; foreign IDs → error |

## 3. Run

```bash
# 1. Start the BFF (see poc-01 README) and mint a field_agent token
export FIELD_OPS_BFF_URL=http://localhost:8000
export FIELD_OPS_BFF_TOKEN=$(cd ../poc-01-field-ops-ai-bff && uv run python -m field_ops_bff.devtoken \
    --sub mcp-agent --tenant tenant-alpha --role field_agent)

# 2a. stdio (Claude Desktop / Claude Code)
uv run field-ops-mcp
# 2b. streamable HTTP
uv run field-ops-mcp --transport streamable-http
```

Claude Code: `claude mcp add field-ops -e FIELD_OPS_BFF_TOKEN=$FIELD_OPS_BFF_TOKEN -- uv --directory $(pwd) run field-ops-mcp`

## 4. Tests

`uv run pytest -v` runs 6 tests that go end to end in-process: **MCP client → MCP server → the real BFF app → mocked LLM**. They cover the tool list (no approval tools), grounded search, server-side PII masking, a refund run pausing for a human, BFF errors surfacing as tool errors, and refusal of a supervisor token.

## 5. Limitations

- Single static token per server process. A multi-user deployment would use MCP's OAuth flow and pass each user's own token to the BFF (token exchange) instead of a shared service identity.
- The startup role check decodes the JWT **without** verifying it. It is a misconfiguration guard, not a security boundary; the BFF still verifies every request.
