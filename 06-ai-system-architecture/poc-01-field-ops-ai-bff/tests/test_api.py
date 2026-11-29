"""End-to-end FastAPI ASGITransport tests covering summarize, RAG, and HITL endpoints."""

import json

import httpx
import pytest

from field_ops_bff.app import create_app
from field_ops_bff.auth import mint_token
from field_ops_bff.config import AppSettings
from field_ops_bff.models import ApiError, ChunkRecord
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
        assert "ravi.k@okaxis" not in user_text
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


TEST_SECRET = "test-only-hs256-secret-0123456789abcdef"
SETTINGS = AppSettings(_env_file=None, gemini_api_key="gem-key", auth_jwt_secret=TEST_SECRET)


def auth(subject: str, tenant: str, *roles: str) -> dict[str, str]:
    token = mint_token(SETTINGS, subject=subject, tenant_id=tenant, roles=roles)  # type: ignore[arg-type]
    return {"Authorization": f"Bearer {token}"}


AGENT_ALPHA = auth("ravi", "tenant-alpha", "field_agent")
AGENT_BETA = auth("anu", "tenant-beta", "field_agent")
SUPERVISOR_ALPHA = auth("meera", "tenant-alpha", "supervisor")
SUPERVISOR_BETA = auth("joseph", "tenant-beta", "supervisor")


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
    app = create_app(
        settings=SETTINGS,
        store=store,
        mock_transport=_mock_gemini_transport(),
    )
    return app, store


def _client(app: object) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),  # type: ignore[arg-type]
        base_url="http://bff.test",
    )


async def test_health_and_summarize_redacts_pii_and_echoes_correlation_id() -> None:
    app, store = _test_app()
    try:
        async with _client(app) as client:
            health = await client.get("/health")
            assert health.status_code == 200
            assert health.json()["status"] == "ok"

            resp = await client.post(
                "/v1/summarize",
                headers={"X-Correlation-ID": "android-cid-99", **AGENT_ALPHA},
                json={"note_text": "SHP-1042 late; notify secret@example.com, UPI ravi.k@okaxis"},
            )
            assert resp.status_code == 200
            assert resp.headers["X-Correlation-ID"] == "android-cid-99"
            data = resp.json()
            assert data["pii_redacted"] is True
            assert data["pii_categories"] == {"EMAIL": 1, "UPI": 1}
            assert data["correlation_id"] == "android-cid-99"
    finally:
        store.close()


async def test_rag_tenant_comes_from_token_not_body() -> None:
    app, store = _test_app()
    try:
        async with _client(app) as client:
            alpha = await client.post(
                "/v1/rag/query", headers=AGENT_ALPHA, json={"query": "damaged parcel refund"}
            )
            assert alpha.status_code == 200
            assert alpha.json()["tenant_id"] == "tenant-alpha"
            assert alpha.json()["abstained"] is False
            assert alpha.json()["citations"][0]["chunk_id"] == "ret#0"

            beta = await client.post(
                "/v1/rag/query", headers=AGENT_BETA, json={"query": "damaged parcel refund"}
            )
            assert beta.status_code == 200
            assert beta.json()["abstained"] is True
            assert beta.json()["citations"] == []

            # A beta user trying to smuggle tenant_id in the body is rejected outright.
            smuggle = await client.post(
                "/v1/rag/query",
                headers=AGENT_BETA,
                json={"query": "damaged parcel refund", "tenant_id": "tenant-alpha"},
            )
            assert smuggle.status_code == 422
    finally:
        store.close()


async def _start_pending_run(client: httpx.AsyncClient) -> tuple[str, str]:
    started = await client.post(
        "/v1/agent/runs",
        headers=AGENT_ALPHA,
        json={"query": "Check SHP-1042 and issue $30 SLA refund."},
    )
    assert started.status_code == 200
    data = started.json()
    assert data["status"] == "PENDING_APPROVAL"
    assert data["initiated_by"] == "ravi"
    return data["run_id"], data["pending_approval"]["action_id"]


async def test_hitl_agent_pause_pending_list_and_resume_lifecycle() -> None:
    app, store = _test_app()
    try:
        async with _client(app) as client:
            run_id, action_id = await _start_pending_run(client)

            pending_list = await client.get("/v1/agent/approvals/pending", headers=SUPERVISOR_ALPHA)
            assert pending_list.status_code == 200
            assert [p["action_id"] for p in pending_list.json()] == [action_id]

            bad_resume = await client.post(
                f"/v1/agent/runs/{run_id}/resume",
                headers=SUPERVISOR_ALPHA,
                json={"action_id": "wrong-id", "approved": True, "reason": "Bad id"},
            )
            assert bad_resume.status_code == 409

            resumed = await client.post(
                f"/v1/agent/runs/{run_id}/resume",
                headers=SUPERVISOR_ALPHA,
                json={"action_id": action_id, "approved": True, "reason": "Verified 18h delay"},
            )
            assert resumed.status_code == 200
            done = resumed.json()
            assert done["status"] == "COMPLETED"
            assert "REF-0001" in done["final_answer"]
            approval = next(e for e in done["audit_log"] if e["event"] == "approval_granted")
            assert approval["detail"]["reviewer"] == "meera"
            assert approval["detail"]["reviewer_roles"] == ["supervisor"]
    finally:
        store.close()


async def test_field_agent_cannot_approve_or_list_approvals() -> None:
    app, store = _test_app()
    try:
        async with _client(app) as client:
            run_id, action_id = await _start_pending_run(client)
            body = {"action_id": action_id, "approved": True, "reason": "self-serve"}

            resume = await client.post(
                f"/v1/agent/runs/{run_id}/resume", headers=AGENT_ALPHA, json=body
            )
            assert resume.status_code == 403
            listing = await client.get("/v1/agent/approvals/pending", headers=AGENT_ALPHA)
            assert listing.status_code == 403
    finally:
        store.close()


async def test_supervisor_cannot_approve_own_run() -> None:
    app, store = _test_app()
    dual = auth("ravi", "tenant-alpha", "field_agent", "supervisor")
    try:
        async with _client(app) as client:
            started = await client.post(
                "/v1/agent/runs", headers=dual, json={"query": "Refund SHP-1042 $30."}
            )
            run = started.json()
            resume = await client.post(
                f"/v1/agent/runs/{run['run_id']}/resume",
                headers=dual,
                json={
                    "action_id": run["pending_approval"]["action_id"],
                    "approved": True,
                    "reason": "mine",
                },
            )
            assert resume.status_code == 403
            assert "Separation of duties" in resume.json()["detail"]
    finally:
        store.close()


async def test_cross_tenant_supervisor_sees_nothing_and_gets_404() -> None:
    app, store = _test_app()
    try:
        async with _client(app) as client:
            run_id, action_id = await _start_pending_run(client)

            listing = await client.get("/v1/agent/approvals/pending", headers=SUPERVISOR_BETA)
            assert listing.status_code == 200
            assert listing.json() == []

            read = await client.get(f"/v1/agent/runs/{run_id}", headers=SUPERVISOR_BETA)
            assert read.status_code == 404

            resume = await client.post(
                f"/v1/agent/runs/{run_id}/resume",
                headers=SUPERVISOR_BETA,
                json={"action_id": action_id, "approved": True, "reason": "cross-tenant"},
            )
            assert resume.status_code == 404
            # Run is still pending for its real tenant.
            still = await client.get(f"/v1/agent/runs/{run_id}", headers=SUPERVISOR_ALPHA)
            assert still.json()["status"] == "PENDING_APPROVAL"
    finally:
        store.close()


async def test_requests_without_valid_token_are_rejected() -> None:
    app, store = _test_app()
    forged = mint_token(
        AppSettings(_env_file=None, auth_jwt_secret="attacker-secret-attacker-secret-xx"),
        subject="eve",
        tenant_id="tenant-alpha",
        roles=["supervisor"],
    )
    expired = mint_token(
        SETTINGS,
        subject="ravi",
        tenant_id="tenant-alpha",
        roles=["field_agent"],
        ttl_seconds=60,
        now=1_000_000,
    )
    # "alg": "none" token with a valid-looking payload.
    unsigned = (
        "eyJhbGciOiJub25lIiwidHlwIjoiSldUIn0."
        "eyJzdWIiOiJldmUiLCJ0ZW5hbnRfaWQiOiJ0ZW5hbnQtYWxwaGEiLCJyb2xlcyI6WyJzdXBlcnZpc29yIl19."
    )
    try:
        async with _client(app) as client:
            body = {"query": "damaged parcel refund"}
            assert (await client.post("/v1/rag/query", json=body)).status_code == 401
            for token in (forged, expired, unsigned, "not-a-jwt"):
                resp = await client.post(
                    "/v1/rag/query", headers={"Authorization": f"Bearer {token}"}, json=body
                )
                assert resp.status_code == 401, token
    finally:
        store.close()


def test_app_refuses_to_start_without_auth_secret() -> None:
    with pytest.raises(ApiError, match="AUTH_JWT_SECRET"):
        create_app(settings=AppSettings(_env_file=None, gemini_api_key="k"))
