# Android onboarding flow: the eleven steps mapped to today's code

Base commit `4864226`, 2026-12-07. Legend: **Exists**, **Partial**, **Missing**. Design only. Paths are under
`android/app/src/main/java/com/jarvis/local/` unless stated.

## Step map

| # | Brief step | Status | What exists | Gap | Minimal change |
|---|---|---|---|---|---|
| 1 | Welcome | Exists | `SetupGuide.Step.WELCOME` and `SetupActivity.kt` ("Set up this phone"); shown on a fresh install only (`MainActivity.kt:898-906`, key `setup_guide_shown`) | Copy is permission-centred, not a product welcome | Reword through the branding resources |
| 2 | Language | Missing | No Tamil resources (`res/` has `values` and `values-v31` only); PC-side companion language list `("en","ta")` in `jarvis_core/companion_prefs.py:28` | | Language step (English, Tamil, system default) using per-app locales; add `values-ta` strings gradually |
| 3 | Desired features | Missing | Registry of 40 features with categories (`companion/core/FeatureRegistry.kt`) | | Checklist generated from the registry grouped by `FeatureCategory`; selection decides which permission steps appear |
| 4 | What needs a connected PC | Partial | `Capability.needsPc` and `Availability.NEEDS_PC` per feature, `FeatureStatus.reason` | Shown only inside the companion, not in setup | The feature checklist shows a "needs your computer" tag from `needsPc`; no new data |
| 5 | Connect by QR or code | Partial | Pairing link parsing `PairLink.kt`; owner confirmation and 6-digit dialog `MainActivity.kt:554-606,718`; typed PC address step `Step.PC_ADDRESS` | The user must know and type the PC address before pairing; no in-app QR scanner (no camera permission), the QR is opened by the system camera app | Keep the system-camera route (it avoids a camera permission); put "Scan with your camera app, or enter the 6-digit code" and the address hint in one screen; if the link carries the PC name, prefill |
| 6 | Verify | Partial | Status poll `/api/v1/status` (`AppShellActivity.kt`), device key present check `Jarvis.deviceKey` | No explicit success screen | After pairing show PC name, reachable or not, and which grants the owner gave (existing `DeviceSnapshot`) |
| 7 | Feature-specific permissions | Partial | `SetupGuide` asks Microphone, Notifications, Notification access, Phone control, Overlay, Background in one list with Skip on optional ones; states read live (`SetupActivity.refreshPermissions`) | All asked up front; not tied to chosen features | Generate the steps from the chosen features' `Capability.permissions` and `access`; keep the existing "already allowed, move on" behaviour |
| 8 | Voice | Partial | Microphone step; LiveKit wake model in public builds; personal wake training only in debug builds (`WakeDetector.kt:15-21`) | No "try saying the wake phrase" check; no mic test | Voice step with a level meter and one real utterance to the PC when paired; claims only "Hey Jarvis" (WAKE_WORD_TEST_REPORT.md) |
| 9 | Floating Companion | Exists | `companion/ui/CompanionSetupActivity.kt` (explanation, what it does not do, overlay permission, appearance) | Not linked from setup | Offered only if the user selected the companion feature, deep-linking to this activity |
| 10 | First successful action | Missing | Actions exist (`PhoneActions.kt`, quick actions `companion/ui/QuickActions.kt`, Ask Jarvis tab) | | One suggested action by capability: with a PC, ask a question; phone-only, a local phone action such as setting a timer or opening an app; success is the action's real result |
| 11 | Tour | Missing | Five tabs in `AppShellActivity` (Home, AI, Devices, Activity, Settings) | | Four coach marks on the real tabs; skippable; replay from Settings |

## "I haven't installed IRIS on my computer yet" path

Today the app is unusable for most features without a PC; the guide presumes one (`PC_ADDRESS`). Required behaviour:

1. A first-screen choice: "I have IRIS on my computer" or "Not yet".
2. "Not yet" shows what works without a PC (below), what needs one (from `needsPc`), and where to get the Windows app
   (the project download page, an explicit link, no download from the phone).
3. State `onboarding.pc = "none" | "paired"` so later screens show "Connect a computer" instead of errors.

**Phone-only functions that exist today** (verified in code, subject to a device check before any claim is made):
- Local command model on the phone (`LocalModel.kt`, Qwen3 1.7B about 1 GB, downloaded once with a SHA-256 check) mapping a command
  to one direct action (`PhoneActions.kt`) offline.
- Optional cloud brain on the phone (`PhoneBrain.kt`, key stored with the Android Keystore alias in `Secrets.kt`).
- Wake word and overlay card (public build: LiveKit model only).
- Features registered without a PC requirement: `ask_jarvis`, `chat_history`, `network_status`, `reminders` (experimental),
  `pause_jarvis`, `emergency_stop`, `mute_assistant`, `stop_request`, `privacy_settings` (all `Capability.LOCAL`) and
  `voice_assistant` (microphone only). Whether Ask Jarvis can answer without a PC depends on the phone brain (cloud key or local
  command model) and was not tested here.
The other registry entries are `needsPc = true` (`FeatureRegistry.kt:86-90`: `PC` and `pc(...)`). `voice_assistant` needs only the microphone permission.

## Permission handling rules (all steps)

- Ask at the moment of use, with the reason first (PRODUCT_REQUIREMENTS.md section 5).
- A refusal never blocks setup; the feature shows `NEEDS_PERMISSION` and a button to Android settings.
- `SYSTEM_ALERT_WINDOW` is not required for in-app Help (docs/help/HELP_AI_ARCHITECTURE.md).
- Re-check permissions in `onResume` (already done in `SetupActivity`).

## Persistence and upgrade

- `jarvis` SharedPreferences gets `onboarding_v1` (JSON: step states, intents, language, `pc`). `setup_guide_shown`
  stays authoritative: if it is true on upgrade, onboarding counts as done.
- No data migration; the preferences file name and application ID are unchanged (REBRANDING_PLAN.md rows 6, 12).

## Tests

- JVM: extend `SetupGuideTest` style tests for `steps()` generation from a registry fixture (no PC, no Tamil, SDK below 33).
- Instrumented or emulator: fresh install, deny each permission, rotate screen (`rememberSaveable` already used), pair
  by code, pair by QR link, no-PC path.
- Accessibility: TalkBack pass on each step; font scale 200 percent.
