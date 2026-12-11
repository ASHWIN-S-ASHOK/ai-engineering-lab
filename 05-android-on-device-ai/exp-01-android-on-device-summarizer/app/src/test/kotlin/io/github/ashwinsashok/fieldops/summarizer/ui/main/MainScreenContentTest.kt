package io.github.ashwinsashok.fieldops.summarizer.ui.main

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextReplacement
import androidx.test.ext.junit.runners.AndroidJUnit4
import io.github.ashwinsashok.fieldops.summarizer.domain.InferenceRoute
import io.github.ashwinsashok.fieldops.summarizer.domain.OnDeviceStatus
import io.github.ashwinsashok.fieldops.summarizer.domain.SummaryResult
import io.github.ashwinsashok.fieldops.summarizer.ui.theme.OnDeviceSummarizerTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config

/**
 * Compose UI tests for the stateless [MainScreenContent], run on the JVM via Robolectric so
 * they execute in CI's `testDebugUnitTest` without an emulator.
 */
@RunWith(AndroidJUnit4::class)
// Robolectric defaults to a 320x470dp screen; use a typical phone so layout matches real use.
// Content is in a verticalScroll, so tests still scroll to nodes before asserting or clicking.
@Config(sdk = [35], qualifiers = "w411dp-h891dp")
class MainScreenContentTest {

  @get:Rule val compose = createComposeRule()

  private fun render(
    state: SummarizerUiState,
    onNote: (String) -> Unit = {},
    onSummarize: () -> Unit = {},
    onDownload: () -> Unit = {},
  ) = compose.setContent {
    OnDeviceSummarizerTheme {
      MainScreenContent(
        state = state,
        onNoteChanged = onNote,
        onAllowCloudChanged = {},
        onOnlineChanged = {},
        onDownloadClick = onDownload,
        onSummarizeClick = onSummarize,
        onRefreshStatusClick = {},
      )
    }
  }

  @Test
  fun shows_route_and_summary_when_result_present() {
    render(
      SummarizerUiState(
        deviceStatus = OnDeviceStatus.AVAILABLE,
        result = SummaryResult("Dock B handoff before 17:00.", InferenceRoute.CLOUD_FALLBACK, 87),
      )
    )
    compose.onNodeWithTag(TestTags.RESULT_CARD).performScrollTo().assertIsDisplayed()
    compose.onNodeWithText("Route: CLOUD_FALLBACK (87 ms)").assertIsDisplayed()
    compose.onNodeWithText("Dock B handoff before 17:00.").assertIsDisplayed()
  }

  @Test
  fun download_button_only_when_model_is_downloadable() {
    var downloads = 0
    render(SummarizerUiState(deviceStatus = OnDeviceStatus.DOWNLOADABLE), onDownload = { downloads++ })
    compose.onNodeWithTag(TestTags.DOWNLOAD_BUTTON).performScrollTo().performClick()
    assertEquals(1, downloads)
  }

  @Test
  fun summarize_button_disabled_while_summarizing() {
    render(SummarizerUiState(isSummarizing = true))
    compose.onNodeWithTag(TestTags.SUMMARIZE_BUTTON).performScrollTo().assertIsNotEnabled()
    compose.onNodeWithText("Summarizing...").assertIsDisplayed()
  }

  @Test
  fun forwards_text_edits_and_clicks() {
    var latest = ""
    var clicks = 0
    render(SummarizerUiState(), onNote = { latest = it }, onSummarize = { clicks++ })
    compose.onNodeWithTag(TestTags.NOTE_INPUT).performTextReplacement("SHP-7 late")
    compose.onNodeWithTag(TestTags.SUMMARIZE_BUTTON).performScrollTo().performClick()
    assertEquals("SHP-7 late", latest)
    assertEquals(1, clicks)
  }

  @Test
  fun shows_error_message() {
    render(SummarizerUiState(errorMessage = "Please enter a field note to summarize."))
    compose.onNodeWithText("Please enter a field note to summarize.").performScrollTo().assertIsDisplayed()
  }
}
