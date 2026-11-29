# Cross-Track Engineering Learning Notes

Synthesized notes connecting enterprise Android architecture experience with AI engineering concepts explored across this repository.

---

## 1. Translating Android / Kotlin Patterns to Python AI Engineering

| Android / Kotlin Pattern | Python AI Lab Equivalent | Architectural Benefit |
| --- | --- | --- |
| `interface` + Dependency Inversion | `typing.Protocol` + `ADAPTER_REGISTRY` | Decouples orchestration from Gemini, OpenAI, Anthropic, and Ollama wire formats |
| `data class` + `kotlinx.serialization` | `pydantic.BaseModel` (`extra="forbid"`) | Enforces strict input/output contracts on untrusted LLM JSON |
| Coroutines + OkHttp Interceptors | `asyncio` + `httpx.AsyncClient` retries | Non-blocking I/O with explicit timeouts and `429`/`5xx` backoff |
| `StateFlow` / MVI State | Serializable `AgentRunState` | Enables pause/resume HITL approvals without blocking server threads |

---

## 2. Core Lessons from Each Track

1. **LLM APIs (`02-llm-experiments`):** Never confuse prompt instructions with hard contracts—use provider JSON Schema decoding (`responseJsonSchema`, `text.format`, `output_config.format`, `format`) plus Pydantic validation and `finish_reason` checks.
2. **RAG Systems (`03-rag-systems`):** Dense vectors handle semantic paraphrases well but miss bare identifiers (`SKU-4812-X`). Combining SQLite `FTS5` BM25 + dense cosine via Reciprocal Rank Fusion (`RRF`), scoped by `tenant_id`, fixes both while programmatic citation verification catches hallucinated references.
3. **AI Agents (`04-ai-agents`):** Treating external text (`<untrusted_tool_data>`) as untrusted input and gating mutating actions behind `PENDING_APPROVAL` prevents indirect prompt injections from causing unauthorized financial or operational side effects.
4. **Android On-Device AI (`05-android-on-device-ai`):** Enterprise mobile apps cannot assume Gemini Nano is `AVAILABLE` across every device—hybrid routing (`OnDeviceAiPort` -> `CloudFallbackPort` -> `OfflineExtractiveFallback`) preserves both privacy and fleet reliability.
5. **AI System Architecture (`06-ai-system-architecture`):** Mobile clients must never ship vendor API keys; an AI Gateway / BFF owns PII redaction, tenant isolation, token budgets, HITL state persistence, and `X-Correlation-ID` observability.
