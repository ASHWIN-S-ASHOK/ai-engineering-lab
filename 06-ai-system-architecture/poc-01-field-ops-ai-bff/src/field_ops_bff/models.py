"""Pydantic API contracts, internal state models, and error hierarchy."""

from copy import deepcopy
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

LlmProviderName = Literal["gemini", "openai", "anthropic", "ollama"]
EmbedProviderName = Literal["gemini", "openai", "ollama"]
EmbeddingTask = Literal["document", "query"]
RetrievalMode = Literal["dense", "bm25", "hybrid"]
RiskTier = Literal["read_only", "mutating"]
RunStatus = Literal["RUNNING", "PENDING_APPROVAL", "COMPLETED", "FAILED"]


def _enforce_strict_objects(node: Any) -> Any:
    if isinstance(node, dict):
        updated = {k: _enforce_strict_objects(v) for k, v in node.items()}
        if updated.get("type") == "object" and "additionalProperties" not in updated:
            updated["additionalProperties"] = False
        return updated
    if isinstance(node, list):
        return [_enforce_strict_objects(item) for item in node]
    return node


def build_strict_schema(model_cls: type[BaseModel]) -> dict[str, Any]:
    """Generate a strict JSON Schema dict from a Pydantic model."""
    return _enforce_strict_objects(deepcopy(model_cls.model_json_schema()))


class TokenUsage(BaseModel):
    """Normalized token usage metrics."""

    model_config = ConfigDict(frozen=True)

    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)


class SummarizeRequest(BaseModel):
    """Mobile fallback summarization payload (consumed by Android CloudFallbackPort)."""

    # extra="forbid": a client that still sends ``tenant_id`` gets a 422 instead of a
    # silently ignored field. Tenant is derived from the bearer token (ADR-0005).
    model_config = ConfigDict(frozen=True, extra="forbid")

    note_text: str = Field(min_length=1, max_length=4000)


class SummarizeResponse(BaseModel):
    """Concise field-note summary returned to Android client."""

    model_config = ConfigDict(frozen=True)

    summary: str
    provider: LlmProviderName
    model: str
    pii_redacted: bool
    pii_categories: dict[str, int] = Field(default_factory=dict)
    usage: TokenUsage
    correlation_id: str


class ChunkRecord(BaseModel):
    """Tenant-scoped RAG knowledge chunk."""

    model_config = ConfigDict(frozen=True)

    chunk_id: str = Field(min_length=1)
    tenant_id: str = Field(min_length=1)
    doc_id: str = Field(min_length=1)
    title: str = ""
    text: str = Field(min_length=1)


class SearchHit(BaseModel):
    """Retrieved chunk with dense, BM25, and fused RRF scores."""

    model_config = ConfigDict(frozen=True)

    chunk: ChunkRecord
    score: float
    dense_rank: int | None = None
    bm25_rank: int | None = None


class Citation(BaseModel):
    """Grounding reference linking a claim to an exact retrieved chunk and quote."""

    model_config = ConfigDict(frozen=True)

    chunk_id: str = Field(min_length=1)
    quote: str = Field(min_length=1)


class GroundedAnswer(BaseModel):
    """Structured JSON schema enforced on the RAG generation LLM."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    answer: str = Field(min_length=1)
    abstained: bool
    citations: list[Citation] = Field(default_factory=list)


class RagQueryRequest(BaseModel):
    """Tenant-scoped hybrid RAG query payload."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    query: str = Field(min_length=1, max_length=1000)
    top_k: int = Field(default=3, ge=1, le=10)
    mode: RetrievalMode = "hybrid"


class RagQueryResponse(BaseModel):
    """Verified grounded RAG response."""

    model_config = ConfigDict(frozen=True)

    query: str
    tenant_id: str
    retrieval_mode: RetrievalMode
    answer: str
    abstained: bool
    citations: list[Citation]
    usage: TokenUsage
    correlation_id: str


class ToolSpec(BaseModel):
    """Serializable tool definition declared to the LLM."""

    model_config = ConfigDict(frozen=True)

    name: str
    description: str
    risk_tier: RiskTier
    json_schema: dict[str, Any]


class ToolCallRequest(BaseModel):
    """Normalized model intent to invoke a tool."""

    model_config = ConfigDict(frozen=True)

    call_id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolExecutionResult(BaseModel):
    """Normalized outcome of executing or rejecting a tool call."""

    model_config = ConfigDict(frozen=True)

    call_id: str
    name: str
    output: dict[str, Any]
    is_error: bool = False


class UserTurn(BaseModel):
    """User message turn."""

    model_config = ConfigDict(frozen=True)

    role: Literal["user"] = "user"
    text: str


class AssistantToolTurn(BaseModel):
    """Assistant turn containing tool calls."""

    model_config = ConfigDict(frozen=True)

    role: Literal["assistant_tools"] = "assistant_tools"
    text: str = ""
    tool_calls: list[ToolCallRequest]


class ToolResultTurn(BaseModel):
    """Turn returning tool execution results."""

    model_config = ConfigDict(frozen=True)

    role: Literal["tool_results"] = "tool_results"
    results: list[ToolExecutionResult]


ConversationTurn = UserTurn | AssistantToolTurn | ToolResultTurn


class PendingApproval(BaseModel):
    """Paused mutating tool call awaiting supervisor review."""

    model_config = ConfigDict(frozen=True)

    action_id: str
    tool_call: ToolCallRequest
    risk_tier: RiskTier = "mutating"
    summary: str


class AuditEntry(BaseModel):
    """Immutable audit trail entry."""

    model_config = ConfigDict(frozen=True)

    timestamp_utc: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    step: int = Field(ge=1)
    event: str
    detail: dict[str, Any] = Field(default_factory=dict)


class AgentRunState(BaseModel):
    """Persisted HITL agent run state snapshot."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    tenant_id: str
    initiated_by: str = "unknown"
    provider: LlmProviderName
    model: str
    status: RunStatus
    step_count: int = Field(default=0, ge=0)
    max_steps: int = Field(ge=1)
    system_prompt: str
    turns: list[ConversationTurn]
    pending_approval: PendingApproval | None = None
    queued_calls: list[ToolCallRequest] = Field(default_factory=list)
    completed_turn_results: list[ToolExecutionResult] = Field(default_factory=list)
    final_answer: str | None = None
    audit_log: list[AuditEntry] = Field(default_factory=list)
    total_usage: TokenUsage = Field(default_factory=TokenUsage)


class AgentRunCreateRequest(BaseModel):
    """Start a bounded HITL operations run."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    query: str = Field(min_length=1, max_length=1000)


class AgentResumeRequest(BaseModel):
    """Approve or reject a pending mutating action."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    action_id: str = Field(min_length=1)
    approved: bool
    reason: str = Field(min_length=1, max_length=500)


class AgentRunResponse(BaseModel):
    """Public API view of an agent run (omits internal system prompts)."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    tenant_id: str
    initiated_by: str
    status: RunStatus
    step_count: int
    pending_approval: PendingApproval | None = None
    final_answer: str | None = None
    audit_log: list[AuditEntry]
    total_usage: TokenUsage
    correlation_id: str


class ProviderRuntimeConfig(BaseModel):
    """Safe non-secret runtime metadata."""

    model_config = ConfigDict(frozen=True)

    provider: str
    model: str
    base_url: str
    has_api_key: bool
    anthropic_version: str = "2023-06-01"


class PreparedHttpRequest(BaseModel):
    """Wire-level HTTP POST request."""

    model_config = ConfigDict(frozen=True)

    url: str
    headers: dict[str, str]
    json_body: dict[str, Any]


class BffError(Exception):
    """Base BFF domain error."""


class NotFoundError(BffError):
    """Requested resource (e.g. run_id) does not exist."""


class ForbiddenError(BffError):
    """Authenticated caller is not permitted to perform this action."""


class ConflictError(BffError):
    """Invalid state transition or mismatched action_id."""


class GroundingError(BffError):
    """Generated answer failed citation verification."""


class ApiError(BffError):
    """Upstream model or HTTP failure."""

    def __init__(self, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code
