package com.example.ondevicesummarizer.data

import com.example.ondevicesummarizer.domain.CloudFallbackPort
import com.example.ondevicesummarizer.domain.DownloadEvent
import com.example.ondevicesummarizer.domain.OnDeviceAiPort
import com.example.ondevicesummarizer.domain.OnDeviceStatus
import com.google.mlkit.genai.common.DownloadStatus
import com.google.mlkit.genai.common.FeatureStatus
import com.google.mlkit.genai.prompt.GenerateContentRequest
import com.google.mlkit.genai.prompt.Generation
import com.google.mlkit.genai.prompt.GenerativeModel
import com.google.mlkit.genai.prompt.TextPart
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.withContext

/**
 * Adapter wrapping Google ML Kit GenAI Prompt API (Gemini Nano via Android AICore).
 */
class MlKitGenAiPromptAdapter(
  private val modelProvider: () -> GenerativeModel = { Generation.getClient() },
) : OnDeviceAiPort {
  private val model: GenerativeModel by lazy { modelProvider() }

  override suspend fun checkStatus(): OnDeviceStatus {
    return when (model.checkStatus()) {
      FeatureStatus.AVAILABLE -> OnDeviceStatus.AVAILABLE
      FeatureStatus.DOWNLOADABLE -> OnDeviceStatus.DOWNLOADABLE
      FeatureStatus.DOWNLOADING -> OnDeviceStatus.DOWNLOADING
      else -> OnDeviceStatus.UNAVAILABLE
    }
  }

  override fun downloadModel(): Flow<DownloadEvent> {
    return model.download()
      .map { status ->
        when (status) {
          is DownloadStatus.DownloadStarted -> DownloadEvent.Started
          is DownloadStatus.DownloadProgress -> DownloadEvent.Progress(status.totalBytesDownloaded)
          DownloadStatus.DownloadCompleted -> DownloadEvent.Completed
          is DownloadStatus.DownloadFailed ->
            DownloadEvent.Failed(status.e.message ?: "Model download failed")
        }
      }
      .catch { throwable ->
        emit(DownloadEvent.Failed(throwable.message ?: "Unexpected download error"))
      }
  }

  override suspend fun summarizeOnDevice(text: String): String {
    val prompt =
      "Summarize the following logistics field note into one concise action-oriented bullet:\n\n$text"
    val request = GenerateContentRequest.Builder(TextPart(prompt))
      .apply {
        temperature = 0.2f
        topK = 16
      }
      .build()
    val response = model.generateContent(request)
    return response.candidates.firstOrNull()?.text.orEmpty()
  }

  override fun close() {
    model.close()
  }
}

/**
 * HTTP adapter calling the Capstone FastAPI BFF ``POST /v1/summarize`` endpoint.
 * Defaults to ``http://10.0.2.2:8000`` for Android Emulator -> host localhost routing.
 */
class HttpBffCloudFallbackAdapter(
  private val baseUrl: String = "http://10.0.2.2:8000",
  private val tenantId: String = "default",
  private val connectTimeoutMs: Int = 5_000,
  private val readTimeoutMs: Int = 15_000,
  private val ioDispatcher: CoroutineDispatcher = Dispatchers.IO,
) : CloudFallbackPort {

  override suspend fun summarizeViaCloud(text: String): String = withContext(ioDispatcher) {
    val endpoint = "${baseUrl.trimEnd('/')}/v1/summarize"
    val correlationId = "android-${UUID.randomUUID().toString().take(8)}"
    val body =
      """{"note_text":"${escapeJson(text)}","tenant_id":"${escapeJson(tenantId)}","redact_pii":true}"""

    val conn = (URL(endpoint).openConnection() as HttpURLConnection).apply {
      requestMethod = "POST"
      connectTimeout = connectTimeoutMs
      readTimeout = readTimeoutMs
      doOutput = true
      setRequestProperty("Content-Type", "application/json; charset=utf-8")
      setRequestProperty("X-Correlation-ID", correlationId)
    }

    try {
      conn.outputStream.use { out ->
        out.write(body.toByteArray(Charsets.UTF_8))
      }
      val status = conn.responseCode
      val stream = if (status in 200..299) conn.inputStream else conn.errorStream
      val rawResponse = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
      if (status !in 200..299) {
        error("BFF HTTP $status: $rawResponse")
      }
      extractJsonStringField(rawResponse, "summary")
        ?: error("BFF response missing 'summary' field")
    } finally {
      conn.disconnect()
    }
  }

  private fun escapeJson(value: String): String = buildString(value.length) {
    for (ch in value) {
      when (ch) {
        '\\' -> append("\\\\")
        '"' -> append("\\\"")
        '\n' -> append("\\n")
        '\r' -> append("\\r")
        '\t' -> append("\\t")
        else -> append(ch)
      }
    }
  }

  private fun extractJsonStringField(json: String, field: String): String? {
    val match = Regex(""""$field"\s*:\s*"((?:\\.|[^"\\])*)"""").find(json) ?: return null
    return match.groupValues[1]
      .replace("\\\"", "\"")
      .replace("\\n", "\n")
      .replace("\\r", "\r")
      .replace("\\t", "\t")
      .replace("\\\\", "\\")
  }
}

/**
 * Offline deterministic fallback adapter useful for Compose previews without a running BFF.
 */
class DemoCloudFallbackAdapter : CloudFallbackPort {
  override suspend fun summarizeViaCloud(text: String): String {
    val condensed = text.replace(Regex("\\s+"), " ").trim()
    val snippet = if (condensed.length <= 140) condensed else condensed.take(137) + "..."
    return "[Cloud BFF Summary] $snippet"
  }
}
