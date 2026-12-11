plugins {
  alias(libs.plugins.kotlin.jvm)
  alias(libs.plugins.kotlin.serialization)
  application
}

kotlin {
  jvmToolchain(21)
}

dependencies {
  // Koog 1.4.0 stable: agents core, tools, event handler, OpenAI / Anthropic / Ollama clients.
  implementation(libs.koog.agents)
  runtimeOnly(libs.logback.classic)

  testImplementation(kotlin("test"))
  testImplementation(libs.koog.agents.test)
  testImplementation(libs.kotlinx.coroutines.test)
}

application {
  mainClass.set("io.github.ashwinsashok.fieldops.koog.MainKt")
}

tasks.test {
  useJUnitPlatform()
  testLogging {
    events("passed", "failed", "skipped")
    exceptionFormat = org.gradle.api.tasks.testing.logging.TestExceptionFormat.FULL
  }
}

// Let the CLI's supervisor prompt read from the terminal.
tasks.named<JavaExec>("run") {
  standardInput = System.`in`
}
