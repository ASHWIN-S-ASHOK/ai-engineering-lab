"""End-to-end FastAPI ASGITransport tests covering summarize, RAG, and HITL endpoints."""

import json

import httpx

from field_ops_bff.app import create_app
from field_ops_bff.config import AppSettings
from field_ops_bff.models import ChunkRecord
from field_ops_bff.storage import SqliteBffStore


def _mock_gemini_transport() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        body = json.loads(request.content.decode("utf-8"))

        if ":embedContent" in url:
            return httpx.Response(200, json={"embedding": {"values": [1.0, 0.0]}})

        contents = body["contents"]
        # HITL Agent workflow: step 1 -> lookup, step 2 -> refund, step 3 -> final text
        if "tools" in body:
            if len(contents) == 1:
                return _gem_fc("lookup_shipment_status", {"tracking_id": "SHP-1042"})
            if len(contents) == 3:
                return _gem_fc(
                    "issue_customer_refund",
                    {
                        "tracking_id": "SHP-1042",
                        "amount_usd": 30.0,
                        "reason": "18h SLA delay",
                    },
                )
            return _gem_text("Refund REF-0001 approved and executed for $30.0.")

        user_text = contents[0]["parts"][0]["text"]
        if "Context:" in user_text:
            if "ret#0" in user_text:
                rag_json = json.dumps(
                    {
                        "answer": "Damaged parcels qualify for refund within 14 days.",
                        "abstained": False,
                        "citations": [
                            {"chunk_id": "ret#0", "quote": "refund within 14 days"}
                        ],
                    }
                )
            else:
                rag_json = json.dumps(
                    {
                        "answer": "Insufficient evidence in retrieved context.",
                        "abstained": True,
                        "citations": [],
                    }
                )
            return _gem_text(rag_json)

        # Summarize fallback call: verify PII was masked before reaching model!
        assert "secret@example.com" not in user_text
        return _gem_text("SHP-1042 delayed 18h at BLR-01; contact masked.")

    return httpx.MockTransport(handler)


def _gem_text(text: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}],
            "usageMetadata": {"promptTokenCount": 40, "candidatesTokenCount": 12},
        },
    )


def _gem_fc(name: str, args: dict[str, object]) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [
                {
                    "content": {"parts": [{"functionCall": {"name": name, "args": args}}]},
                    "finishReason": "STOP",
                }
            ],
            "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 15},
        },
    )


def _test_app() -> tuple[object, SqliteBffStore]:
    store = SqliteBffStore(":memory:", rrf_k=60)
    store.add_chunks(
        [
            ChunkRecord(
                chunk_id="ret#0",
                tenant_id="tenant-alpha",
                doc_id="policy-returns",
                title="Returns",
                text="Damaged parcels qualify for refund within 14 days of delivery.",
            )
        ],
        [[1.0, 0.0]],
    )
    settings = AppSettings(_env_file=None, gemini_api_key="gem-key")
    app = create_app(
        settings=settings,
        store=store,
        mock_transport=_mock_gemini_transport(),
    )
    return app, store


async def test_health_and_summarize_redacts_pii_and_echoes_correlation_id() -> None:
    app, store = _test_app()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),  # type: ignore[arg-type]
            base_url="http://bff.test",
        ) as client:
            health = await client.get("/health")
            assert health.status_code == 200
            assert health.json()["status"] == "ok"

            resp = await client.post(
                "/v1/summarize",
                headers={"X-Correlation-ID": "android-cid-99"},
                json={"note_text": "SHP-1042 delayed; notify secret@example.com"},
            )
            assert resp.status_code == 200
            assert resp.headers["X-Correlation-ID"] == "android-cid-99"
            data = resp.json()
            assert data["pii_redacted"] is True
            assert data["correlation_id"] == "android-cid-99"
    finally:
        store.close()


async def test_rag_query_respects_tenant_isolation_and_verifies_citations() -> None:
    app, store = _test_app()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),  # type: ignore[arg-type]
            base_url="http://bff.test",
        ) as client:
            alpha = await client.post(
                "/v1/rag/query",
                json={"query": "damaged parcel refund", "tenant_id": "tenant-alpha"},
            )
            assert alpha.status_code == 200
            assert alpha.json()["abstained"] is False
            assert alpha.json()["citations"][0]["chunk_id"] == "ret#0"

            beta = await client.post(
                "/v1/rag/query",
                json={"query": "damaged parcel refund", "tenant_id": "tenant-beta"},
            )
            assert beta.status_code == 200
            assert beta.json()["abstained"] is True
            assert beta.json()["citations"] == []
    finally:
        store.close()


async def test_hitl_agent_pause_pending_list_and_resume_lifecycle() -> None:
    app, store = _test_app()
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),  # type: ignore[arg-type]
            base_url="http://bff.test",
        ) as client:
            started = await client.post(
                "/v1/agent/runs",
                json={"query": "Check SHP-1042 and issue $30 SLA refund.", "tenant_id": "ops-1"},
            )
            assert started.status_code == 200
            run_data = started.json()
            assert run_data["status"] == "PENDING_APPROVAL"
            action_id = run_data["pending_approval"]["action_id"]
            run_id = run_data["run_id"]

            pending_list = await client.get("/v1/agent/approvals/pending?tenant_id=ops-1")
            assert pending_list.status_code == 200
            assert len(pending_list.json()) == 1
            assert pending_list.json()[0]["action_id"] == action_id

            bad_resume = await client.post(
                f"/v1/agent/runs/{run_id}/resume",
                json={
                    "action_id": "wrong-id",
                    "approved": True,
                    "reviewer": "ashwin.ops",
                    "reason": "Bad id",
                },
            )
            assert bad_resume.status_code == 409

            resumed = await client.post(
                f"/v1/agent/runs/{run_id}/resume",
                json={
                    "action_id": action_id,
                    "approved": True,
                    "reviewer": "ashwin.ops",
                    "reason": "Verified 18h delay",
                },
            )
            assert resumed.status_code == 200
            done = resumed.json()
            assert done["status"] == "COMPLETED"
            assert "REF-0001" in done["final_answer"]
    finally:
        store.close()
