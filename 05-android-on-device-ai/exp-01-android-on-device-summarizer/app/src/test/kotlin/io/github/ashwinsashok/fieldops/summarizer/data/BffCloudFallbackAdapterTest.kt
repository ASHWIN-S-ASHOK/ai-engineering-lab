package io.github.ashwinsashok.fieldops.summarizer.data

import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Before
import org.junit.Test

/** Contract tests against the BFF `/v1/summarize` API (ADR-0005), using a local JDK server. */
class BffCloudFallbackAdapterTest {

  private lateinit var server: HttpServer
  private var reply: Pair<Int, String> = 200 to """{"summary":"ok"}"""
  private var seenAuth = ""
  private var seenCorrelationId = ""
  private var seenBody = ""

  @Before
  fun start() {
    server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
    server.createContext("/v1/summarize") { exchange ->
      seenAuth = exchange.requestHeaders.getFirst("Authorization").orEmpty()
      seenCorrelationId = exchange.requestHeaders.getFirst("X-Correlation-ID").orEmpty()
      seenBody = exchange.requestBody.bufferedReader(Charsets.UTF_8).readText()
      val bytes = reply.second.toByteArray(Charsets.UTF_8)
      exchange.sendResponseHeaders(reply.first, bytes.size.toLong())
      exchange.responseBody.use { it.write(bytes) }
    }
    server.start()
  }

  @After
  fun stop() = server.stop(0)

  private fun adapter(token: String? = "dev-token") = BffCloudFallbackAdapter(
    baseUrl = "http://127.0.0.1:${server.address.port}",
    tokenProvider = { token },
  )

  @Test
  fun sends_bearer_token_and_only_note_text_then_parses_summary() = runTest {
    reply = 200 to """
      {"summary":"SHP-1042 delayed 18h; replacement ready.","pii_redacted":true,
       "pii_categories":{"PHONE":1},"correlation_id":"android-x","future_field":42}
    """.trimIndent()

    val result = adapter().summarize("Line 1 \"quoted\"\nCall +91 98765 43210")

    assertEquals("Bearer dev-token", seenAuth)
    assertTrue(seenCorrelationId.startsWith("android-"))
    val body = Json.parseToJsonElement(seenBody).jsonObject
    assertEquals(setOf("note_text"), body.keys) // tenant comes from the token, not the body
    assertEquals("Line 1 \"quoted\"\nCall +91 98765 43210", body["note_text"]!!.jsonPrimitive.content)
    assertEquals("SHP-1042 delayed 18h; replacement ready.", result.summary)
    assertTrue(result.piiRedacted)
    assertEquals(mapOf("PHONE" to 1), result.piiCategories)
  }

  @Test
  fun missing_token_fails_fast_without_network_call() = runTest {
    try {
      adapter(token = null).summarizeViaCloud("note")
      fail("expected NotSignedIn")
    } catch (e: BffException.NotSignedIn) {
      assertFalse("no request should be sent", seenBody.isNotEmpty())
    }
  }

  @Test
  fun maps_401_to_unauthorized() = runTest {
    reply = 401 to """{"detail":"Token expired."}"""
    try {
      adapter().summarizeViaCloud("note")
      fail("expected Unauthorized")
    } catch (e: BffException.Unauthorized) {
      assertEquals(401, e.status)
    }
  }

  @Test
  fun maps_5xx_to_http_error_and_bad_json_to_malformed() = runTest {
    reply = 503 to """{"detail":"Upstream model provider unavailable; retry later."}"""
    try {
      adapter().summarizeViaCloud("note")
      fail("expected Http")
    } catch (e: BffException.Http) {
      assertEquals(503, e.status)
    }

    reply = 200 to """{"not_summary":true}"""
    try {
      adapter().summarizeViaCloud("note")
      fail("expected MalformedResponse")
    } catch (_: BffException.MalformedResponse) {
    }
  }
}
