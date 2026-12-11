package io.github.ashwinsashok.fieldops.koog

import ai.koog.prompt.llm.LLMCapability
import ai.koog.prompt.llm.LLMProvider
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertTrue

/** Provider wiring for live mode. No network: only executor/model construction is checked. */
class LiveConfigTest {

  @Test
  fun `defaults match the repo-wide model registry`() {
    assertEquals("gpt-5.4-mini", liveExecutor(mapOf("OPENAI_API_KEY" to "k")).second.id)
    assertEquals(
      "claude-haiku-5-5",
      liveExecutor(mapOf("LLM_PROVIDER" to "anthropic", "ANTHROPIC_API_KEY" to "k")).second.id,
    )
    assertEquals(
      "gemini-3.5-flash",
      liveExecutor(mapOf("LLM_PROVIDER" to "gemini", "GEMINI_API_KEY" to "k")).second.id,
    )
    assertEquals("llama3.1", liveExecutor(mapOf("LLM_PROVIDER" to "ollama")).second.id)
  }

  @Test
  fun `every live model declares tool support`() {
    val envs = listOf(
      mapOf("OPENAI_API_KEY" to "k"),
      mapOf("LLM_PROVIDER" to "anthropic", "ANTHROPIC_API_KEY" to "k"),
      mapOf("LLM_PROVIDER" to "gemini", "GEMINI_API_KEY" to "k"),
      mapOf("LLM_PROVIDER" to "ollama"),
    )
    envs.forEach { env -> assertTrue(liveExecutor(env).second.supports(LLMCapability.Tools), env.toString()) }
  }

  @Test
  fun `gemini goes through the stable OpenAI-compatible client`() {
    val model = liveExecutor(mapOf("LLM_PROVIDER" to "gemini", "GEMINI_API_KEY" to "k")).second
    assertEquals(LLMProvider.OpenAI, model.provider)
    assertTrue(model.supports(LLMCapability.OpenAIEndpoint.Completions))
  }

  @Test
  fun `missing key and unknown provider fail fast`() {
    assertFailsWith<IllegalStateException> { liveExecutor(mapOf("LLM_PROVIDER" to "openai")) }
    assertFailsWith<IllegalStateException> { liveExecutor(mapOf("LLM_PROVIDER" to "bard")) }
  }
}
