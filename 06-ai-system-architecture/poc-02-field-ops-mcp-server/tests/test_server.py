"""MCP server end-to-end: MCP client -> MCP server -> real BFF app (in-process) -> mocked LLM."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from field_ops_bff.app import create_app
from field_ops_bff.auth import mint_token
from field_ops_bff.config import AppSettings
from field_ops_bff.models import ChunkRecord
from field_ops_bff.storage import SqliteBffStore
from mcp import Client

from field_ops_mcp.server import assert_least_privilege, build_server

SECRET = "test-only-hs256-secret-0123456789abcdef"
SETTINGS = AppSettings(_env_file=None, gemini_api_key="gem-key", auth_jwt_secret=SECRET)


def _gem(parts: list[dict[str, Any]]) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [{"content": {"parts": parts}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5},
        },
    )


def _mock_llm() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        import json

        url = str(request.url)
        body = json.loads(request.content)
        if ":embedContent" in url:
            return httpx.Response(200, json={"embedding": {"values": [1.0, 0.0]}})
        if "tools" in body:
            if len(body["contents"]) == 1:
                return _gem([{"functionCall": {"name": "lookup_shipment_status",
                                               "args": {"tracking_id": "SHP-1042"}}}])
            return _gem([{"functionCall": {"name": "issue_customer_refund",
                                           "args": {"tracking_id": "SHP-1042",
                                                    "amount_usd": 30.0,
                                                    "reason": "SLA delay"}}}])
        text = body["contents"][0]["parts"][0]["text"]
        if "Context:" in text:
            return _gem([{"text": json.dumps({
                "answer": "Refund within 14 days.",
                "abstained": False,
                "citations": [{"chunk_id": "ret#0", "quote": "refund within 14 days"}],
            })}])
        return _gem([{"text": "SHP-1042 delayed; customer contact masked."}])

    return httpx.MockTransport(handler)


@asynccontextmanager
async def connected() -> AsyncIterator[Client]:
    """MCP client wired to the real BFF in-process.

    A context manager rather than an async fixture: the MCP client's anyio task group must
    be entered and exited in the same task, which pytest-asyncio fixtures don't guarantee.
    """
    store = SqliteBffStore(":memory:")
    store.add_chunks(
        [ChunkRecord(chunk_id="ret#0", tenant_id="tenant-alpha", doc_id="returns",
                     text="Damaged parcels qualify for refund within 14 days of delivery.")],
        [[1.0, 0.0]],
    )
    app = create_app(settings=SETTINGS, store=store, mock_transport=_mock_llm())
    token = mint_token(SETTINGS, subject="mcp-agent", tenant_id="tenant-alpha",
                       roles=["field_agent"])
    bff = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://bff.test",
        headers={"Authorization": f"Bearer {token}"},
    )
    try:
        async with Client(build_server(bff)) as client:
            yield client
    finally:
        await bff.aclose()
        store.close()


async def test_exposes_only_non_approval_tools() -> None:
    async with connected() as mcp_client:
        names = {t.name for t in (await mcp_client.list_tools()).tools}
        assert names == {
            "search_policies",
            "summarize_field_note",
            "start_operations_run",
            "get_operations_run",
        }
        assert not any("approv" in n or "resume" in n for n in names)


async def test_search_policies_returns_grounded_citations() -> None:
    async with connected() as mcp_client:
        result = await mcp_client.call_tool("search_policies", {"query": "damaged parcel refund"})
        assert not result.is_error
        data = result.structured_content
        assert data["abstained"] is False
        assert data["citations"][0]["chunk_id"] == "ret#0"


async def test_summarize_masks_pii_server_side() -> None:
    async with connected() as mcp_client:
        result = await mcp_client.call_tool(
            "summarize_field_note", {"note": "Call customer at +91 98765 43210 about SHP-1042"}
        )
        assert result.structured_content["pii_categories"] == {"PHONE": 1}


async def test_refund_run_pauses_for_human() -> None:
    async with connected() as mcp_client:
        started = await mcp_client.call_tool(
            "start_operations_run", {"request": "Check SHP-1042 and refund $30"}
        )
        view = started.structured_content
        assert view["status"] == "PENDING_APPROVAL"
        assert view["awaiting_human_approval"]["tool"] == "issue_customer_refund"

        status = await mcp_client.call_tool("get_operations_run", {"run_id": view["run_id"]})
        assert status.structured_content["status"] == "PENDING_APPROVAL"


async def test_bff_errors_surface_as_tool_errors() -> None:
    async with connected() as mcp_client:
        result = await mcp_client.call_tool("get_operations_run", {"run_id": "run-doesnotexist"})
        assert result.is_error
        assert "404" in result.content[0].text


def test_supervisor_token_is_refused() -> None:
    sup = mint_token(SETTINGS, subject="x", tenant_id="t", roles=["supervisor"])
    with pytest.raises(ValueError, match="supervisor"):
        assert_least_privilege(sup)
    assert_least_privilege(mint_token(SETTINGS, subject="x", tenant_id="t", roles=["field_agent"]))
