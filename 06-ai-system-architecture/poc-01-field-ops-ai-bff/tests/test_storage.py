"""Unit tests for tenant-scoped RAG storage and persisted AgentRunState."""

from field_ops_bff.models import (
    AgentRunState,
    ChunkRecord,
    PendingApproval,
    ToolCallRequest,
    UserTurn,
)
from field_ops_bff.storage import SqliteBffStore


def test_search_chunks_enforces_strict_tenant_isolation() -> None:
    store = SqliteBffStore(":memory:")
    try:
        store.add_chunks(
            [
                ChunkRecord(
                    chunk_id="t1#0",
                    tenant_id="tenant-alpha",
                    doc_id="doc-a",
                    title="Alpha Policy",
                    text="Alpha tenant damaged parcel refund SLA 14 days SKU-4812-X.",
                ),
                ChunkRecord(
                    chunk_id="t2#0",
                    tenant_id="tenant-beta",
                    doc_id="doc-b",
                    title="Beta Secret",
                    text="Beta confidential discount rule 99 percent SKU-4812-X.",
                ),
            ],
            [[1.0, 0.0], [1.0, 0.0]],
        )

        alpha_hits = store.search_chunks(
            tenant_id="tenant-alpha",
            query_text="SKU-4812-X",
            query_vector=[1.0, 0.0],
            top_k=5,
            mode="hybrid",
        )
        assert [h.chunk.tenant_id for h in alpha_hits] == ["tenant-alpha"]
        assert alpha_hits[0].chunk.chunk_id == "t1#0"
    finally:
        store.close()


def test_agent_run_persistence_and_pending_filter() -> None:
    store = SqliteBffStore(":memory:")
    try:
        run = AgentRunState(
            run_id="run-1",
            tenant_id="tenant-alpha",
            provider="gemini",
            model="gemini-3.5-flash",
            status="PENDING_APPROVAL",
            step_count=1,
            max_steps=5,
            system_prompt="Sys",
            turns=[UserTurn(text="Check SHP-1042")],
            pending_approval=PendingApproval(
                action_id="act-1",
                tool_call=ToolCallRequest(
                    call_id="c1",
                    name="issue_customer_refund",
                    arguments={"tracking_id": "SHP-1042", "amount_usd": 30.0, "reason": "Delay"},
                ),
                summary="Approve refund?",
            ),
        )
        store.save_run(run)
        loaded = store.get_run("run-1")
        assert loaded is not None
        assert loaded.pending_approval is not None
        assert loaded.pending_approval.action_id == "act-1"
        assert len(store.list_pending_runs(tenant_id="tenant-alpha")) == 1
        assert len(store.list_pending_runs(tenant_id="tenant-beta")) == 0
    finally:
        store.close()


def test_matrix_cache_invalidates_on_write_and_never_crosses_tenants() -> None:
    store = SqliteBffStore(":memory:", candidate_depth=2)
    try:
        store.add_chunks(
            [ChunkRecord(chunk_id="a1", tenant_id="alpha", doc_id="d1", text="cold chain liners")],
            [[1.0, 0.0]],
        )
        first = store.search_chunks(
            tenant_id="alpha", query_text="cold", query_vector=[1.0, 0.0], mode="dense"
        )
        assert [h.chunk.chunk_id for h in first] == ["a1"]

        # Write after the cache was built: new chunk must be visible immediately.
        store.add_chunks(
            [
                ChunkRecord(chunk_id="a2", tenant_id="alpha", doc_id="d2", text="battery packs"),
                ChunkRecord(chunk_id="b1", tenant_id="beta", doc_id="d3", text="battery packs"),
            ],
            [[0.0, 1.0], [0.0, 1.0]],
        )
        hits = store.search_chunks(
            tenant_id="alpha", query_text="battery", query_vector=[0.0, 1.0], top_k=5
        )
        ids = [h.chunk.chunk_id for h in hits]
        assert ids[0] == "a2"
        assert "b1" not in ids
        assert all(h.chunk.tenant_id == "alpha" for h in hits)
    finally:
        store.close()
