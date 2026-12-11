package io.github.ashwinsashok.fieldops.koog

import ai.koog.prompt.executor.clients.anthropic.AnthropicClientSettings
import ai.koog.prompt.executor.clients.anthropic.AnthropicLLMClient
import ai.koog.prompt.executor.clients.openai.OpenAIClientSettings
import ai.koog.prompt.executor.clients.openai.OpenAILLMClient
import ai.koog.prompt.executor.llms.MultiLLMPromptExecutor
import ai.koog.prompt.executor.model.PromptExecutor
import ai.koog.prompt.executor.ollama.client.OllamaClient
import ai.koog.prompt.llm.LLMCapability
import ai.koog.prompt.llm.LLMProvider
import ai.koog.prompt.llm.LLModel
import kotlinx.coroutines.runBlocking

/**
 * Live CLI. Provider and model come from the environment, mirroring the Python labs:
 *
 *   LLM_PROVIDER=openai    OPENAI_API_KEY=...    [OPENAI_MODEL=gpt-5.4-mini]
 *   LLM_PROVIDER=anthropic ANTHROPIC_API_KEY=... [ANTHROPIC_MODEL=claude-haiku-5-5]
 *   LLM_PROVIDER=gemini    GEMINI_API_KEY=...    [GEMINI_MODEL=gemini-3.5-flash]  (OpenAI-compatible endpoint)
 *   LLM_PROVIDER=ollama                          [OLLAMA_MODEL=llama3.1]
 *
 *   ./gradlew run --args="Check SHP-1042 and request an SLA refund of 1500 rupees"
 */
fun main(args: Array<String>) = runBlocking {
  val request = args.joinToString(" ").ifBlank {
    "Check SHP-1042. It is late: request an SLA refund of ₹1500 for the customer."
  }
  val (executor, model) = liveExecutor(System.getenv())
  val ledger = OperationsLedger()
  val approvals = ApprovalQueue(ledger)

  println("provider=${model.provider.id} model=${model.id}\n> $request\n")
  val outcome = FieldOpsAgent(executor, model, ledger, approvals).run(request, requestedBy = "agent:cli")

  outcome.audit.forEach { println("  [${it.kind}] ${it.tool} ${it.detail}") }
  println("\nAgent: ${outcome.answer}\n")

  // The human half of the loop: deliberately outside the agent.
  for (item in outcome.pendingApprovals) {
    print("Supervisor: approve ${item.actionId} (₹${item.amountInr} for ${item.trackingId})? [y/N] ")
    if (readlnOrNull()?.trim()?.lowercase() == "y") {
      println("  -> ${approvals.approve(item.actionId, reviewer = "supervisor:cli")}")
    } else {
      println("  -> ${approvals.reject(item.actionId, reviewer = "supervisor:cli").status}")
    }
  }
  println("Refunds issued: ${ledger.refunds}")
}

private val CHAT_TOOLS = listOf(
  LLMCapability.Temperature,
  LLMCapability.Tools,
  LLMCapability.Completion,
)

internal fun liveExecutor(env: Map<String, String>): Pair<PromptExecutor, LLModel> {
  fun key(name: String) = env[name]?.takeIf { it.isNotBlank() } ?: error("$name is not set")

  return when (val provider = env["LLM_PROVIDER"] ?: "openai") {
    "openai" -> {
      val model = LLModel(
        LLMProvider.OpenAI,
        env["OPENAI_MODEL"] ?: "gpt-5.4-mini",
        CHAT_TOOLS + LLMCapability.OpenAIEndpoint.Completions,
      )
      MultiLLMPromptExecutor(LLMProvider.OpenAI to OpenAILLMClient(key("OPENAI_API_KEY"))) to model
    }
    "gemini" -> {
      // Koog's native Google client is beta-only in 1.4.0, so use Gemini's OpenAI-compatible
      // endpoint through the stable OpenAI client.
      val model = LLModel(
        LLMProvider.OpenAI,
        env["GEMINI_MODEL"] ?: "gemini-3.5-flash",
        CHAT_TOOLS + LLMCapability.OpenAIEndpoint.Completions,
      )
      val settings = OpenAIClientSettings(
        baseUrl = "https://generativelanguage.googleapis.com",
        chatCompletionsPath = "v1beta/openai/chat/completions",
      )
      MultiLLMPromptExecutor(LLMProvider.OpenAI to OpenAILLMClient(key("GEMINI_API_KEY"), settings)) to model
    }
    "anthropic" -> {
      val id = env["ANTHROPIC_MODEL"] ?: "claude-haiku-5-5"
      val model = LLModel(LLMProvider.Anthropic, id, CHAT_TOOLS)
      // Koog maps LLModel -> wire model ID; register custom IDs explicitly.
      val settings = AnthropicClientSettings(modelVersionsMap = mapOf(model to id))
      MultiLLMPromptExecutor(LLMProvider.Anthropic to AnthropicLLMClient(key("ANTHROPIC_API_KEY"), settings)) to model
    }
    "ollama" -> {
      val model = LLModel(LLMProvider.Ollama, env["OLLAMA_MODEL"] ?: "llama3.1", CHAT_TOOLS)
      val baseUrl = env["OLLAMA_BASE_URL"] ?: "http://localhost:11434"
      MultiLLMPromptExecutor(LLMProvider.Ollama to OllamaClient(baseUrl)) to model
    }
    else -> error("Unsupported LLM_PROVIDER=$provider (openai | anthropic | gemini | ollama)")
  }
}
