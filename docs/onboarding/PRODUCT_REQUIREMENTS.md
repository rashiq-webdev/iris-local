# Onboarding: audit and product requirements

Status: **audit and specification, nothing implemented.** Base commit `4864226`, 2026-12-07. Scope: the first-run
experience on Windows and Android, reusing what exists. Related: `USER_JOURNEY.md`, `WINDOWS_FLOW.md`, `ANDROID_FLOW.md`.
"IRIS" stands for the product name; the code said Jarvis when this was written.

## 1. What exists today (verified in code)

| Component | File | What it does |
|---|---|---|
| First screen and gate | `desktop/src/App.tsx:25-171`, `desktop/src/views/Onboarding.tsx` | Checks that the local server answers and the app can sign in. If the server is absent and the bundled installer exists, offers "Set up Iris on this PC" with a consent list of downloads and checkboxes for voice, NVIDIA voice libraries and Ollama |
| Installer bridge | `desktop/src-tauri/src/setup.rs` (`setup_state`, `run_setup`), `desktop/src/setup.ts` | Runs the bundled `scripts/install.ps1` hidden, streams progress lines to the UI, detects an NVIDIA driver and an Ollama install |
| Model step | `desktop/src/views/ModelStep.tsx` | Shows this PC (graphics card and memory budget, RAM, free disk), the top three everyday models from the AI Hub recommendation, licence and "non-commercial" chips, confirm dialog with size, a download progress card, "Skip for now", and an Advanced section by purpose (Voice, Everyday, Lite, Coding, Deep) |
| Live voice step | `desktop/src/views/LiveSetup.tsx`, `desktop/src/liveSetup.ts` | Optional download of the LiveKit voice stack with a confirmation; also reachable from the installer's question (`installer-hooks.nsh`, `--setup-live`) |
| Step state | `desktop/src/App.tsx:26-80` | Two flags in browser storage: `jarvis.onboarding.model-step`, `jarvis.onboarding.live-step` |
| Hardware and recommendation | `jarvis_core/hardware.py` (`inventory()`), `jarvis_core/recommend.py`, `jarvis_core/brain_fit.py`, route `GET /api/v1/ai-hub` in `jarvis_server/model_manager.py:610` | Real detection (DXGI adapters, storage, power, engine state) and fit classes per catalog model |
| Downloads | `jarvis_core/model_downloads.py`, route `POST /api/v1/ai-hub/downloads` with actions `start`, `cancel`, `retry` (`model_manager.py:251`) | Confirmation required, disk-space check (`needed = size*1.1 + 2.0` GB, line 311), journal that shows an interrupted download as "Retry" on next start (line 148), audit log |
| Repair and backup | `jarvis_core/maintenance.py` (backup, restore, update, rollback), `scripts/install.ps1` (refuses a folder it did not create, `install.ps1:66`; re-run behaviour not audited), `scripts/uninstall.ps1`, `jarvis_core/diagnostics.py` (zip of redacted diagnostics) | Command line only today; no desktop "Repair" button (grep `repair` in `desktop/src` returns nothing) |
| Pairing | `jarvis_core/connect_pairing.py`, `desktop/src/views/Devices.tsx:515-575` | 300 s one-time 6-digit code and a QR code (`jarvis-connect://pair`), 5 tries, global rate limit |
| Android guide | `android/.../SetupActivity.kt`, `SetupGuide.kt` | One screen at a time: optional PC address, Welcome, Microphone, Notifications (Android 13+), phone notifications to PC, Phone control (accessibility), Display over other apps, Run in background, Done. Shown only on a fresh install (`SetupGuide.showOnStart`, `MainActivity.kt:898-906`) |
| Android pairing | `MainActivity.kt:554-606,718`, `PairLink.kt` | Opens from the QR link (scanned with the phone camera app) or a 6-digit code dialog; strict link parsing, owner confirmation |
| Floating companion | `companion/ui/CompanionSetupActivity.kt` | Separate explainer and permission screen for the orb |
| Feature registry | `companion/core/FeatureRegistry.kt` | 40 features with capability (needs PC, grants, permissions, access) and availability states |

## 2. Gaps against the brief

Detailed per step in WINDOWS_FLOW.md and ANDROID_FLOW.md. In summary:

1. **No "what would you like help with" step on either platform**, so nothing adapts to intent.
2. **No Easy / Standard / Advanced mode.** (Careful: `mode` in settings, with values safe, assistant, advanced, is the
   *permission* mode, `desktop/src/views/Settings.tsx:25-29`. The onboarding level must be a separate setting with a
   different name, see section 4.)
3. **Onboarding state is client-side only** (WebView `localStorage` on desktop, one `setup_guide_shown` preference on
   Android). Server-side state does not exist, so a reinstall, a changed WebView profile or a second window re-shows it.
4. **Model labels** are technical (placement, GB, parameters). "Fast / Smart and Balanced / Advanced Intelligence" do not
   exist; the data to derive them does (recommendation lists `lite`, `balanced`, `deep`).
5. **Download control**: start, cancel, retry exist in the API; the model step UI offers progress, Continue and Skip only.
   **Pause and resume do not exist** (the API rejects any other action, `model_manager.py:252`). Retry resumes a partial
   download because Ollama keeps the partial file (comment at `model_downloads.py:149-150`).
6. **A terminal command appears in an error message** (`desktop/src/App.tsx:97`: "start it now with: Start-ScheduledTask
   Jarvis-Server"), against "no terminal needed".
7. **Stale claim** in `desktop/src/setup.ts:37`: "Python 3.11 ... installed by you first for now". `scripts/install.ps1:6-11,43-47`
   downloads a pinned, checksummed Python itself (or uses an existing one), so the user installs nothing.
8. **No microphone test, no first-conversation verification, no tour or Help Center** on either platform (grep).
9. **Android has no language step, no feature selection, no "I have no PC yet" path and no first-action step.** Its
   permission steps are asked up front as a list rather than when a feature needs them.
10. **Pairing on Android needs the user to type a PC address first** (`SetupGuide.Step.PC_ADDRESS`; the field placeholder
    shows a Tailscale name) before they can scan; there is no in-app scanner (no camera permission in the manifest; the
    system camera opens the link).
11. **Existing users:** both desktop flags default to "not done" when storage is empty, so a lost WebView profile re-runs
    onboarding. The Tauri identifier must therefore never change (REBRANDING_PLAN.md row 13).

## 3. Requirements

R1. **One setup system.** Extend `Onboarding.tsx` and `SetupGuide.kt`; do not add a second wizard. New steps are
components inside the existing shell and reuse `ModelStep`, `LiveSetup`, the AI Hub API and the pairing panel.

R2. **Real information only.** Hardware shown is read from `inventory()` / the hub payload. A model is never reported
as ready until the server's download status says so. The first conversation uses the real model through the real chat
route; if no model is installed the screen says so and offers Reflex (quick-commands) mode, never a simulated reply.

R3. **Every step optional and resumable** except consent screens; the user can leave and the next launch resumes at the
first incomplete step. No step requires a terminal.

R4. **No forced repeat after upgrade** (section 6).

R5. **Offline-first and private:** nothing leaves the PC except downloads the user confirmed. Telemetry: none added.

R6. **Accessibility:** keyboard operable, focus managed on step change, `aria-live` for progress (already in
`ModelStep`), reduced motion respected (`desktop/src/theme.ts`), 48 dp targets on Android, text scaling.

R7. **Error text** comes from the error taxonomy in `docs/help/KNOWLEDGE_BASE.md` so the same problem reads the same in
setup, in the app and in Help.

R8. **Tamil** strings for every new screen, reviewed by a native speaker (the PC already speaks Tamil; the Android app
has no Tamil resources yet).

## 4. Experience level (Easy / Standard / Advanced)

- New server setting `onboarding.level` (`"easy"`, `"standard"`, `"advanced"`, default `"standard"`), kept apart from
  `mode` (permission mode). Rationale: the two can be combined (an Advanced user may still choose Safe permissions).
- Effects, all UI only: Easy hides the Advanced model section, shows one recommended model, hides technical numbers by
  default and shortens the tour; Standard is today's behaviour plus labels; Advanced shows all purposes, the community
  entry point (still off by default and separately opted in) and diagnostics links.
- Persistence: the setting lives in `settings.json` (server) and is mirrored to Android through the existing status
  payload; Android stores its own copy in the `jarvis` preferences file. Changing it never changes permissions.

## 5. Permission education plan

| Permission (Android) | When asked | Explanation shown first | If refused |
|---|---|---|---|
| Microphone | Voice feature chosen, or the first voice action | what is heard, when, where processed | Voice features show "needs microphone" with a button to Android settings; typing still works |
| Notifications (13+) | First reminder or alert | what alerts look like | Alerts appear only inside the app |
| Notification access | Phone-notifications-on-PC feature | one-time codes and bank alerts hidden by default (`SetupGuide.kt:21`) | Feature shows NEEDS_PERMISSION state |
| Accessibility (phone control) | Phone-control feature | reads the screen, taps and types only on request, asks before sending, paying, deleting or calling (`strings.xml:3`) | Feature unavailable, rest unaffected |
| Display over other apps | Floating companion | what the orb does and does not do (`CompanionSetupActivity.kt:151-159`) | Companion off; in-app Help is unaffected |
| Background / battery | When the wake word or PC connection drops | why phones stop background apps | Works only while the app is open |
The mapping from feature to permission already exists as data (`Capability` in `FeatureRegistry.kt`), so the screen is
generated from the registry, not hand-written.

Windows has no runtime permission prompts for Iris itself; its education is the permission-mode explanation
(`Settings.tsx` `MODE_TEXT`) shown once, with Safe as the default for Easy.

## 6. Existing users after an upgrade

- Server marks onboarding complete when evidence of prior use exists (MIGRATION_GUIDE.md step M1).
- Existing users see at most a dismissible "What's new" card; nothing blocks the app.
- A "Run setup again" entry in Settings > About opens the same flow on demand.
- Android: `setup_guide_shown` already prevents a re-run; upgrades keep it.

## 7. Setup status and recovery

- A single status object from the server, `GET /api/v1/setup/status` (new, read-only, no secrets): steps with
  `done | skipped | pending`, model state, voice state, paired devices count, last error code from the taxonomy.
- Recovery actions, each reusing existing code: re-run installer (existing `run_setup`), retry download (existing
  `retry`), restart server (new desktop button calling a Tauri command that starts the existing scheduled task, so the
  user never types `Start-ScheduledTask`), export diagnostics (existing `diagnostics.py`), restore backup (existing
  `maintenance.py`).

## 8. Minimal incremental changes (work packages for P3)

1. `onboarding` settings key and read/write route; desktop reads it instead of `localStorage` (keep reading the old
   keys once, MIGRATION_GUIDE M1).
2. Welcome and intent steps in `Onboarding.tsx` (data only: intent selects defaults for the later steps).
3. Labels Fast / Smart and Balanced / Advanced Intelligence mapped from the existing recommendation lists, in
   `ModelStep.tsx`; official models default, community behind Advanced and its own opt-in.
4. Download panel: cancel and retry buttons using the existing API; pause and resume only if the Ollama client supports
   it (otherwise "Stop" and "Resume" are honest names for cancel and retry-from-partial).
5. Replace the terminal hint in `App.tsx:97` with a Restart button; correct `setup.ts:37`.
6. Mic test using the existing `/api/v1/voice/status` and a short local recording check (design in WINDOWS_FLOW.md).
7. First-conversation step using `Chat` with a fixed prompt and the real answer.
8. Android: intent step and per-feature permission steps generated from `FeatureRegistry`; no-PC path.
9. Tests listed in the Windows and Android flow documents.
