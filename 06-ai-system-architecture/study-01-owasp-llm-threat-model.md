# Architecture Study 01: Security & Privacy Threat Model (OWASP LLM Top 10 — 2026)

**Classification:** `Architecture Study`  
**Track:** `06-ai-system-architecture`  
**Status:** `Completed`  
**Last Updated:** `2026-11-29`  
**Source:** [OWASP Top 10 for LLM Applications 2026](https://genai.owasp.org/resource/owasp-genai-llm-top-10-2026/) (published Aug 2026). Agent and tool risks are cross-referenced with OWASP's separate Agentic (ASI) Top 10, which the 2026 LLM list points to for autonomous-agent risks.

---

## 1. Scope & Trust Boundaries

This threat model evaluates the **Mobile-to-AI Gateway Architecture** ([ref-01-mobile-ai-gateway-architecture.md](./ref-01-mobile-ai-gateway-architecture.md)) across four trust boundaries:
1. **Mobile Edge Device** (untrusted client environment; potential offline PII).
2. **AI Gateway / BFF** (trusted backend holding vendor API keys, policy caps, and tool handlers).
3. **Retrieval Store** (corpus chunks and embeddings; risk of cross-tenant leakage or poisoned documents).
4. **External Model Providers** (third-party cloud endpoints; free-tier vs. enterprise privacy terms).

---

## 2. OWASP Top 10 for LLM Applications (2026 Edition) Mapping

| OWASP ID (2026) | Risk Category | Concrete Attack Vector in Our System | Controls Proven in Labs | Remaining Production Hardening Needed |
| --- | --- | --- | --- | --- |
| **LLM01:2026** | Prompt Injection | Delivery note (`SHP-6660`) instructs LLM to invoke `issue_customer_refund` | `<untrusted_tool_data>` wrapping + deterministic `PENDING_APPROVAL` gate (`04-ai-agents/exp-02`) | Add dedicated input/output classifiers & strict role separation |
| **LLM02:2026** | Sensitive Information Disclosure | Customer PII sent to free-tier cloud APIs, leaked in logs, traces or upstream error bodies | `SecretStr` key masking; zero keys on mobile; **server-side `labkit.redaction`** (UPI, PAN, Aadhaar, +91 phones, Luhn cards, email; precision 1.00 / recall 0.96 on the [benchmark](../RESULTS.md#21-pii-redaction-accuracy-labkitredaction)) on summarize, RAG and agent input; spans carry token counts only, never prompt text; sanitized upstream errors (`06/poc-01`); Android `allowBackup=false` + data-extraction rules | NER-based DLP for names and addresses; Indian landline pattern (known miss); enterprise zero-retention provider tiers |
| **LLM03:2026** | Excessive Agency | Compromised agent loops or issues unauthorized refunds/dispatches | Allow-list `ToolRegistry`, `risk_tier` gating, `MAX_REFUND_USD` cap (`04/exp-02`); **JWT `supervisor` role required on `/resume`, separation of duties (no self-approval), reviewer = token `sub` in audit log** ([ADR-0005](./adr-0005-bff-authn-authz-and-tenant-binding.md)); **MCP server exposes no approval tool and refuses supervisor tokens** (`06/poc-02`) | Four-eyes approval above a second threshold; IdP-backed RS256/JWKS |
| **LLM04:2026** | Supply Chain | Compromised PyPI/Gradle packages or unpinned dependencies | Minimal dependencies, single committed workspace `uv.lock` (`uv sync --locked` in CI), Gradle version catalog, **Dependabot for uv / Gradle / Actions**, non-root container image | SBOM generation, image signing (cosign), pinned base-image digests |
| **LLM05:2026** | Data & Model Poisoning | Malicious documents ingested into RAG corpus skewing answers | Provenance tracking (`doc_id`, `chunk_id`) and verifiable quotes (`03-rag/exp-02`) | Require authenticated ingestion pipelines & content-hash audit logs |
| **LLM06:2026** | Unbounded Consumption | Recursive tool loops or oversized prompts exhausting quotas/budget | `ROUTER_MAX_STEPS` / `AGENT_MAX_STEPS`, `ContextBudgetManager`, `max_output_tokens`, timeouts (`02` & `04`); RRF candidate depth capped at 50 so retrieval cost stays bounded ([RESULTS 2.2](../RESULTS.md#22-bff-self-overhead-and-a-measured-fix)) | Per-tenant and per-subject token-bucket rate limits and daily spend caps |
| **LLM07:2026** | Misinformation | Model fabricates shipment facts or invents nonexistent citations | `verify_citations()` checking `chunk_id` + verbatim quote; forced `abstained=true` (`03-rag/exp-02`) | Add NLI/LLM-as-judge faithfulness checks in offline CI eval suites |
| **LLM08:2026** | Hidden Context Exposure | User prompts extract system instructions or internal tool schemas | Never place secrets, SQL creds, or internal endpoints inside system prompts | Strip debug trace fields (`raw_text`, `retrieved_hits`) before returning to untrusted clients |
| **LLM09:2026** | Vector & Embedding Weaknesses | Cross-tenant chunk retrieval or FTS5 operator injection (`-`, `OR`) | `sanitize_fts5_query()`; **tenant taken from the verified token only; bodies with `tenant_id` rejected (422); `WHERE tenant_id = ?` in both retrieval legs and when loading records; cross-tenant run IDs → 404**; tests for cache isolation and tenant smuggling (`06/poc-01`) | Authenticated ingestion with per-tenant ACL metadata in the production vector store |
| **LLM10:2026** | Improper Output Handling | Model emits malformed JSON or unsafe strings consumed downstream | Pydantic `model_validate_json()` + `SchemaValidationError` + typed Android UI state (`02` & `05`) | Strict output encoding if rendered in HTML/WebViews |

---

## 3. Free-Tier vs. Enterprise Privacy Rule

A critical architectural distinction documented across this portfolio:
- **Free-tier cloud APIs** (e.g., Google AI Studio free tier) may use submitted prompts/outputs for product improvement—acceptable **only** for synthetic/public learning data.
- **Enterprise deployments** must either route PII-sensitive text **on-device** (`Gemini Nano` / local `Ollama` in private VPC) or use **paid enterprise agreements with zero-data-retention** guarantees.
