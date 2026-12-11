package io.github.ashwinsashok.fieldops.summarizer.ui.main

import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.ext.junit.runners.AndroidJUnit4
import io.github.ashwinsashok.fieldops.summarizer.domain.CloudFallbackPort
import io.github.ashwinsashok.fieldops.summarizer.domain.DownloadEvent
import io.github.ashwinsashok.fieldops.summarizer.domain.OnDeviceAiPort
import io.github.ashwinsashok.fieldops.summarizer.domain.OnDeviceStatus
import io.github.ashwinsashok.fieldops.summarizer.ui.theme.OnDeviceSummarizerTheme
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.emptyFlow
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

/**
 * On-device end-to-end UI test: real ViewModel + use case, fake ports. Runs on an emulator or
 * device with `./gradlew connectedDebugAndroidTest`.
 */
@RunWith(AndroidJUnit4::class)
class MainScreenTest {

  @get:Rule val compose = createComposeRule()

  @Test
  fun unavailable_nano_routes_to_cloud_and_renders_result() {
    val vm = MainScreenViewModel(
      onDevicePort = object : OnDeviceAiPort {
        override suspend fun checkStatus() = OnDeviceStatus.UNAVAILABLE
        override fun downloadModel(): Flow<DownloadEvent> = emptyFlow()
        override suspend fun summarizeOnDevice(text: String) = error("not available")
        override fun close() = Unit
      },
      cloudPort = CloudFallbackPort { "Cloud: SHP-1042 delayed 18h." },
    )
    compose.setContent {
      OnDeviceSummarizerTheme {
        val state by vm.uiState.collectAsState()
        MainScreenContent(
          state = state,
          onNoteChanged = vm::onNoteChanged,
          onAllowCloudChanged = vm::onAllowCloudFallbackChanged,
          onOnlineChanged = vm::onOnlineChanged,
          onDownloadClick = vm::downloadOnDeviceModel,
          onSummarizeClick = vm::summarize,
          onRefreshStatusClick = vm::refreshDeviceStatus,
        )
      }
    }

    compose.onNodeWithTag(TestTags.SUMMARIZE_BUTTON).performScrollTo().performClick()
    compose.waitUntil(timeoutMillis = 5_000) {
      compose.onAllNodesWithTag(TestTags.RESULT_CARD).fetchSemanticsNodes().isNotEmpty()
    }
    compose.onNodeWithTag(TestTags.RESULT_CARD).performScrollTo()
    compose.onNodeWithText("Cloud: SHP-1042 delayed 18h.").assertIsDisplayed()
  }
}
