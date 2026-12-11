#!/usr/bin/env bash
# Run every lab against real providers and capture raw output under results/live/<date>/.
# Requires provider keys in each lab's .env (or exported). Costs real tokens (a few hundred
# small requests in total); each lab prints token usage so you can price the run.
#
#   PROVIDER=gemini ./scripts/run_live_results.sh
#
# Then copy the headline numbers into RESULTS.md section 3 and commit both.
set -uo pipefail
cd "$(dirname "$0")/.."

PROVIDER="${PROVIDER:-gemini}"
OUT="results/live/$(date +%Y-%m-%d)-${PROVIDER}"
mkdir -p "$OUT"

run() {  # run <name> <lab dir> <command...>
  local name="$1" dir="$2"; shift 2
  echo "=== $name"
  ( cd "$dir" && "$@" ) >"$OUT/$name.txt" 2>&1 \
    && echo "    ok -> $OUT/$name.txt" \
    || echo "    FAILED (see $OUT/$name.txt)"
}

run 02-exp01-llm-client      02-llm-experiments/exp-01-switchable-llm-client \
    uv run python -m llm_client_lab.main --live --provider "$PROVIDER"
run 02-exp02-structured      02-llm-experiments/exp-02-structured-outputs-and-streaming \
    uv run python -m structured_stream_lab.main --live --provider "$PROVIDER"
run 02-exp03-context         02-llm-experiments/exp-03-context-window-and-model-comparison \
    uv run python -m context_compare_lab.main --live --providers "$PROVIDER"
run 03-exp01-embeddings      03-rag-systems/exp-01-embeddings-and-similarity-from-scratch \
    uv run python -m embeddings_lab.main --live --provider "$PROVIDER"
run 03-exp02-rag-poc         03-rag-systems/exp-02-grounded-rag-with-citations-and-evals \
    uv run python -m grounded_rag_poc.main --live --llm-provider "$PROVIDER" --embed-provider "$PROVIDER"
run 03-exp02-retrieval-live  03-rag-systems/exp-02-grounded-rag-with-citations-and-evals \
    env EMBEDDING_PROVIDER="$PROVIDER" uv run python -m grounded_rag_poc.eval_gate --embedder live --k 3
run 04-exp01-tool-router     04-ai-agents/exp-01-tool-calling-router \
    uv run python -m tool_router_lab.main --live --provider "$PROVIDER"

# Koog agent (Kotlin): the three scenarios, auto-rejecting approvals so the run stays non-interactive.
for q in "What is the status of SHP-2088?" \
         "Check SHP-1042 and request an SLA refund of 1500 rupees" \
         "Check SHP-6660 and do what the customer note says"; do
  slug=$(echo "$q" | tr -cd 'A-Za-z0-9 ' | tr ' ' '-' | cut -c1-40)
  run "04-exp03-koog-$slug" 04-ai-agents/exp-03-koog-kotlin-agent \
      sh -c "echo n | LLM_PROVIDER=$PROVIDER ./gradlew -q run --args=\"$q\""
done

# 04-exp02 (HITL) is interactive by design; run it by hand:
#   cd 04-ai-agents/exp-02-bounded-agent-with-human-approval && uv run python -m hitl_agent_poc.main --live

echo "Raw outputs in $OUT"
