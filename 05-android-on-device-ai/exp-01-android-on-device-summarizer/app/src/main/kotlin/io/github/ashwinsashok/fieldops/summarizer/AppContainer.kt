package io.github.ashwinsashok.fieldops.summarizer

import io.github.ashwinsashok.fieldops.summarizer.data.AccessTokenProvider
import io.github.ashwinsashok.fieldops.summarizer.data.BffCloudFallbackAdapter
import io.github.ashwinsashok.fieldops.summarizer.data.MlKitGenAiPromptAdapter
import io.github.ashwinsashok.fieldops.summarizer.domain.CloudFallbackPort
import io.github.ashwinsashok.fieldops.summarizer.domain.OnDeviceAiPort

/**
 * Manual DI root. Small enough that Hilt would be ceremony; swap in Hilt/Koin when the
 * graph grows (auth session, repositories, WorkManager).
 */
class AppContainer(
  bffBaseUrl: String = BuildConfig.BFF_BASE_URL,
  tokenProvider: AccessTokenProvider = DevTokenProvider(BuildConfig.BFF_DEV_TOKEN),
) {
  /** A new client per ViewModel: ML Kit's GenerativeModel is closed in onCleared(). */
  fun newOnDeviceAi(): OnDeviceAiPort = MlKitGenAiPromptAdapter()

  val cloudFallback: CloudFallbackPort =
    BffCloudFallbackAdapter(baseUrl = bffBaseUrl, tokenProvider = tokenProvider)
}

/**
 * Debug-only token source. Release builds compile with an empty token, so the cloud route
 * fails fast with NotSignedIn and the use case falls back to the offline summary.
 */
private class DevTokenProvider(private val token: String) : AccessTokenProvider {
  override suspend fun accessToken(): String? = token.ifBlank { null }
}
