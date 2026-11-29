package io.github.ashwinsashok.fieldops.summarizer

import android.app.Application

class FieldOpsApp : Application() {
  val container: AppContainer by lazy { AppContainer() }
}
