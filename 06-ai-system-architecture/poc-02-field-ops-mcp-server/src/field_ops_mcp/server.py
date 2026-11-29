"""MCP server that lets AI clients (Claude Desktop, Claude Code, IDE agents) use the Field Ops BFF.

Security model (see README):

* The MCP server is a *client* of the BFF, never a bypass. Every tool call goes through the
  BFF's auth, tenant scoping, PII redaction and citation verification.
* It authenticates with a **field_agent** token and refuses to start with a supervisor
  token. Tools that approve or reject refunds are **deliberately not exposed**: an AI agent
  must never be able to clear its own human-in-the-loop gate.
* BFF errors are mapped to ``ToolError`` with the BFF's sanitized message, so upstream
  provider details never reach the model.
"""

import argparse
import base64
import json
from typing import Any

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

INSTRUCTIONS = """\
Tools for a logistics field-operations tenant.
- search_policies: grounded answers with verbatim citations from the tenant's policy corpus.
  If `abstained` is true, say the policy corpus has no answer; do not guess.
- summarize_field_note: one-line summary of a rider/driver note (PII is masked server-side).
- start_operations_run: ask the operations agent to investigate or act on a shipment.
  Mutating actions such as refunds pause at PENDING_APPROVAL for a human supervisor.
  You cannot approve them; tell the user a supervisor must review it in the Ops app.
- get_operations_run: check the status of a run you started.
"""


class McpSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="FIELD_OPS_", extra="ignore")

    bff_url: str = "http://localhost:8000"
    bff_token: SecretStr | None = None
    timeout_seconds: float = 30.0


def _unverified_claims(token: str) -> dict[str, Any]:
    """Read JWT claims *without* verifying (the BFF verifies). Used only for a startup guard."""
    try:
        payload = token.split(".")[1]
        padded = payload + "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(padded))
    except (IndexError, ValueError) as exc:
        raise ValueError("FIELD_OPS_BFF_TOKEN is not a JWT.") from exc


def assert_least_privilege(token: str) -> None:
    """Refuse supervisor-capable tokens: this process must not be able to approve actions."""
    roles = _unverified_claims(token).get("roles", [])
    if "supervisor" in roles:
        raise ValueError(
            "Refusing to start: the MCP server's token carries the 'supervisor' role. "
            "Issue a field_agent-only token so AI clients cannot approve their own actions."
        )


async def _call(client: httpx.AsyncClient, method: str, path: str, **kw: Any) -> dict[str, Any]:
    resp = await client.request(method, path, **kw)
    if resp.status_code >= 400:
        try:
            detail = resp.json().get("detail", resp.text)
        except ValueError:
            detail = resp.text
        raise ToolError(f"Field Ops BFF returned {resp.status_code}: {detail}")
    return resp.json()


def build_server(bff: httpx.AsyncClient) -> MCPServer:
    """Create the MCP server bound to an authenticated BFF client."""
    server = MCPServer(name="field-ops", instructions=INSTRUCTIONS)
    read_only = ToolAnnotations(read_only_hint=True, open_world_hint=False)

    @server.tool(annotations=read_only)
    async def search_policies(query: str, top_k: int = 3) -> dict[str, Any]:
        """Answer a question from the tenant's policy corpus with verified citations.

        Args:
            query: Natural-language question or an identifier such as SKU-4812-X.
            top_k: Number of chunks to retrieve (1-10).
        """
        data = await _call(bff, "POST", "/v1/rag/query", json={"query": query, "top_k": top_k})
        return {k: data[k] for k in ("answer", "abstained", "citations", "retrieval_mode")}

    @server.tool(annotations=read_only)
    async def summarize_field_note(note: str) -> dict[str, Any]:
        """Summarize a field note into one action sentence. PII is redacted by the BFF.

        Args:
            note: Raw rider/driver note text (max 4000 chars).
        """
        data = await _call(bff, "POST", "/v1/summarize", json={"note_text": note})
        return {k: data[k] for k in ("summary", "pii_redacted", "pii_categories")}

    @server.tool(
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,  # side effects only happen after human approval
            idempotent_hint=False,
            open_world_hint=False,
        )
    )
    async def start_operations_run(request: str) -> dict[str, Any]:
        """Start a bounded operations-agent run (lookups, refund requests).

        Refunds never execute directly: the run pauses at PENDING_APPROVAL until a human
        supervisor decides in the Ops app.

        Args:
            request: What to investigate or do, e.g. "Check SHP-1042 and request a $30 refund".
        """
        data = await _call(bff, "POST", "/v1/agent/runs", json={"query": request})
        return _run_view(data)

    @server.tool(annotations=read_only)
    async def get_operations_run(run_id: str) -> dict[str, Any]:
        """Get the current status of an operations run.

        Args:
            run_id: The run_id returned by start_operations_run.
        """
        data = await _call(bff, "GET", f"/v1/agent/runs/{run_id}")
        return _run_view(data)

    return server


def _run_view(data: dict[str, Any]) -> dict[str, Any]:
    view: dict[str, Any] = {
        "run_id": data["run_id"],
        "status": data["status"],
        "final_answer": data.get("final_answer"),
    }
    pending = data.get("pending_approval")
    if pending:
        view["awaiting_human_approval"] = {
            "summary": pending["summary"],
            "tool": pending["tool_call"]["name"],
            "note": "A supervisor must approve this in the Ops app. AI clients cannot approve.",
        }
    return view


def main() -> None:
    parser = argparse.ArgumentParser(description="Field Ops MCP server.")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    args = parser.parse_args()

    settings = McpSettings()
    if settings.bff_token is None:
        raise SystemExit("Set FIELD_OPS_BFF_TOKEN to a field_agent token for the BFF.")
    token = settings.bff_token.get_secret_value()
    assert_least_privilege(token)

    bff = httpx.AsyncClient(
        base_url=settings.bff_url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=settings.timeout_seconds,
    )
    build_server(bff).run(args.transport)


if __name__ == "__main__":
    main()
