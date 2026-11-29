package io.github.ashwinsashok.fieldops.summarizer.data

import io.github.ashwinsashok.fieldops.summarizer.domain.CloudFallbackPort
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.util.UUID
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json

/**
 * Supplies a short-lived access token for the BFF.
 *
 * Production: backed by the enterprise IdP (AppAuth / Credential Manager), refreshing on expiry.
 * Debug builds: a dev token injected via `BuildConfig` (see README).
 * Returning `null` means "not signed in" and the adapter fails fast without a network call.
 */
fun interface AccessTokenProvider {
  suspend fun accessToken(): String?
}

/** Typed failure so the use case and UI can tell auth problems from transport problems. */
sealed class BffException(message: String, cause: Throwable? = null) : IOException(message, cause) {
  class NotSignedIn : BffException("No BFF access token; sign in required.")
  class Unauthorized(val status: Int) : BffException("BFF rejected credentials (HTTP $status).")
  class Http(val status: Int, detail: String) : BffException("BFF HTTP $status: $detail")
  class MalformedResponse(cause: Throwable) : BffException("Unexpected BFF response.", cause)
}

@Serializable
internal data class SummarizeRequestDto(
  @SerialName("note_text") val noteText: String,
)

@Serializable
internal data class SummarizeResponseDto(
  val summary: String,
  @SerialName("pii_redacted") val piiRedacted: Boolean = false,
  @SerialName("pii_categories") val piiCategories: Map<String, Int> = emptyMap(),
  @SerialName("correlation_id") val correlationId: String? = null,
)

/**
 * Calls the Field Ops BFF `POST /v1/summarize` (06-ai-system-architecture/poc-01).
 *
 * Contract (ADR-0005): the tenant comes from the bearer token, so the body carries only
 * `note_text`. PII redaction is enforced server-side; the client never opts out.
 *
 * `HttpURLConnection` keeps the dependency surface minimal for the lab; in a production app
 * this would be an OkHttp/Ktor client with an `Authenticator` for token refresh.
 */
class BffCloudFallbackAdapter(
  private val baseUrl: String,
  private val tokenProvider: AccessTokenProvider,
  private val connectTimeoutMs: Int = 5_000,
  private val readTimeoutMs: Int = 15_000,
  private val ioDispatcher: CoroutineDispatcher = Dispatchers.IO,
) : CloudFallbackPort {

  override suspend fun summarizeViaCloud(text: String): String =
    summarize(text).summary

  internal suspend fun summarize(text: String): SummarizeResponseDto {
    val token = tokenProvider.accessToken()?.takeIf { it.isNotBlank() }
      ?: throw BffException.NotSignedIn()

    return withContext(ioDispatcher) {
      val endpoint = URL("${baseUrl.trimEnd('/')}/v1/summarize")
      val body = JSON.encodeToString(SummarizeRequestDto.serializer(), SummarizeRequestDto(text))
      val conn = (endpoint.openConnection() as HttpURLConnection).apply {
        requestMethod = "POST"
        connectTimeout = connectTimeoutMs
        readTimeout = readTimeoutMs
        doOutput = true
        setRequestProperty("Content-Type", "application/json; charset=utf-8")
        setRequestProperty("Accept", "application/json")
        setRequestProperty("Authorization", "Bearer $token")
        setRequestProperty("X-Correlation-ID", "android-${UUID.randomUUID().toString().take(12)}")
      }
      try {
        conn.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
        val status = conn.responseCode
        val stream = if (status in 200..299) conn.inputStream else conn.errorStream
        val raw = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
        when {
          status == 401 || status == 403 -> throw BffException.Unauthorized(status)
          status !in 200..299 -> throw BffException.Http(status, raw.take(200))
        }
        try {
          JSON.decodeFromString(SummarizeResponseDto.serializer(), raw)
        } catch (e: SerializationException) {
          throw BffException.MalformedResponse(e)
        } catch (e: IllegalArgumentException) {
          throw BffException.MalformedResponse(e)
        }
      } finally {
        conn.disconnect()
      }
    }
  }

  private companion object {
    // Forward-compatible: new BFF response fields must not crash older app versions.
    val JSON = Json { ignoreUnknownKeys = true }
  }
}
