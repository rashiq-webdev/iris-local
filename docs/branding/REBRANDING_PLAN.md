# Rebranding plan: Jarvis 2.0 to IRIS (audit and plan only)

Status: **plan, nothing renamed.** Repository base `4864226`, 2026-12-07. The target name is **not approved**: see
`docs/branding/NAME_AVAILABILITY.md` (bare IRIS has serious collisions). This plan uses "IRIS" as a placeholder for
whatever name the owner approves, and is written so that a different final name changes one constant per platform and
nothing else.

Companion documents: `MIGRATION_GUIDE.md` (data and upgrade steps), `WAKE_WORD_TEST_REPORT.md`,
`BRAND_IDENTITY.md`, `DESIGN_SYSTEM.md`, `docs/release/IRIS_REBRANDING_CHECKLIST.md`.

## 1. How the inventory was made

Command (run at the base commit, case-insensitive, text files only):

```
git grep -ciI jarvis                 # line hits per file
git grep -ohiE "[A-Za-z0-9_.-]*jarvis[A-Za-z0-9_.-]*" -- . ':!docs' ':!tests' ':!*.lock' ':!*.test.*' \
         ':!android/app/src/test' ':!THIRD_PARTY_NOTICES.md' | sort -u      # distinct identifier-like tokens
git ls-files | grep -ic jarvis       # file names
```

Totals: **6,430 line hits in 853 files**; **4,025** outside tests and docs; **550 distinct identifier-like tokens**
outside docs, tests and the generated notices list (69 start with `jarvis_`, 101 with `com.jarvis`, 113 with `jarvis-`,
46 are `Jarvis<Word>` class names, 18 are `JARVIS_*` variables, 24 start with `jarvis.`, 14 start with `OpenJarvis`);
**359 tracked file names** contain "jarvis". The counting unit differs per class and is stated in each section: line
hits for display text, distinct identifiers for compatibility items.

Hits by area (lines, case-insensitive; tests counted separately):

| Area | Lines | Notes |
|---|---|---|
| `android/app/src/main/**/*.kt` | 983 | mostly comments, class names, string literals |
| `android/app/src/main` resources and manifest | 58 | |
| `android/app/src/main/assets` | 18 | wake-word model file name and licence notices |
| Android unit and instrumented tests | 190 | |
| `desktop/src` (not tests) | 327 | |
| `desktop/src-tauri` | 42 | config, Rust, NSIS hooks |
| `jarvis_core` | 720 | |
| `jarvis_server` | 518 | |
| `jarvis_live`, `jarvis_skills`, `skills`, `static` | 31, 8, 7, 7 | |
| root Python modules and `voice_call.html` | about 170 | `voice_call.html` alone 128 |
| `scripts` | 451 | |
| `native` (Rust) | 81 | |
| `website` | 96 | |
| Root Markdown (README, CAPABILITIES, ARCHITECTURE, and so on) | 129 | |
| `docs` | 906 | |
| `tests` | 1,129 | |
| `.github` | 15 | |

## 2. Class (a): user-facing display strings that should change

Unit: line hits that are visible text. Most are fixed by the central constants in section 6, not by editing each line.

| Surface | Examples (file:line) |
|---|---|
| Window and installer titles | `desktop/src-tauri/tauri.conf.json:3` (`productName`), `:16` and `:24` (window titles), `desktop/index.html:6`, tray menu `desktop/src-tauri/src/main.rs:158` ("Pause Jarvis (emergency stop...)") |
| Installer text | `desktop/src-tauri/installer-hooks.nsh:1` and the question text in `NSIS_HOOK_POSTINSTALL` ("Set up Jarvis Live (optional)?") |
| Desktop onboarding and settings | `desktop/src/views/Onboarding.tsx:58` (brand block), `:67` heading, `:117-118` ("choose a model in Models"), `desktop/src/views/Settings.tsx:249-252` (Wake word toggle text), `desktop/src/App.tsx:97-98` |
| Desktop navigation | `desktop/src/nav.tsx:21` ("Jarvis Live (preview)"), `:203` (aria-label "Search Jarvis") |
| Android | `android/app/src/main/AndroidManifest.xml:38` (`android:label="Jarvis"`), `:130`, `:142`, `:179`, `:230`, `:238` (labels of the notification service, share target, phone control, widgets), `res/values/strings.xml:3`, `SetupGuide.kt` steps (every explanation), `Notifier.kt:26,28` (channel names "Listening for Hey Jarvis", "Jarvis alerts"), `CompanionSetupActivity.kt:147-148` |
| Website | `website/app/layout.tsx:8` (title and template), `:23`, `website/app/page.tsx:30`, `website/app/faq/page.mdx` (about 10 answers), `website/app/features.ts`, `website/data/*.json` (catalog copy) |
| Root docs | `README.md:1` and the whole text, `CAPABILITIES.md`, `ARCHITECTURE.md`, `SUPPORT.md`, `CONTRIBUTING.md`, `PRIVACY.md`, `SECURITY.md` (129 lines) |
| Release metadata | `scripts/release_metadata.py`, `scripts/make_release_manifest.py`, `website/data/releases.json`, installer file names produced by `scripts/build-release.ps1` |
| Error and status messages | for example `jarvis_server/model_manager.py:83` ("Jarvis is paused. Tap Resume first."), `jarvis_server/api_v1.py` desktop sign-in messages |

Size: 327 lines in `desktop/src` (not tests), 983 in Android main Kotlin (a mix of visible strings, comments and identifiers; not split), 96 in the website, 129 in root Markdown, plus `docs` (906, background documents: update only
those that users read: `docs/connect`, `docs/companion` user guides).

## 3. Class (b): AI system prompts, voice responses and notifications

These change what the product *says* and the model *believes its name is*. They need behaviour tests, not only a text
replace, because the wake word, the speech recogniser hint and the Tamil pronunciation also depend on the name.

| Item | Location | Notes |
|---|---|---|
| PC system prompt | `jarvis_core/runtime.py:240-262` ("You are Jarvis, a local assistant...") and the lean spoken prompt `:265-` | Two prompts; the second repeats the name |
| Phone system prompt | `android/.../PhoneBrain.kt:56` ("You are Jarvis, the user's personal assistant, running on their Android phone.") | |
| Shared-text prompt | `android/.../companion/access/ShareRequest.kt:31` | A safety prompt; keep the structure |
| Live voice greeting | `jarvis_live/agent.py:45-50` ("..., Jarvis here. How can I help?") and the Tamil greeting `:47`, `jarvis_server/live_voice.py:231` (`TAMIL_GREETING`) | The Tamil text spells the name in Tamil script |
| Tamil pronunciation map | `jarvis_core/speech.py:420` maps `"jarvis"` to the Tamil spelling for text to speech | A new entry for the new name needs a native-speaker check |
| Wake-word recognition | `jarvis_core/wakeword.py:27-40` (regexes `NAME`, `LEADING_WAKE`, `NEAR_MISS` list misspellings of "Jarvis" including Tamil forms) | See WAKE_WORD_TEST_REPORT.md; changing the product name does **not** change the wake word until a new model exists |
| Approval prompts spoken or notified | `jarvis_core/voice_answer.py:1` ("Jarvis wants to ... Say yes or no"), `jarvis_core/agent_prompts.py` (about 4 lines) | The words "say yes or no" must stay literal |
| Android notifications | `Notifier.kt` (29 hits), `Overlay.kt` (22), `Calls.kt:90` channel "Calls from your PC", `Continuity.kt:52`, companion notifications `CompanionNotifier.kt` | Channel **ids** stay; only channel names and texts change |
| Desktop toasts | `notify.py` (3 hits; the toast app id is PowerShell's, not the product's: `notify.py:13`), `reminders.py` (2) | |
| Voice call page | `voice_call.html` (128 hits, including Tamil sample phrases at line 1665), `static/` | Served page text, test phrases and button labels |
| Skills and prompts | `skills/` (7), `jarvis_skills/` (8) | Skill files that tell the model its name |
| Companion briefing | `jarvis_core/companion_briefing.py` (2) | |
| Spoken legacy | `Hey Jarvis` strings in `SetupGuide.kt:15,33`, `Settings.tsx:249`, `WakeTraining.kt` prompts ("Say: Hey Jarvis (n of 25)") | Wake training prompts must change with the phrase |

Rules for this class: the model-visible name and the spoken name are one constant (`ASSISTANT_NAME`); prompts are
built from it, never hard-coded; a regression test per prompt asserts the name appears once and no stale name remains;
the Tamil spelling is stored with the constant and reviewed by a native speaker before it ships.

## 4. Class (c): identifiers that MUST stay (compatibility)

Unit: distinct identifier. Changing any of these breaks an existing installation, a paired device, a signed update or a
user grant. They are renamed only with explicit owner approval and a migration (section 6 of MIGRATION_GUIDE.md).

| # | Identifier | Where | Why it must stay |
|---|---|---|---|
| 1 | Python packages `jarvis_core`, `jarvis_server`, `jarvis_live`, `jarvis_skills`, and root modules `jarvis_push.py` | imports across the repo; `pyproject.toml` packages | 69 `jarvis_*` identifiers; module renames touch 6,430 lines and break every test and patch |
| 2 | Python distribution name `local-jarvis`, version `2.0.0` | `pyproject.toml:2` | Install metadata |
| 3 | Upstream dependency `OpenJarvis[server]==1.0.4` and `openjarvis` imports | `pyproject.toml:11`, `jarvis_core/broker.py:3` | A third-party project; attribution, not our brand. Exclude from counts of "our" name |
| 4 | Rust crates `jarvis-desktop`, `jarvis-audio`, `jarvis-capture`, `jarvis-common`, `jarvis-gpu-probe`, `jarvis-video` | `desktop/src-tauri/Cargo.toml:2`, `native/crates/*/Cargo.toml:2` | Crate names, lockfiles, build outputs and worker identity checks (`scripts/native_identity_check.py`) |
| 5 | Worker executables `jarvis-video.exe`, `jarvis-audio.exe` and the `bin/` layout | `jarvis_core/video_stream.py:456-461`, `audio_stream.py:49-52`, `scripts/stage_payload.py` | Searched by exact name; a rename needs both sides in one release |
| 6 | Android application ID and namespace `com.jarvis.local` | `android/app/build.gradle.kts:10,46` | Play listing identity, update path, data, grants. Cannot change without losing every installed user's data |
| 7 | Android signing identity (release key, certificate) | `scripts/android_signing.py`, `JARVIS_KEYSTORE*` variables | A new key means a new app |
| 8 | Kotlin package `com.jarvis.local` (172 files) and component class names (`MainActivity`, `JarvisService`, `JarvisNotifications`, `PhoneControl`, `JarvisTileService`, `JarvisWidgetSmall`, `JarvisWidgetWide`, and so on) | `AndroidManifest.xml` | Accessibility, notification-listener grants, placed widgets, quick tile and the foreground service bind to component names |
| 9 | Android deep-link scheme `jarvis-connect://pair` and the `FeatureIntents` `jarvis://` allowance | `AndroidManifest.xml:58`, `PairLink.kt:25`, `CompanionNotifier.kt:40` | Printed or displayed QR codes; old phone with new PC and the reverse |
| 10 | Wire protocol: `X-Jarvis-Device`, `X-Jarvis-Sig` headers, `X-Jarvis-Helper-User`, `-Time`, `-Nonce` (helper process authentication), signing string `jarvis-connect-v1` | `Jarvis.kt:107,138,160`, `InputShare.kt:215-218`, `DeviceIdentity.kt:26,28` | Phone and PC are upgraded separately |
| 11 | Android Keystore aliases `jarvis-connect-identity`, `jarvis-brain-key` | `DeviceIdentity.kt:21`, `Secrets.kt:19` | The device key and brain key live under these names; renaming orphans them |
| 12 | Android SharedPreferences files `jarvis`, `jarvis_companion`, file `wake-personal.json`, notification channel ids (`calls`, `mirror`, ...), `jarvis.companion` tag | `MainActivity.kt`, `PersonalWake.kt:21`, `Notifier.kt`, `CompanionNotifier.kt:26-30` | Stored user choices and per-channel user settings |
| 13 | Tauri identifier `local.jarvis.desktop` | `desktop/src-tauri/tauri.conf.json:4` | Tauri's configuration reference says the identifier is used for \"the path to the webview data directory\" (https://v2.tauri.app/reference/config/); the exact path was not read, confirm in the sandbox. That profile is where `localStorage` lives (the desktop stores `jarvis.onboarding.*`, `jarvis.theme`, `jarvis.favourites`, `jarvis.navCollapsed`, `jarvis.reducedMotion`, `jarvis.chat.deep`, `jarvis.keysNoteDismissed` there). Changing it makes every existing user see first-run onboarding again and lose their theme and pins |
| 14 | localStorage key names `jarvis.*` (8 keys, `App.tsx:26,29`, `theme.ts`, `nav.tsx`) | listed above | Same reason; rename only with a read-old-write-new shim |
| 15 | Windows Credential Manager entries: target prefix `local-jarvis/` plus the secret name | `jarvis_core/secret_store.py:7,20` | API keys, the record-seal key (`record_seal.py`), Colibri key; renaming loses every saved key |
| 16 | Data directory `%LOCALAPPDATA%\OpenJarvisLocal` | `jarvis_core/state.py:17`, `desktop/src-tauri/src/main.rs:46`, `scripts/*.ps1`, SQLite names `jarvis.sqlite3`, `memory.sqlite3`, `preferences.sqlite3`, `reminders.sqlite3` (`maintenance.py:32`) | All user data; 108 tracked files name it, 79 of them outside `docs` and `tests` |
| 17 | Scheduled task `Jarvis-Server` (logon task) | `scripts/install.ps1:49`, `desktop/src/App.tsx:97`, `diagnostics.py:88` | The installed autostart |
| 18 | Other scheduled tasks `OpenJarvis-BackgroundMonitor`, `OpenJarvis-SecureProbe`, `OpenJarvis-VoiceCallServer-Boot`, `OpenJarvis-Unlocker`, `OpenJarvis-LocalDashboard` (and a backed-up task definition `OpenJarvis-VoiceCallServer`, `backup/scheduled-tasks/`) | `scripts/monitor.ps1:12`, `run-secure-desktop-probe.ps1:27`, `setup-boot-start.ps1:27`, `setup-unlock.ps1:28`, `startup.ps1:6` | Uninstall and repair look them up by name. (`Jarvis-Helper` and `Jarvis-VoiceCallServer` are not tasks: the first is part of the `X-Jarvis-Helper-*` request headers in `jarvis_core/sessions.py:142`, see row 10)  |
| 19 | Environment variables `JARVIS_DIR`, `JARVIS_URL`, `JARVIS_VERSION`, `JARVIS_ANDROID_BUILD_DIR`, `JARVIS_STAGE_NATIVE`, `JARVIS_SIGNING_ENV_FILE`, `JARVIS_KEYSTORE`, `JARVIS_KEY_ALIAS`, `JARVIS_KEYSTORE_PASSWORD`, `JARVIS_SIGNING_PASSWORD`, `JARVIS_TOAST_APP`, `JARVIS_INPUT_*`, `JARVIS_WAV`, `JARVIS_PS_FILE` (19 distinct) | scripts and tests | Owner's build environment and CI |
| 20 | HTTP API: 132 distinct `/api/v1/...` route patterns, 3 `/app/...` patterns declared in `jarvis_server`, and the phone's own `/app/*` paths (11 distinct: `login`, `register`, `status`, `identity`, `connect-info`, `calls`, `events`, `mirror`, `notifications`, `outbox`, `google-key`), with `API_VERSION = 1` | `jarvis_server/api_v1.py:64` | Phone, desktop and third-party clients; versioned on purpose |
| 21 | Installer upgrade identity: NSIS product key, uninstall registry key, install folder and shortcut names derived from `productName` and `identifier` | `desktop/src-tauri/tauri.conf.json:3-4`, `installer-hooks.nsh` | **Verified from Tauri's NSIS template** (tauri-cli v2.12.6, the version in `desktop/package.json`; file `crates/tauri-bundler/src/bundle/windows/nsis/installer.nsi`): the uninstall registry key (`Software\Microsoft\Windows\CurrentVersion\Uninstall\${PRODUCTNAME}`), the install folder (`$LOCALAPPDATA\${PRODUCTNAME}` for a current-user install), the saved-location key and the Start menu and desktop shortcuts are all derived from `productName`; the identifier is used only for the uninstall-time app-data cleanup and the deep-link description. **Changing `productName` therefore installs a second copy beside the old one** instead of upgrading it. Keep `productName` (it is shown only in Programs and Features and in shortcut names) until a migration is built and sandbox-tested |
| 22 | LiveKit wake model file `livekit_hey_jarvis.onnx` and the optional `hey_jarvis_v0.1.onnx` | `android/app/src/main/assets/wakeword/`, `jarvis_core/wakeword.py:20` | Model file names, licences, loaded by name |
| 23 | Scripts and CLI names `scripts/jarvis.ps1`, `jarvis-settings.ps1`, `jarvis-settings` command in docs | `scripts/` | Muscle memory, scheduled tasks and docs; add aliases first |
| 24 | Update source: GitHub releases URL and API in `jarvis_core/updates.py:8-9` | `updates.py` | Installed copies check this address; it must keep working after a repository rename (GitHub redirects renamed repositories, but verify) |
| 25 | Config file names `settings.json`, flag files `paused`, `microphone_muted`, `release-private.txt` | `state.py`, `main.rs:8` | The desktop and server share them |

Display-only strings that look like identifiers and may change freely: the HTTP User-Agent values `Jarvis-Android`
(`AppShellActivity.kt:508`, `ThisPhoneActivity.kt:184`) and `Jarvis-Desktop` (stated in `PRIVACY.md:27`); changing them
is allowed but `PRIVACY.md` must be updated with them.

### Counts per class (unit and command stated)

| Class | Unit | Count | Command or basis |
|---|---|---|---|
| (a) user-facing display | line hits (upper bound: includes comments and identifiers on those surfaces) | 481 | `git grep -ciI jarvis -- desktop/src ':!*.test.*' android/app/src/main/res android/app/src/main/AndroidManifest.xml website` summed |
| (b) prompts, voice, notifications | line hits in the files listed in section 3 | 328 | same command over `jarvis_core/{runtime,speech,voice_answer,agent_prompts,companion_briefing}.py`, `jarvis_live`, `skills`, `jarvis_skills`, `voice_call.html`, `notify.py`, `reminders.py`, `Notifier.kt`, `Overlay.kt`, `PhoneBrain.kt`, `ShareRequest.kt`, `jarvis_server/live_voice.py` |
| (c) must stay | distinct compatibility identifiers, enumerated | 25 rows (several rows hold many names; for example row 19 lists 19 environment variables and row 4 six crates) | the table above; the total of 550 distinct identifier-like tokens is not split further because most are Kotlin class names inside one package (row 8) |
| (d) docs, website, README, repository | line hits | 1,318 | `git grep -ciI jarvis -- website README.md CAPABILITIES.md ARCHITECTURE.md SECURITY.md PRIVACY.md SUPPORT.md CONTRIBUTING.md CHANGELOG.md AGENTS.md NOTICE docs` summed (906 of them in `docs`) |
The classes overlap (a prompt is also a display string; the website is in both (a) and (d)), so the numbers are not additive.
Source lines are counted with `git grep`, therefore tracked files only.

## 5. Class (d): documentation, website, README and repository names

| Item | Today | Plan |
|---|---|---|
| Repository name | Current public repository is named for Jarvis; `jarvis_core/updates.py:8-9` and `README.md` link to it | Rename only after owner approval (checklist gate G4); verify the redirect still serves releases to old installs |
| Website host | A free dynamic-DNS subdomain is the current address (4 references in the repository) | Needs its own decision: a real domain (gate G3) |
| Website text | `website/app/layout.tsx:8` already uses a tagline close to the brief ("your devices, your intelligence, your control") | Replace through `website/data/brand.json` (section 6) |
| README and root docs | 129 lines | Edit in P5 together with screenshots; keep a "formerly Jarvis" line for search and for existing users |
| docs | 906 lines in 150 files | Update the user-facing guides; leave historical reports (test reports, benchmarks, release notes) unchanged and add a note at the top of `docs/README` that older files use the previous name |
| Wake-word, voice and legacy names in docs | `docs/voice`, `docs/companion` | Keep legacy phrase "Hey Jarvis" documented as still supported |
| License and notices | `LICENSE`, `NOTICE`, `THIRD_PARTY_NOTICES.md` | Only the product name in the heading changes; upstream names (`OpenJarvis`, `openWakeWord`, `livekit-wakeword`) never change |

## 6. Proposed centralized branding constants

Goal: one source per platform, nothing hard-coded afterwards, and the compatibility identifiers listed in one explicit
"never rename" block so a reviewer can see the boundary.

| Platform | Where | Exact names |
|---|---|---|
| Python (PC server) | new `jarvis_core/branding.py` | `PRODUCT_NAME` ("IRIS", or the approved name), `PRODUCT_FULL_NAME`, `ASSISTANT_NAME`, `LEGACY_NAME = "Jarvis"`, `TAGLINE`, `WAKE_PHRASES` (tuple, new phrase plus legacy), `LEGACY_WAKE_PHRASES = ("hey jarvis",)`, `SPOKEN_NAME_TA` (Tamil spelling, reviewed), `SUPPORT_URL` and a separate frozen block `COMPAT` holding `DATA_DIR_NAME = "OpenJarvisLocal"`, `CREDENTIAL_PREFIX = "local-jarvis/"`, `SERVER_TASK_NAME = "Jarvis-Server"`, `API_PREFIX = "/api/v1"` |
| Desktop (React) | new `desktop/src/branding.ts` | `export const BRAND = { product, assistant, legacyName, tagline, wakePhrase, legacyWakePhrase } as const` and `export const COMPAT = { storagePrefix: "jarvis.", tauriIdentifier: "local.jarvis.desktop" } as const` (the second is documentation and tests only) |
| Tauri / Rust desktop | `desktop/src-tauri/src/branding.rs` | `pub const PRODUCT_NAME: &str`, `pub const TRAY_PAUSE_LABEL`; window titles come from `tauri.conf.json` (static: keep in sync through a test that compares the config with `branding.ts`) |
| Native workers | `native/crates/jarvis-common/src/lib.rs` | `pub const PRODUCT_NAME` used only for log text; protocol identity constants stay |
| Android | `res/values/branding.xml` plus `Branding.kt` | strings `brand_product_name`, `brand_assistant_name`, `brand_wake_phrase`, `brand_legacy_wake_phrase`, `brand_tagline`; `AndroidManifest.xml` labels reference `@string/brand_product_name`; `Branding.kt` exposes `Branding.assistantName` for prompts (`PhoneBrain.kt:56`) and a `Compat` object documenting the package, deep-link scheme and keystore aliases |
| Android Tamil | `res/values-ta/branding.xml` | same keys, Tamil spellings (new; the app has no Tamil resources today) |
| Website | new `website/data/brand.json` | `{ "product", "assistant", "legacyName", "tagline", "domain" }` read by `layout.tsx`, `page.tsx`, the FAQ and `features.ts` |
| Docs | `docs/branding/BRAND_IDENTITY.md` is the human source | |

Guard test (P1): a unit test per platform that greps the shipped user-facing sources for the legacy name outside an
allowlist, so a missed string fails CI; a second test asserts the `COMPAT` identifiers have not changed.

## 7. Safe order of changes

Each step is its own commit and leaves the product working.

1. **Constants first, no visible change.** Add `branding.py`, `branding.ts`, `branding.rs`, `Branding.kt`,
   `branding.xml`, `brand.json` with the *current* name ("Jarvis"). Route existing strings through them in small
   commits per area. Tests: the guard tests; `desktop` tests for touched views; Android unit tests for `SetupGuide`.
2. **Prompts and spoken text through the constant** (class b), still "Jarvis". Add the prompt tests.
3. **Wake word dual-phrase support** (design in WAKE_WORD_TEST_REPORT.md). The product may be renamed while the wake
   phrase stays "Hey Jarvis" until a new model passes evaluation.
4. **Desktop and Android display strings** flip to the approved name (single constant change plus the Tamil spelling).
   Installer `productName` is the riskiest piece: it is verified (row 21) that changing it creates a second install, so keep `productName` unchanged and change only window titles, tray text and installer wording; renaming the installed product needs its own migration (remove the old entry, move shortcuts) tested in a sandbox.
5. **Website and docs**, then repository rename (owner gate), then store listings (owner gate).
6. **Never in this program** unless the owner approves with a migration plan: rows 1 to 12 and 15 to 18.

## 8. Risks

| Risk | Mitigation |
|---|---|
| Final name changes after work starts | Constants make it a one-line change; no compatibility identifier depends on the display name |
| Identifier changed by accident (most dangerous: row 13, localStorage reset) | `COMPAT` guard test; code review rule: any diff touching `tauri.conf.json` `identifier`, `build.gradle.kts` `applicationId`, the keystore aliases or `OpenJarvisLocal` needs owner sign-off |
| Existing users see first-run screens again | See MIGRATION_GUIDE.md, section on onboarding state |
| Tamil text wrong | Native-speaker review; keep the Tamil constant separate |
| Wake word behaviour changes with the name | Do not couple them; the legacy phrase keeps working |
| Old docs, screenshots and release notes still show the old name | Historical notes labelled; screenshots regenerated in P5 |
