# Ashwin's AI Engineering Labs

> **Repository:** `ai-engineering-lab`  
> A personal engineering laboratory exploring Python, Large Language Models (LLMs), Generative AI, Retrieval-Augmented Generation (RAG), AI agents, Android on-device AI, and AI system architecture through working experiments, proofs of concept (POCs), and documented architecture studies.

---

## Disclaimer & Scope

All AI/GenAI work in this repository reflects **personal learning, hands-on experimentation, proofs of concept, and architecture studies**. None of the projects, benchmarks, or designs here represent production client deliveries or enterprise deployments.

---

## How This Repository Was Built

This repo is honest about its own history:

1. **First pass (25–29 Nov 2026):** all six tracks were scaffolded with AI coding agents
   (Google Antigravity) from a roadmap I wrote: code, tests, ADRs and diagrams.
2. **Second pass (29 Nov 2026):** an AI-assisted (Claude Code) architecture review found real
   problems and fixed them. The capstone BFF had no authentication (tenant taken from the
   request body, anyone could approve refunds). The HTTP transport was copy-pasted into eight
   labs. Model IDs were stale. A test depended on the developer's shell environment. The
   Android app had no `INTERNET` permission and a non-compiling UI test. There were no
   measured results. Each fix is a separate commit.
3. **From here:** the [ROADMAP](./ROADMAP.md#status-read-this-first) tracks each lab from
   *scaffolded* to *live-validated* to *understood*. [RESULTS.md](./RESULTS.md) holds only
   measured numbers, and anything not yet measured is labelled as such.

AI tools write a lot of code now. What this repo is meant to show is the engineering
judgement around it: threat modelling, evals, performance measurement, and refusing to claim
what hasn't been verified.

---

## About This Repository

This repository is structured as a disciplined engineering notebook and portfolio rather than a collection of throwaway scripts. Every experiment starts with a clear problem statement, architectural trade-offs, working typed Python (or Kotlin/Android) code, automated tests, and honest documentation of limitations and lessons learned.

Each entry is explicitly tagged by scope:

- **Experiment** — Focused investigation of a single concept, API, or trade-off.
- **Proof of Concept (POC)** — Working multi-component prototype validating feasibility.
- **Reference Implementation** — Clean, reusable baseline pattern with tests and observability.
- **Architecture Study** — System design, threat model, cost/latency analysis, and Architecture Decision Records (ADRs).

---

## Engineering Background & Learning Direction

I am a **Technical Architect** with ~14 years of software engineering experience, primarily in enterprise **Android and mobile architecture** (large-scale logistics and retail applications).

- **Core Strengths:** Kotlin, Java, Android Jetpack & Jetpack Compose, MVVM, Clean Architecture, SOLID principles, REST/GraphQL/real-time APIs, CI/CD, and technical design & architecture reviews.
- **Active Expansion Areas:** Python engineering, ML/AI fundamentals, LLM APIs & prompt contracts, RAG & vector retrieval, AI agents with safety boundaries, on-device Android AI, and cloud-native AI system architecture.
- **Long-Term Objective:** Grow into an **AI-enabled Solution Architect** who bridges mobile edge clients, backend/cloud services, and practical AI capabilities with strong architectural rigor.

---

## Technology Areas Explored

Folders are created progressively as experiments begin (no empty placeholder directories are committed).

| Area | Directory | Focus | Status |
| --- | --- | --- | --- |
| Python & AI Fundamentals | [`01-python-ai-fundamentals/`](./01-python-ai-fundamentals/) | Typed Python, Pydantic, async APIs, data handling, core ML concepts | Active |
| LLM Experiments | [`02-llm-experiments/`](./02-llm-experiments/) | Direct LLM APIs, prompt engineering, structured outputs, streaming, context limits | Active |
| RAG Systems | [`03-rag-systems/`](./03-rag-systems/) | Ingestion, chunking, embeddings, vector search, grounding, citations, retrieval evals | Active |
| AI Agents | [`04-ai-agents/`](./04-ai-agents/) | Tool/function calling, bounded workflows, human-in-the-loop, failure & safety controls (Python by hand, then Kotlin on JetBrains Koog) | Active |
| Android On-Device AI | [`05-android-on-device-ai/`](./05-android-on-device-ai/) | Gemini Nano / AICore, ML Kit GenAI, on-device vs. cloud routing, offline & privacy | Active |
| AI System Architecture | [`06-ai-system-architecture/`](./06-ai-system-architecture/) | Reference architectures, ADRs, OWASP LLM security, cost/latency/reliability analysis | Active |
| Shared Library | [`packages/labkit/`](./packages/labkit/) | Resilient transport, model registry, India-aware PII redaction, hermetic pytest plugin | Active |
| System Diagrams | [`architecture/`](./architecture/) | Cross-project system, data-flow, and deployment diagrams (Mermaid) | Active |
| Notes & Templates | [`docs/`](./docs/) | Cross-track learning notes, conventions, and standard templates | Active |

---

## Repository Navigation

- [**Results**](./RESULTS.md): measured retrieval quality, PII redaction accuracy, BFF latency before/after, and the live runs still pending.
- [Complete Engineering Guide (Beginner-to-Architect)](./docs/complete-engineering-guide.md) — Plain-English AI primer, module-by-module code snippets, data flows, RAG data ingestion, and where to customize everything.
- [Learning & Validation Roadmap](./ROADMAP.md) — Per-lab validation status, next steps, and the phased learning plan.
- [Cross-Track Learning Notes](./docs/learning-notes.md) — Synthesized engineering takeaways from Android/Kotlin to Python/AI systems.
- [Engineering & Project Conventions](./docs/conventions.md) — Python style, project layout, testing, security, and Git standards.
- [Experiment / Project README Template](./docs/templates/project-readme-template.md) — Standard 12-point structure used for every lab entry.
- [Architecture Decision Record (ADR) Template](./docs/templates/adr-template.md) — Template for documenting technology selections and trade-offs.

---

## Featured Experiments & Architecture Case Studies

**Start here (strongest work):**
- **Capstone: [Field Ops Mobile-to-AI BFF](./06-ai-system-architecture/poc-01-field-ops-ai-bff/README.md).** FastAPI service with JWT auth where the tenant comes from the token, a supervisor role with separation of duties for HITL approvals, India-aware PII redaction, OpenTelemetry GenAI tracing, a non-root container, and a benchmark-driven 12× retrieval speed-up. 17 tests, including 8 negative auth/isolation paths.
- **[Field Ops MCP Server](./06-ai-system-architecture/poc-02-field-ops-mcp-server/README.md).** Exposes the BFF to AI clients over MCP. It is least-privilege by construction: it refuses supervisor tokens and has no approval tool, so an agent can never clear its own HITL gate. Tested end to end in-process.
- **[Grounded RAG + eval gate](./03-rag-systems/exp-02-grounded-rag-with-citations-and-evals/README.md).** Hybrid FTS5 + dense RRF retrieval, citation verification, and a 24-case golden set that fails CI on regression. It also documents a case where RRF loses a document both retrievers found.
- **[Kotlin agent on JetBrains Koog](./04-ai-agents/exp-03-koog-kotlin-agent/README.md).** The same refund agent as the Python HITL lab, rebuilt in 371 lines of Kotlin on Koog 1.4. The money-moving path stays outside the model: there's no approve tool, and policy is checked in Kotlin. A test shows that a model which *obeys* a prompt injection still can't pay out.
- **[ADR-0005: Token-bound tenancy & separation of duties](./06-ai-system-architecture/adr-0005-bff-authn-authz-and-tenant-binding.md).** Why the first version's "tenant isolation" wasn't isolation, and what replaced it.

**All entries:**

- **Experiment — [Typed Async API Client & Switchable Provider Configuration](./01-python-ai-fundamentals/exp-01-async-api-and-structured-data/README.md):** `pydantic-settings` + `SecretStr` multi-provider config (`gemini`, `openai`, `anthropic`, `ollama`), `Protocol`-based provider registry, and resilient `httpx` client with 18 offline `pytest` cases.
- **Experiment — [Switchable Multi-Provider LLM Client](./02-llm-experiments/exp-01-switchable-llm-client/README.md):** Thin direct `httpx` REST adapters behind an `LLMProvider` `Protocol` normalizing Gemini, OpenAI Responses, Anthropic Messages, and local Ollama (`16` offline `pytest` cases + optional `--live` mode).
- **Experiment — [Structured Outputs & Streaming Responses](./02-llm-experiments/exp-02-structured-outputs-and-streaming/README.md):** Strict JSON Schema extraction (`Pydantic` validation + truncation handling) and unified SSE/NDJSON streaming with TTFT metrics (`13` offline `pytest` cases + optional `--live` mode).
- **Experiment — [Context Window Budgeting & Model Comparison](./02-llm-experiments/exp-03-context-window-and-model-comparison/README.md):** Context overflow policies (`fail_fast`, `drop_oldest`, `drop_middle`), preflight token counting (`:countTokens`, `/messages/count_tokens`), Ollama `num_ctx`, and needle-in-a-haystack comparison (`10` offline `pytest` cases + optional `--live` mode).
- **Experiment — [Embeddings & Cosine Similarity from Scratch](./03-rag-systems/exp-01-embeddings-and-similarity-from-scratch/README.md):** Overlapping & paragraph chunkers, switchable Gemini/OpenAI/Ollama embedders, pure NumPy L2-norm + cosine search, and `recall@k` / `MRR` diagnostics (`12` offline `pytest` cases + optional `--live` mode).
- **Proof of Concept — [Grounded RAG with Hybrid Retrieval, Citations & Evals](./03-rag-systems/exp-02-grounded-rag-with-citations-and-evals/README.md):** SQLite `FTS5` BM25 + NumPy cosine via RRF, programmatic citation verification, abstention on missing evidence, and dense-vs-hybrid evals (`12` offline `pytest` cases incl. a golden-set eval gate in CI + optional `--live` mode).
- **Experiment — [Bounded Multi-Provider Tool-Calling Router](./04-ai-agents/exp-01-tool-calling-router/README.md):** Allow-listed `ToolRegistry` with Pydantic validation, multi-turn Gemini/OpenAI/Anthropic/Ollama tool adapters, `max_steps` cap, and audit traces (`11` offline `pytest` cases + optional `--live` mode).
- **Proof of Concept — [Bounded Kotlin Agent on JetBrains Koog](./04-ai-agents/exp-03-koog-kotlin-agent/README.md):** Koog `AIAgent` with typed `SimpleTool`s, `EventHandler` audit trail, `maxIterations` bound, a human approval queue outside the agent, and a line-by-line comparison with the hand-rolled Python version (`14` offline tests with Koog's mock LLM executor).
- **Proof of Concept — [Bounded Agent with Human-in-the-Loop Approval Gate](./04-ai-agents/exp-02-bounded-agent-with-human-approval/README.md):** Risk-tiered tools, serializable pause/resume state machine, `MAX_REFUND_USD` policy checks, and prompt-injection defense (`8` offline `pytest` cases + interactive `--live` mode).
- **Experiment — [Android On-Device GenAI Summarizer (Kotlin / Compose)](./05-android-on-device-ai/exp-01-android-on-device-summarizer/README.md):** Clean Architecture + MVVM integration of `com.google.mlkit:genai-prompt` with `FeatureStatus` checks, `Flow` download progress, an authenticated `kotlinx.serialization` BFF client (`POST /v1/summarize`), offline fallback, and PII-safe backup rules (15 JVM tests incl. 5 Robolectric Compose UI tests, plus 1 instrumented test).
- **Capstone Proof of Concept — [Field Ops Mobile-to-AI FastAPI BFF](./06-ai-system-architecture/poc-01-field-ops-ai-bff/README.md):** Runnable FastAPI service uniting `POST /v1/summarize` (PII redaction), tenant-scoped `POST /v1/rag/query` (`FTS5` + NumPy RRF + verified citations), and SQLite-persisted HITL `/v1/agent/runs` -> `/resume` (`17` offline tests incl. JWT/RBAC negative paths).
- **Architecture Study — [Mobile-to-AI Gateway (BFF) Reference Architecture](./06-ai-system-architecture/ref-01-mobile-ai-gateway-architecture.md):** End-to-end design unifying Android edge inference, hybrid RAG, HITL workflows, and switchable providers, backed by [System](./architecture/system-mobile-ai-gateway.md), [Data-Flow](./architecture/dataflow-rag-and-hitl-approval.md), and [Deployment](./architecture/deployment-edge-cloud-topology.md) Mermaid diagrams.
- **Architecture Study — [Security & Privacy Threat Model (OWASP LLM Top 10 — 2026)](./06-ai-system-architecture/study-01-owasp-llm-threat-model.md):** Maps `LLM01:2026`–`LLM10:2026` across mobile edge, BFF, RAG store, and model providers.
- **Architecture Study — [Cost, Latency & Observability Engineering](./06-ai-system-architecture/study-02-cost-latency-and-observability.md):** Edge-vs-cloud latency breakdown, FinOps levers, correlation tracing, and CI evaluation gates.
- **Architecture Decision — [ADR-0001: Switchable Multi-Provider LLM Client Abstraction](./06-ai-system-architecture/adr-0001-switchable-llm-provider-abstraction.md):** Evaluates thin direct `httpx` REST adapters vs. four official SDKs vs. wrapper libraries.
- **Architecture Decision — [ADR-0002: Hybrid Retrieval & Local Vector Store](./06-ai-system-architecture/adr-0002-hybrid-retrieval-and-local-vector-store.md):** Evaluates SQLite `FTS5` + NumPy + RRF vs. embedded vector DBs vs. managed cloud vector stores for the Grounded RAG POC.
- **Architecture Decision — [ADR-0003: Pause-and-Resume HITL Approval State Machine](./06-ai-system-architecture/adr-0003-hitl-approval-state-machine.md):** Evaluates serializable `AgentRunState` pause/resume transitions vs. blocking callbacks vs. post-hoc undo.
- **Architecture Decision — [ADR-0005: BFF AuthN/Z, Token-Bound Tenancy & Separation of Duties](./06-ai-system-architecture/adr-0005-bff-authn-authz-and-tenant-binding.md):** Evaluates gateway-injected headers vs. in-BFF JWT verification vs. sessions.
- **Architecture Decision — [ADR-0004: Hybrid Edge–Cloud AI Routing for Android](./06-ai-system-architecture/adr-0004-android-hybrid-edge-cloud-routing.md):** Evaluates cloud-only vs. on-device-only vs. Clean Architecture hybrid routing for enterprise Android fleets.

---

## Learning & Validation Status

Each lab moves through *scaffolded → hardened & tested → live-validated → understood*. Current status and the next four weeks of work are in the [ROADMAP status table](./ROADMAP.md#status-read-this-first). Measured numbers are in [RESULTS.md](./RESULTS.md).

---

## Setup Instructions

### Prerequisites

- **Python:** `3.13+`
- **Package & Environment Manager:** [`uv`](https://docs.astral.sh/uv/) (recommended) or standard `venv` + `pip`
- **Android:** Android Studio (current stable release) and Kotlin SDK

### General Workflow

All Python labs are members of one [uv workspace](https://docs.astral.sh/uv/concepts/projects/workspaces/) with a single root `uv.lock` and a shared [`labkit`](./packages/labkit/) package. Each lab still has its own `pyproject.toml` and `.env.example`, and runs standalone.

```bash
# Clone the repository
git clone https://github.com/ASHWIN-S-ASHOK/ai-engineering-lab.git
cd ai-engineering-lab

# One-time: install every lab + the shared labkit package from the single workspace lockfile
uv sync --all-packages

# Work inside any lab as usual
cd <track>/<experiment-dir>
cp .env.example .env        # local keys only for --live runs; never commit .env
uv run pytest
```

### Security & Hygiene Standards

- Never commit `.env` files, API keys, tokens, personal data, or proprietary/client material.
- External API integrations must support mockable or offline unit tests alongside optional live integration tests.

---

## Engineering & Documentation Standards

Every experiment in this repository aims to follow consistent engineering practices:

- Explicit type hints, schema validation, structured logging, and clear error handling.
- Concise unit and integration tests using `pytest`.
- Reproducible setup with minimal dependencies and documented inputs/outputs.
- Written reflection covering limitations, trade-offs, what was learned, and follow-up experiments.
