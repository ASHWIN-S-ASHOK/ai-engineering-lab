"""OpenTelemetry tracing for the BFF, following the GenAI semantic conventions.

Span tree per request (the server span comes from FastAPI's built-in instrumentation;
the BFF annotates it with correlation id, tenant and subject):

    POST /v1/rag/query                     (server; bff.correlation_id, bff.tenant_id, enduser.id)
      └─ fastapi.endpoint
           ├─ embeddings gemini-embedding-001   (gen_ai.operation.name=embeddings)
           └─ chat gemini-3.5-flash             (gen_ai.usage.input_tokens / output_tokens)

Exporters: ``none`` (default: spans are created but not shipped), ``console`` for local
debugging, or ``otlp`` (HTTP/protobuf to ``OTEL_EXPORTER_OTLP_ENDPOINT``, e.g. a Jaeger,
Grafana Tempo, Honeycomb or Langfuse OTLP collector).

Prompt and completion *content* is deliberately never recorded: spans carry token counts,
model IDs and latency only, so traces can't become a PII side channel (LLM02:2026).
"""

import logging
from collections.abc import Awaitable, Callable
from typing import Any, Literal, Protocol

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SpanExporter,
)
from opentelemetry.trace import SpanKind, Status, StatusCode

from field_ops_bff.models import PreparedHttpRequest, ProviderRuntimeConfig, TokenUsage

logger = logging.getLogger(__name__)

ExporterKind = Literal["none", "console", "otlp"]
TRACER_NAME = "field_ops_bff"


def configure_tracing(
    *, exporter: ExporterKind, service_name: str, span_exporter: SpanExporter | None = None
) -> None:
    """Install a global TracerProvider once. Tests pass an in-memory ``span_exporter``."""
    current = trace.get_tracer_provider()
    if isinstance(current, TracerProvider):
        if span_exporter is not None:
            current.add_span_processor(_processor_for(span_exporter))
        return

    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    chosen: SpanExporter | None = span_exporter
    if chosen is None and exporter == "console":
        chosen = ConsoleSpanExporter()
    elif chosen is None and exporter == "otlp":
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

        chosen = OTLPSpanExporter()
    if chosen is not None:
        provider.add_span_processor(_processor_for(chosen))
    trace.set_tracer_provider(provider)


def _processor_for(exporter: SpanExporter) -> Any:
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor

    # Console/in-memory: synchronous so output is ordered; OTLP: batched.
    if type(exporter).__name__ == "OTLPSpanExporter":
        return BatchSpanProcessor(exporter)
    return SimpleSpanProcessor(exporter)


def tracer() -> trace.Tracer:
    return trace.get_tracer(TRACER_NAME)


class _ChatAdapter(Protocol):
    def parse_response(self, payload: dict[str, Any]) -> tuple[str, Any, TokenUsage]: ...


class _Transport(Protocol):
    async def post_json(self, prepared: Any) -> tuple[dict[str, Any], float, int]: ...


async def traced_chat(
    transport: _Transport,
    adapter: _ChatAdapter,
    prepared: PreparedHttpRequest,
    *,
    runtime: ProviderRuntimeConfig,
    operation: str,
) -> tuple[str, Any, TokenUsage]:
    """POST a chat request inside a ``chat {model}`` client span and record token usage."""
    with tracer().start_as_current_span(
        f"chat {runtime.model}",
        kind=SpanKind.CLIENT,
        attributes={
            "gen_ai.operation.name": "chat",
            "gen_ai.system": runtime.provider,
            "gen_ai.request.model": runtime.model,
            "bff.use_case": operation,
        },
    ) as span:
        try:
            payload, latency_ms, attempts = await transport.post_json(prepared)
            text, extra, usage = adapter.parse_response(payload)
        except Exception as exc:
            span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            span.record_exception(exc)
            raise
        span.set_attributes(
            {
                "gen_ai.usage.input_tokens": usage.input_tokens,
                "gen_ai.usage.output_tokens": usage.output_tokens,
                "bff.upstream.latency_ms": latency_ms,
                "bff.upstream.attempts": attempts,
            }
        )
        return text, extra, usage


async def traced_embeddings(
    call: Callable[[], Awaitable[list[list[float]]]],
    *,
    runtime: ProviderRuntimeConfig,
    batch_size: int,
) -> list[list[float]]:
    """Run an embedding call inside an ``embeddings {model}`` client span."""
    with tracer().start_as_current_span(
        f"embeddings {runtime.model}",
        kind=SpanKind.CLIENT,
        attributes={
            "gen_ai.operation.name": "embeddings",
            "gen_ai.system": runtime.provider,
            "gen_ai.request.model": runtime.model,
            "bff.embeddings.batch_size": batch_size,
        },
    ) as span:
        try:
            return await call()
        except Exception as exc:
            span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
            span.record_exception(exc)
            raise


def annotate_principal(span: trace.Span, *, subject: str, tenant_id: str) -> None:
    """Attach caller identity to the request's server span (IDs only, never PII)."""
    span.set_attribute("enduser.id", subject)
    span.set_attribute("bff.tenant_id", tenant_id)
