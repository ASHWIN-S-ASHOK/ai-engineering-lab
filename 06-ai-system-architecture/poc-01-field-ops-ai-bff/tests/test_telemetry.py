"""Spans follow GenAI semconv, carry token usage and tenant, and never carry prompt text."""

from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from field_ops_bff.telemetry import configure_tracing
from tests.test_api import AGENT_ALPHA, _client, _test_app

_EXPORTER = InMemorySpanExporter()
configure_tracing(exporter="none", service_name="test", span_exporter=_EXPORTER)


async def test_rag_request_emits_server_embedding_and_chat_spans() -> None:
    _EXPORTER.clear()
    app, store = _test_app()
    try:
        async with _client(app) as client:
            resp = await client.post(
                "/v1/rag/query",
                headers={"X-Correlation-ID": "trace-me-1", **AGENT_ALPHA},
                json={"query": "damaged parcel refund"},
            )
            assert resp.status_code == 200
    finally:
        store.close()

    finished = _EXPORTER.get_finished_spans()
    spans = {s.name: s for s in finished}
    server = next(s for s in finished if (s.attributes or {}).get("bff.correlation_id"))
    chat = next(s for n, s in spans.items() if n.startswith("chat "))
    embed = next(s for n, s in spans.items() if n.startswith("embeddings "))

    assert server.attributes["bff.correlation_id"] == "trace-me-1"
    assert server.attributes["bff.tenant_id"] == "tenant-alpha"
    assert server.attributes["enduser.id"] == "ravi"
    assert chat.attributes["gen_ai.system"] == "gemini"
    assert chat.attributes["gen_ai.usage.input_tokens"] == 40
    assert chat.attributes["gen_ai.usage.output_tokens"] == 12
    assert chat.context.trace_id == server.context.trace_id
    assert embed.context.trace_id == server.context.trace_id
    by_id = {s.context.span_id: s for s in finished}

    def ancestors(span):  # type: ignore[no-untyped-def]
        while span.parent is not None and span.parent.span_id in by_id:
            span = by_id[span.parent.span_id]
            yield span

    assert server in list(ancestors(chat))

    for span in spans.values():
        for value in (span.attributes or {}).values():
            assert "damaged parcel" not in str(value), "prompt content leaked into a span"
