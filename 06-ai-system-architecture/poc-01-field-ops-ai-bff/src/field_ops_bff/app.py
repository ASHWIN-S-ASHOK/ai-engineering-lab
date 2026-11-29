"""FastAPI application factory exposing Mobile AI BFF endpoints."""

import logging
import time
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from opentelemetry import trace
from opentelemetry.trace import SpanKind

from field_ops_bff.auth import AnyPrincipal, FieldAgent, Supervisor
from field_ops_bff.config import AppSettings
from field_ops_bff.models import (
    AgentResumeRequest,
    AgentRunCreateRequest,
    AgentRunResponse,
    AgentRunState,
    ApiError,
    ConflictError,
    ForbiddenError,
    GroundingError,
    NotFoundError,
    PendingApproval,
    RagQueryRequest,
    RagQueryResponse,
    SummarizeRequest,
    SummarizeResponse,
)
from field_ops_bff.security import normalize_correlation_id
from field_ops_bff.services import GroundedRagService, HitlAgentService, SummarizeService
from field_ops_bff.storage import SqliteBffStore
from field_ops_bff.telemetry import configure_tracing, tracer
from field_ops_bff.transport import ResilientHttpTransport

logger = logging.getLogger(__name__)


def _to_run_response(state: AgentRunState, *, correlation_id: str) -> AgentRunResponse:
    return AgentRunResponse(
        run_id=state.run_id,
        tenant_id=state.tenant_id,
        initiated_by=state.initiated_by,
        status=state.status,
        step_count=state.step_count,
        pending_approval=state.pending_approval,
        final_answer=state.final_answer,
        audit_log=state.audit_log,
        total_usage=state.total_usage,
        correlation_id=correlation_id,
    )


def create_app(
    *,
    settings: AppSettings | None = None,
    store: SqliteBffStore | None = None,
    mock_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """Create a configured FastAPI Mobile-to-AI BFF application."""
    cfg = settings or AppSettings()
    cfg.require_auth_secret()  # fail closed at startup, not on the first request
    configure_tracing(
        exporter=cfg.otel_traces_exporter,  # type: ignore[arg-type]
        service_name=cfg.otel_service_name,
    )
    bff_store = store or SqliteBffStore(db_path=cfg.sqlite_db_path, rrf_k=cfg.rrf_k)
    owns_store = store is None
    transport = ResilientHttpTransport(
        timeout_seconds=cfg.http_timeout_seconds,
        max_retries=cfg.http_max_retries,
        base_backoff_seconds=0.0 if mock_transport else 0.2,
        transport=mock_transport,
    )

    summarize_svc = SummarizeService(cfg, transport)
    rag_svc = GroundedRagService(cfg, bff_store, transport)
    agent_svc = HitlAgentService(cfg, bff_store, transport)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        await transport.aclose()
        if owns_store:
            bff_store.close()

    app = FastAPI(
        title="Field Ops AI BFF",
        version="0.1.0",
        description="Capstone Mobile-to-AI Gateway BFF for Hybrid RAG, Summarization, and HITL.",
        lifespan=lifespan,
    )
    app.state.settings = cfg
    app.state.store = bff_store
    app.state.agent_service = agent_svc

    @app.middleware("http")
    async def correlation_middleware(request: Request, call_next: Any) -> Response:
        cid = normalize_correlation_id(request.headers.get("X-Correlation-ID"))
        request.state.correlation_id = cid
        started = time.perf_counter()
        # FastAPI emits the HTTP server span itself; annotate it rather than nesting another.
        # If FastAPI's tracing is unavailable, start our own so traces still exist.
        current = trace.get_current_span()
        own_span = None if current.get_span_context().is_valid else tracer().start_span(
            f"HTTP {request.method} {request.url.path}", kind=SpanKind.SERVER
        )
        span = own_span or current
        span.set_attribute("bff.correlation_id", cid)
        request.state.server_span = span
        try:
            response = await call_next(request)
            span.set_attribute("http.response.status_code", response.status_code)
        finally:
            if own_span is not None:
                own_span.end()
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        response.headers["X-Correlation-ID"] = cid
        logger.info(
            "method=%s path=%s status=%d latency_ms=%.2f cid=%s",
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
            cid,
        )
        return response

    @app.exception_handler(NotFoundError)
    async def not_found_handler(_: Request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(ForbiddenError)
    async def forbidden_handler(_: Request, exc: ForbiddenError) -> JSONResponse:
        return JSONResponse(status_code=403, content={"detail": str(exc)})

    @app.exception_handler(ConflictError)
    async def conflict_handler(_: Request, exc: ConflictError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(GroundingError)
    async def grounding_handler(_: Request, exc: GroundingError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(ApiError)
    async def api_error_handler(_: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {
            "status": "ok",
            "llm_provider": cfg.llm_provider,
            "embedding_provider": cfg.embedding_provider,
        }

    # Authorization matrix (ADR-0005):
    #   field_agent -> summarize, rag query, start run
    #   any role    -> read a run in own tenant
    #   supervisor  -> list pending approvals, approve/reject (never their own run)
    # Tenant is always principal.tenant_id; request bodies cannot carry it.

    @app.post("/v1/summarize", response_model=SummarizeResponse)
    async def summarize(
        req: SummarizeRequest, request: Request, principal: FieldAgent
    ) -> SummarizeResponse:
        return await summarize_svc.summarize(
            req, principal=principal, correlation_id=request.state.correlation_id
        )

    @app.post("/v1/rag/query", response_model=RagQueryResponse)
    async def rag_query(
        req: RagQueryRequest, request: Request, principal: FieldAgent
    ) -> RagQueryResponse:
        return await rag_svc.query(
            req, principal=principal, correlation_id=request.state.correlation_id
        )

    @app.post("/v1/agent/runs", response_model=AgentRunResponse)
    async def start_agent_run(
        req: AgentRunCreateRequest, request: Request, principal: FieldAgent
    ) -> AgentRunResponse:
        state = await agent_svc.start_run(query=req.query, principal=principal)
        return _to_run_response(state, correlation_id=request.state.correlation_id)

    @app.get("/v1/agent/approvals/pending", response_model=list[PendingApproval])
    async def list_pending_approvals(principal: Supervisor) -> list[PendingApproval]:
        runs = bff_store.list_pending_runs(tenant_id=principal.tenant_id)
        return [r.pending_approval for r in runs if r.pending_approval is not None]

    @app.post("/v1/agent/runs/{run_id}/resume", response_model=AgentRunResponse)
    async def resume_agent_run(
        run_id: str,
        req: AgentResumeRequest,
        request: Request,
        principal: Supervisor,
    ) -> AgentRunResponse:
        state = await agent_svc.resume_run(run_id=run_id, decision=req, reviewer=principal)
        return _to_run_response(state, correlation_id=request.state.correlation_id)

    @app.get("/v1/agent/runs/{run_id}", response_model=AgentRunResponse)
    async def get_agent_run(
        run_id: str, request: Request, principal: AnyPrincipal
    ) -> AgentRunResponse:
        state = agent_svc.get_run_for(run_id, principal)
        return _to_run_response(state, correlation_id=request.state.correlation_id)

    return app

