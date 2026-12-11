# Results

Measured outcomes from the labs: what was run, on what, and what it showed. Every number
here can be reproduced with the command next to it. Anything not yet measured is marked
**not yet run**, never estimated.

- **Environment for offline runs:** Linux x86_64 container, 4 vCPU, Python 3.13.18, 2026-11-29.
- **Live runs:** need provider keys. See [section 3](#3-live-provider-runs).

---

## 1. Retrieval quality: golden-set eval gate

`03-rag-systems/exp-02` · 24 labelled queries (22 answerable, 2 out-of-scope) over a 16-doc
logistics corpus (returns, cold chain, COD limits, e-way bills, dangerous goods, rider
policies). Categories: semantic paraphrase, keyword, exact identifier (`SKU-4812-X`,
`UN3480`), multi-doc.

```bash
cd 03-rag-systems/exp-02-grounded-rag-with-citations-and-evals
uv run python -m grounded_rag_poc.eval_gate --k 3
```

**Offline embedder:** char 3–5-gram feature hashing (deterministic, no model, no key). It is
**lexical**, so the "dense" column here measures a second lexical ranker, not semantic
embeddings. Treat these numbers as a regression floor for the retrieval code, not as model
quality.

| k | mode | recall@k | MRR | misses |
| --- | --- | --- | --- | --- |
| 1 | bm25 | 0.773 | 0.818 | ret-photos, cold-temp, dg-air, ewb-interstate, battery-multi, device-freeze |
| 1 | dense (hashing) | 0.818 | 0.864 | cold-temp, sku-7731, ewb-interstate, battery-multi, device-freeze |
| 1 | hybrid (RRF) | 0.818 | 0.864 | same as dense |
| 3 | bm25 | 1.000 | 0.902 | — |
| 3 | dense (hashing) | 1.000 | 0.924 | — |
| 3 | hybrid (RRF) | **0.955** | 0.909 | **cold-temp** |

**Findings**

1. **RRF is not free.** At k=3, hybrid *lost* a document that both legs found. For
   "What temperature should chilled food be kept at…", BM25 and dense both ranked the
   cold-chain policy **#3**: RRF score 2/(60+3) = 0.03175. Two other docs ranked #1 in one
   leg and #5 in the other: 1/61 + 1/65 = 0.03178. Being consistently in the middle loses
   to one strong vote. Fusing two *correlated* lexical rankers makes this worse. Real
   semantic embeddings should disagree with BM25 in more useful ways. The live run will
   test that.
2. **Paraphrase with zero lexical overlap is the failure class at k=1** ("chilled food" vs
   "refrigerated groceries", "spare lithium battery on a flight" vs "UN3480 … passenger
   air"). This is the case real embeddings are supposed to fix, and it is the first thing
   to check in the live run.
3. **Multi-doc queries** (`ewb-interstate`, `battery-multi`) can't reach recall 1.0 at
   k=1 by construction. They're in the set to keep k honest.

The CI gate fails the build if any mode drops below
[`evals/thresholds.json`](03-rag-systems/exp-02-grounded-rag-with-citations-and-evals/evals/thresholds.json)
(recall@3 ≥ 0.95, MRR ≥ 0.88–0.90).

---

## 2. BFF engineering numbers

### 2.1 PII redaction accuracy (`labkit.redaction`)

```bash
uv run --package labkit python packages/labkit/benchmarks/pii_eval.py
```

35 hand-labelled synthetic snippets: 20 with PII, 15 hard negatives (SKUs, AWBs, pincodes,
GSTIN, IFSC, vehicle numbers, timestamps, ₹ amounts).

| category | TP | FP | FN | precision | recall |
| --- | --- | --- | --- | --- | --- |
| AADHAAR | 3 | 0 | 0 | 1.00 | 1.00 |
| CARD (Luhn-checked) | 3 | 0 | 0 | 1.00 | 1.00 |
| EMAIL | 3 | 0 | 0 | 1.00 | 1.00 |
| PAN | 3 | 0 | 0 | 1.00 | 1.00 |
| PHONE | 6 | 0 | 1 | 1.00 | 0.86 |
| UPI | 5 | 0 | 0 | 1.00 | 1.00 |
| ID (long digit runs) | 1 | 0 | 0 | 1.00 | 1.00 |
| **all** | 24 | 0 | 1 | **1.00** | **0.96** |

**Findings**
- **Missed:** Indian landlines with an STD code (`080 2345 6789`). This is a known gap and
  isn't patched yet, so the next fix is measured against this benchmark rather than tuned to it.
- **Correctly ignored:** a GSTIN (`29ABCDE1234F1Z5`) contains a PAN-shaped substring, and
  word boundaries stop it being flagged. A 16-digit AWB that fails Luhn is labelled `ID`, not `CARD`.
- **Caveat:** I wrote the labels myself, against patterns I know the regexes target, so
  these numbers are optimistic. Free-text names and addresses aren't covered at all. Real
  customer data needs an NER-based DLP pass on top.

### 2.2 BFF self-overhead and a measured fix

```bash
cd 06-ai-system-architecture/poc-01-field-ops-ai-bff
uv run python bench/overhead.py --n 300 --corpus 20000
```

This isolates the BFF's own cost with the LLM mocked at zero latency: JWT verification,
redaction, retrieval, citation checks, pydantic, tracing and ASGI. 300 requests after 20 warm-up.

**Before.** Each RAG query loaded every tenant chunk, `json.loads`-ed every embedding,
built a pydantic object per chunk, and ranked the whole corpus in both legs.

| corpus | `/v1/rag/query` p50 | p95 |
| --- | --- | --- |
| 500 | 6.6 ms | 7.3 ms |
| 5,000 | 43.4 ms | 82.2 ms |
| 20,000 | 200.3 ms | 252.7 ms |

**After.** Per-tenant normalised embedding matrix cached (invalidated on write), only the
final top-k rows materialised, and fusion depth capped at 50 per leg (`argpartition` +
FTS5 `LIMIT`).

| corpus | `/v1/summarize` p50 | `/v1/rag/query` p50 | p95 | p99 |
| --- | --- | --- | --- | --- |
| 500 | 1.8 ms | 3.5 ms | 4.3 ms | 5.0 ms |
| 5,000 | 1.8 ms | 6.7 ms | 7.3 ms | 7.5 ms |
| 20,000 | 1.5 ms | **16.9 ms** | 18.0 ms | 27.9 ms |

**Findings**
- About **12× faster at 20k chunks**. Growth is still linear, because the dense matmul and
  the FTS5 match both scan. Past ~100k chunks per tenant this needs an ANN index (pgvector
  HNSW). That is the trigger for the production path in ADR-0002, now backed by a number.
- The synthetic corpus is the worst case for BM25: every chunk matches the query terms.
- Against real model latency (hundreds of ms to seconds per call), BFF overhead is small.
  The live run below will quantify the ratio.

### 2.3 Test inventory

| Area | Tests | Notable negative paths |
| --- | --- | --- |
| `packages/labkit` | 23 | retry budget exhaustion, 4xx not retried, env-var leakage |
| BFF (`poc-01`) | 17 | forged / expired / `alg=none` tokens, tenant smuggling, self-approval, cross-tenant 404, cache isolation |
| MCP server (`poc-02`) | 6 | no approval tool exposed, supervisor token refused |
| RAG eval gate | 3 | threshold regression detection |
| Other Python labs (01–04) | 97 | — |
| Koog Kotlin agent (`04/exp-03`) | 14 | model obeying a prompt injection still blocked, self-approval refused, loop bound hit |
| Android | 16 (15 JVM incl. 5 Robolectric UI + 1 instrumented) | 401 mapping, no call without token, malformed JSON |

---

## 3. Live provider runs

**Not yet run.** This repo was refactored in a container with no provider keys. To produce
these numbers:

```bash
PROVIDER=gemini ./scripts/run_live_results.sh     # raw outputs -> results/live/<date>-gemini/
```

| Measurement | Lab | Status |
| --- | --- | --- |
| Retrieval recall@3 / MRR with **real** embeddings vs the hashing baseline | 03-exp02 `eval_gate --embedder live` | not yet run |
| Hybrid vs dense on paraphrase-only queries (does finding 1.1 hold?) | 03-exp02 | not yet run |
| TTFT and total latency, SSE vs non-streaming, per provider | 02-exp02 | not yet run |
| Structured-output validity rate (schema-valid JSON / attempts) | 02-exp02 | not yet run |
| Needle-in-haystack accuracy vs context position | 02-exp03 | not yet run |
| Tool-call routing accuracy and steps-to-answer | 04-exp01 | not yet run |
| Koog agent: same 3 scenarios (status, refund, injected note) per provider; does the model request the refund, stay within policy, and report "pending" honestly? | 04-exp03 | not yet run |
| Prompt-injection resistance (refund attempted vs blocked) | 04-exp02 | not yet run (interactive) |
| Gemini Nano on-device vs BFF cloud latency on real hardware | 05-exp01 | not yet run (needs AICore device) |
| Cost per 1k RAG queries in ₹ at current list prices | 03-exp02 + 06 | not yet run |
