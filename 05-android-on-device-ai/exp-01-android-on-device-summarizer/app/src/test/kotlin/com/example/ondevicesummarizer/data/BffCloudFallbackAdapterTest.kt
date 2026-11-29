package com.example.ondevicesummarizer.data

import com.sun.net.httpserver.HttpServer
import java.net.InetSocketAddress
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class BffCloudFallbackAdapterTest {

  @Test
  fun posts_expected_payload_and_parses_summary_from_bff() = runTest {
    var seenMethod = ""
    var seenPath = ""
    var seenCorrelationId = ""
    var seenBody = ""

    val server = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0)
    server.createContext("/v1/summarize") { exchange ->
      seenMethod = exchange.requestMethod
      seenPath = exchange.requestURI.path
      seenCorrelationId = exchange.requestHeaders.getFirst("X-Correlation-ID").orEmpty()
      seenBody = exchange.requestBody.bufferedReader(Charsets.UTF_8).readText()
      val reply = """{"summary":"SHP-1042 delayed 18h; replacement ready.","pii_redacted":true}"""
      val bytes = reply.toByteArray(Charsets.UTF_8)
      exchange.sendResponseHeaders(200, bytes.size.toLong())
      exchange.responseBody.use { it.write(bytes) }
    }
    server.start()

    try {
      val port = server.address.port
      val adapter = HttpBffCloudFallbackAdapter(
        baseUrl = "http://127.0.0.1:$port",
        tenantId = "ops-1",
      )
      val summary = adapter.summarizeViaCloud("Line 1 \"quoted\"\nLine 2")

      assertEquals("POST", seenMethod)
      assertEquals("/v1/summarize", seenPath)
      assertTrue(seenCorrelationId.startsWith("android-"))
      assertTrue(seenBody.contains(""""tenant_id":"ops-1""""))
      assertTrue(seenBody.contains(""""redact_pii":true"""))
      assertEquals("SHP-1042 delayed 18h; replacement ready.", summary)
    } finally {
      server.stop(0)
    }
  }
}
