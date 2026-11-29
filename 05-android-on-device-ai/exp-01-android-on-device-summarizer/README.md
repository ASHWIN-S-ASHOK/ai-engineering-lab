# Experiment 01: Android On-Device GenAI Summarizer (Gemini Nano / ML Kit)

**Classification:** `Experiment`  
**Track:** `05-android-on-device-ai`  
**Status:** `Active`  
**Last Updated:** `2026-11-29`

---

## 1. Problem Statement

Enterprise Android field applications (logistics handhelds, driver apps, retail store tablets) frequently operate in connectivity dead zones and handle sensitive operational notes. However, hardware support for on-device **Gemini Nano** via **AICore** varies across a mixed Android fleet.

This experiment demonstrates how to integrate `com.google.mlkit:genai-prompt` cleanly using **MVVM + Clean Architecture** so the app runs locally on supported devices (`FeatureStatus.AVAILABLE`), streams model downloads (`DOWNLOADABLE`), and degrades gracefully when unavailable or offline.

---

## 2. Relevant Technical Concepts

- **Three-Layer On-Device Stack:**
  1. **Gemini Nano:** Lightweight on-device foundation model.
  2. **Android AICore:** System service managing shared model weights, hardware NPU/GPU scheduling, and app isolation.
  3. **ML Kit GenAI Prompt API (`com.google.mlkit:genai-prompt:1.0.0-beta5`):** Kotlin coroutine/Flow client (`Generation.getClient()`, `checkStatus()`, `download()`, `generateContent()`, `.close()`), requiring `minSdk 26+`.
- **Hybrid Edge–Cloud Routing ([ADR-0004](../../06-ai-system-architecture/adr-0004-android-hybrid-edge-cloud-routing.md)):** Never couple `ViewModel` directly to `GenerativeModel`; isolate it behind `OnDeviceAiPort` and route through `HybridSummarizerUseCase`.

---

## 3. Objectives & Success Criteria

- [x] Integrate `com.google.mlkit:genai-prompt:1.0.0-beta5` behind a Clean Architecture `OnDeviceAiPort` interface.
- [x] Implement `HybridSummarizerUseCase` routing across `ON_DEVICE_GEMINI_NANO`, `CLOUD_FALLBACK`, and `OFFLINE_EXTRACTIVE_FALLBACK` (respecting privacy policy toggles).
- [x] Build a Jetpack Compose Material 3 UI (`MainScreen.kt`) with AICore status, download progress, privacy/network simulation toggles, and route latency display.
- [x] Verify routing and ViewModel lifecycle (`.close()` on `onCleared()`) with JVM unit tests (`./gradlew test`).
- [x] Authenticated, typed BFF contract with Robolectric Compose UI tests in CI.

---

## 4. Prerequisites & Setup

- Android SDK (`compileSdk 36`, `minSdk 26`) and JDK 17+ (run via Gradle wrapper `./gradlew`).
- Physical Gemini Nano / AICore testing requires a supported Android device; JVM unit tests run offline using fake ports.

```bash
cd 05-android-on-device-ai/exp-01-android-on-device-summarizer
./gradlew test
```

---

## 5. Solution Design & Architecture

See [ADR-0004](../../06-ai-system-architecture/adr-0004-android-hybrid-edge-cloud-routing.md) for the full options analysis.

```mermaid
flowchart LR
    UI["Jetpack Compose MainScreen"] --> VM["MainScreenViewModel"]
    VM --> UC["HybridSummarizerUseCase"]
    UC -->|"checkStatus() == AVAILABLE"| Edge["OnDeviceAiPort (MlKitGenAiPromptAdapter)"]
    UC -->|"UNAVAILABLE & online & allowed"| Cloud["CloudFallbackPort (BFF Adapter)"]
    UC -->|"Offline or cloud disallowed"| Local["Offline Extractive Fallback"]
```

---

## 6. Connecting to the BFF

```bash
# 1. Run the BFF on your machine (06-ai-system-architecture/poc-01-field-ops-ai-bff)
# 2. Mint a field_agent dev token and give it to Gradle (never commit it):
echo "fieldOpsDevToken=$(cd ../../06-ai-system-architecture/poc-01-field-ops-ai-bff && \
  uv run python -m field_ops_bff.devtoken --sub android-dev --tenant tenant-alpha --role field_agent)" \
  >> ~/.gradle/gradle.properties
# 3. Optional: point at a deployed BFF instead of the emulator host
./gradlew installDebug -PfieldOpsBffUrl=https://field-ops-bff-xxxx.a.run.app
```

| Concern | Implementation |
| --- | --- |
| Auth | `AccessTokenProvider` → `Authorization: Bearer`. Debug builds read a dev token from `BuildConfig`; release builds embed none (production: IdP via AppAuth / Credential Manager) |
| Tenant | Not sent. The BFF derives it from the token (ADR-0005) |
| Wire format | `kotlinx.serialization` DTOs, `ignoreUnknownKeys` for forward compatibility (replaces the original regex JSON parsing) |
| Errors | Typed `BffException` (`NotSignedIn`, `Unauthorized`, `Http`, `MalformedResponse`). Any failure falls through to the offline extractive summary |
| Transport security | Release: HTTPS only. Debug: cleartext only to `10.0.2.2` / `localhost` (`src/debug/res/xml/network_security_config.xml`) |
| Data at rest | `allowBackup=false` plus `data_extraction_rules.xml` excluding cloud backup **and** device-to-device transfer (field notes may hold customer PII) |

---

## 7. Running & Testing

```bash
./gradlew testDebugUnitTest            # JVM: unit + Robolectric Compose UI tests (runs in CI)
./gradlew connectedDebugAndroidTest    # emulator/device: end-to-end ViewModel + UI test
```

| Suite | Tests | What it covers |
| --- | --- | --- |
| `BffCloudFallbackAdapterTest` | 4 | Bearer header, body is exactly `{note_text}`, JSON escaping, unknown-field tolerance, 401 → `Unauthorized`, 5xx → `Http`, bad JSON → `MalformedResponse`, no network call without a token |
| `HybridSummarizerUseCaseTest` | 4 | On-device / cloud / offline routing and privacy toggle |
| `MainScreenViewModelTest` | 2 | Download Flow state, `close()` on `onCleared()` |
| `MainScreenContentTest` (Robolectric) | 5 | Result card, download button visibility, disabled state while summarizing, input/click forwarding, error text |
| `MainScreenTest` (instrumented) | 1 | Real ViewModel + use case with fake ports: Nano unavailable → cloud route rendered |

Physical Gemini Nano inference still needs supported AICore hardware (recent Pixel / Galaxy flagships). It isn't exercised in CI.

---

## 8. Limitations & Known Issues

- **Connectivity toggle is simulated.** The "Network Connectivity Available" switch demonstrates the policy. A production build would observe `ConnectivityManager.NetworkCallback`.
- **`HttpURLConnection`** keeps dependencies minimal. A production client would use OkHttp/Ktor with an `Authenticator` for token refresh and certificate pinning for the BFF host.
- **Manual DI (`AppContainer`).** Fine at this size. Move to Hilt once auth sessions and repositories arrive.

---

## 8. What I Learned

- Treating Gemini Nano availability as a runtime state machine (`AVAILABLE` / `DOWNLOADABLE` / `UNAVAILABLE`) rather than assuming hardware presence prevents crashes across heterogeneous Android fleets.
- Keeping `MlKitGenAiPromptAdapter` behind `OnDeviceAiPort` preserves fast JVM unit testing of AI routing and privacy gates.

---

## 9. Possible Next Experiments

1. Supervisor approval screen: list `/v1/agent/approvals/pending` and approve with biometric confirmation (`BiometricPrompt`) bound to the `supervisor` token.
2. Measure on-device vs. cloud latency and battery on real hardware (Macrobenchmark + `BatteryManager`) and add the numbers to `RESULTS.md`.
3. Real IdP sign-in (AppAuth + PKCE) replacing the dev token.
