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
| Hand-rolled Python agent loop (`04/exp-02`) | Kotlin `AIAgent` on JetBrains Koog (`04/exp-03`) | Same safety design in 371 lines instead of 1,622; the framework replaces plumbing, not the decision about what the model may do |

---

## 2. Core Lessons from Each Track

1. **LLM APIs (`02-llm-experiments`):** Never confuse prompt instructions with hard contracts—use provider JSON Schema decoding (`responseJsonSchema`, `text.format`, `output_config.format`, `format`) plus Pydantic validation and `finish_reason` checks.
2. **RAG Systems (`03-rag-systems`):** Dense vectors handle semantic paraphrases well but miss bare identifiers (`SKU-4812-X`). Combining SQLite `FTS5` BM25 + dense cosine via Reciprocal Rank Fusion (`RRF`), scoped by `tenant_id`, usually covers both, but not always: the golden-set eval caught hybrid dropping a document that both legs ranked #3 ([RESULTS 1](../RESULTS.md#1-retrieval-quality-golden-set-eval-gate)). Programmatic citation verification catches hallucinated references.
3. **AI Agents (`04-ai-agents`):** Treating external text (`<untrusted_tool_data>`) as untrusted input and gating mutating actions behind `PENDING_APPROVAL` prevents indirect prompt injections from causing unauthorized financial or operational side effects.
4. **Android On-Device AI (`05-android-on-device-ai`):** Enterprise mobile apps cannot assume Gemini Nano is `AVAILABLE` across every device—hybrid routing (`OnDeviceAiPort` -> `CloudFallbackPort` -> `OfflineExtractiveFallback`) preserves both privacy and fleet reliability.
5. **AI System Architecture (`06-ai-system-architecture`):** Mobile clients must never ship vendor API keys; an AI Gateway / BFF owns PII redaction, tenant isolation, token budgets, HITL state persistence, and `X-Correlation-ID` observability.

---

## 3. Lessons from the Architecture Review Pass

1. **"Tenant isolation" means nothing if the client chooses the tenant.** The first BFF filtered every query by `tenant_id`, but took it from the request body. Isolation has to start from a verified identity ([ADR-0005](../06-ai-system-architecture/adr-0005-bff-authn-authz-and-tenant-binding.md)).
2. **A human-in-the-loop gate is only as strong as who can press "approve".** Without authentication on `/resume`, the HITL state machine protected nothing. The same applies to AI clients: the MCP server has no approval tool at all.
3. **Measure before optimising, and keep the "before" number.** The BFF benchmark showed RAG cost growing linearly with corpus size (200 ms at 20k chunks). The fix took it to 17 ms, and the before/after table is what makes the change defensible.
4. **Evals beat demos.** Three hand-picked demo queries all passed. A 24-case golden set immediately found a fusion failure and the paraphrase-without-shared-words weakness.
5. **Don't tune to your own test set.** The PII benchmark found a landline miss; it stays documented until a fix is measured against new cases.
6. **Tests must not depend on the developer's machine.** One config test failed only because the shell exported `ANTHROPIC_BASE_URL`. `labkit.testing` now strips provider variables before every test.
7. **AI-generated code needs the same review as human code.** The scaffold compiled, had green tests and polished docs, and still shipped an unauthenticated refund approval, a missing Android `INTERNET` permission, and a UI test that never compiled.

