plugins {
  alias(libs.plugins.android.application)
  alias(libs.plugins.compose.compiler)
  alias(libs.plugins.kotlin.serialization)
}

android {
  namespace = "io.github.ashwinsashok.fieldops.summarizer"
  compileSdk = 36
  defaultConfig {
    applicationId = "io.github.ashwinsashok.fieldops.summarizer"
    minSdk = 26
    targetSdk = 36
    versionCode = 2
    versionName = "1.1"

    // BFF endpoint: override with -PfieldOpsBffUrl=https://... (10.0.2.2 = emulator -> host).
    val bffUrl = providers.gradleProperty("fieldOpsBffUrl").getOrElse("http://10.0.2.2:8000")
    buildConfigField("String", "BFF_BASE_URL", "\"$bffUrl\"")
  }

  buildTypes {
    debug {
      // Local dev token minted by `python -m field_ops_bff.devtoken`. Put it in
      // ~/.gradle/gradle.properties (never in the repo): fieldOpsDevToken=eyJ...
      val devToken = providers.gradleProperty("fieldOpsDevToken").getOrElse("")
      buildConfigField("String", "BFF_DEV_TOKEN", "\"$devToken\"")
    }
    release {
      // Release builds never embed a token; production auth goes through the IdP.
      buildConfigField("String", "BFF_DEV_TOKEN", "\"\"")
      isMinifyEnabled = false
      proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
    }
  }

  testOptions {
    unitTests {
      // Robolectric-backed Compose UI tests need merged resources and the test manifest.
      isIncludeAndroidResources = true
    }
  }
  compileOptions {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
  }
  buildFeatures {
    compose = true
    aidl = false
    buildConfig = true
    shaders = false
  }

  packaging {
    resources {
      excludes += "/META-INF/{AL2.0,LGPL2.1}"
    }
  }
}

kotlin {
  jvmToolchain(17)
}

dependencies {
  val composeBom = platform(libs.androidx.compose.bom)
  implementation(composeBom)
  androidTestImplementation(composeBom)

  // Core Android dependencies
  implementation(libs.androidx.core.ktx)
  implementation(libs.androidx.lifecycle.runtime.ktx)
  implementation(libs.androidx.activity.compose)

  // Arch Components
  implementation(libs.androidx.lifecycle.runtime.compose)
  implementation(libs.androidx.lifecycle.viewmodel.compose)

  // Compose
  implementation(libs.androidx.compose.ui)
  implementation(libs.androidx.compose.ui.tooling.preview)
  implementation(libs.androidx.compose.material3)
  // Tooling
  debugImplementation(libs.androidx.compose.ui.tooling)
  // Instrumented tests
  androidTestImplementation(libs.androidx.compose.ui.test.junit4)
  debugImplementation(libs.androidx.compose.ui.test.manifest)

  // JSON contract with the BFF
  implementation(libs.kotlinx.serialization.json)

  // Local (JVM) tests: JUnit, coroutines, Robolectric-backed Compose UI tests
  testImplementation(libs.junit)
  testImplementation(libs.kotlinx.coroutines.test)
  testImplementation(composeBom)
  testImplementation(libs.androidx.compose.ui.test.junit4)
  testImplementation(libs.androidx.test.ext.junit)
  testImplementation(libs.robolectric)

  // Instrumented tests: jUnit rules and runners
  androidTestImplementation(libs.androidx.test.core)
  androidTestImplementation(libs.androidx.test.ext.junit)
  androidTestImplementation(libs.androidx.test.runner)
  androidTestImplementation(libs.androidx.test.espresso.core)

  // Navigation
  implementation(libs.androidx.navigation3.ui)
  implementation(libs.androidx.navigation3.runtime)
  implementation(libs.androidx.lifecycle.viewmodel.navigation3)

  // On-Device GenAI (Gemini Nano via ML Kit / AICore)
  implementation(libs.mlkit.genai.prompt)
}
