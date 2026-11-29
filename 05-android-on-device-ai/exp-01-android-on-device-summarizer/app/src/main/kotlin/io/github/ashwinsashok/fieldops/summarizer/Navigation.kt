package io.github.ashwinsashok.fieldops.summarizer

import androidx.compose.runtime.Composable
import androidx.navigation3.runtime.entryProvider
import androidx.navigation3.runtime.rememberNavBackStack
import androidx.navigation3.ui.NavDisplay
import io.github.ashwinsashok.fieldops.summarizer.ui.main.MainScreen

@Composable
fun MainNavigation(container: AppContainer) {
  val backStack = rememberNavBackStack(Main)

  NavDisplay(
    backStack = backStack,
    onBack = { backStack.removeLastOrNull() },
    entryProvider =
      entryProvider {
        entry<Main> {
          MainScreen(container = container)
        }
      },
  )
}
