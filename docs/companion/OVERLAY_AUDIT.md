# Companion overlay: audit (lane `companion-overlay`)

Scope: what the Android app already has that the floating orb ("Jarvis Companion") can reuse, what it adds, and the risks.
Files read: Overlay.kt, JarvisService.kt, Jarvis.kt, AppShellActivity.kt, MainActivity.kt (overlay permission ask),
JarvisDesign.kt, ListenPolicy.kt, PhoneBrain.kt, JarvisNotifications.kt, ActionReceiver.kt, ActivityModel.kt, PcClient.kt,
PcRouting.kt, LocalOnly.kt, SettingsScreen.kt, AndroidManifest.xml, and the PC's `/control` handler (`jarvis_server/control.py`).

## What exists

| Area | Where | Notes |
|---|---|---|
| Overlay card | `Overlay.kt` (classic Views, `TYPE_APPLICATION_OVERLAY`, `FLAG_NOT_FOCUSABLE`) | Created and driven by `JarvisService` (`show`, `speaking`, `level`, `approval`, `hide`). Needs "Display over other apps"; `allowed()` = `Settings.canDrawOverlays`. Always-on animators while shown. |
| Microphone level | `Overlay.level(0..1)` | Fed from the speech recognizer's `onRmsChanged` and from the wake loop. This is already the single mic-level signal; no second capture is needed. |
| Approval flow | `Overlay.approval(summary, onAnswer)` | The service passes a lambda that calls `pc.approve(id, allow)` (PC broker route `/approve`). Claude Code / Codex approvals are a separate flow: feed -> `Notifier.approval` -> `ActionReceiver.ANSWER` -> `/claude/approve`. |
| Voice entry | `JarvisService.TALK` intent | Queues one conversation on the existing mic loop (`talkRequested`), refused with a logged reason when muted / busy / blocked (`talkBlockedReason`). |
| Typed request | `JarvisService.ASK` intent | `askPhone` -> `answer()`: PC command -> `PcClient.ask` (broker enforces grants), else on-phone model, else phone brain (PhoneBrain; refused in strict local-only mode). |
| Stop | `cancelRequest()` + `PcClient.cancel()` (`/control` `cancel`) | Phone request only. The PC also has `/control` `pause` (emergency stop of everything; the `control` grant decides) and `resume`. |
| Routing rule | `PcRouting.isPcCommand`, `LocalOnly` | Where a request is handled. The orb labels the destination from these same pure functions and adds no routing of its own. |
| Design | `JarvisDesign.kt` (`JColors`, `JType`, Inter) | Dark only ("Obsidian Cyan Precision"). `Overlay.kt` already mirrors the palette as ints for classic Views; the orb does the same. |
| Settings | `SettingsScreen.kt` "App preferences" group | One `SettingsActionRow` per entry; also `PhoneOverview.Permission.OVERLAY` row. |
| Process model | `JarvisService` runs in `:listener`, UI in the main process | Singletons and `SharedPreferences` do not cross; existing code uses files in `filesDir` (`LocalOnly`, `notifications-to-pc`). |

## What the orb reuses

- `JarvisService` as the only host: the orb controller is created and released by it; no second foreground service, no polling.
- `Overlay`'s existing state calls as signals (tapped at the top of each method, before the posted block, so they work even when the card itself is dismissed).
- `TALK` for voice, `ASK` for typed chat, the same `askApproval` / `Overlay.approval` answer lambda for approvals (answered exactly once, from the card or the orb).
- `PcRouting` / `LocalOnly` for the "handled on: phone / Windows PC / cloud" label, `Jarvis.call` + device key for the emergency stop.
- `JColors` values (as ints), Inter fonts (`R.font.*`).

## What is added (package `com.jarvis.local.companion.ui`)

Pure Kotlin (JVM tests): `GestureClassifier`, `GestureAssignments`, `OrbGeometry` (clamp/snap/panel placement/dismiss zone/per-orientation placement),
`AssistantState` (state mapper, status interpreter, animation policy, `CompanionSignalHub`), `OrbUiMachine` (mode machine + window traits),
`OrbConfig` (+ JSON, fail-closed), `UntrustedText`, `CompanionHost` (shortcut/update/bridge interfaces, `AgentApproval` parser, `DestinationRouter`).
Android layer: `OrbView`, `CompanionPanelView`, `CompanionOverlayController`, `CompanionSetupActivity`, `CoreAdapters` (the only file that touches core's classes).

Existing files touched (small): `Overlay.kt` (signal taps + shared answer-once approval wrapper), `JarvisService.kt` (controller start/sync/release, `companionTalk`, `pcPause`, `companionOpenApp`, `companionSilent`, 3 signal lines in `eventsLoop`), `AndroidManifest.xml` (one activity), `SettingsScreen.kt` (one row).
Merged into this branch: `companion-core` (fc657f0, contracts the overlay adapts to) and `companion-docs` (89c74cf, to fill the "Overlay implementation notes" section).

## Risks and decisions

1. **Mic**: the orb never records. Voice = the service's own `talkRequested` queue (`companionTalk`, same checks as the TALK intent); the visible orb does not keep the mic on. Mute/unmute use the service's `muted` flag directly, not a `startService` round trip, so the foreground-microphone service is never re-entered or restarted from the orb.
2. **Two processes**: enable flag, customization and positions live in `filesDir/companion-overlay.json` (read fresh, fail closed to *disabled*); the setup screen pokes the service with a package-scoped, non-exported broadcast. Core's events file is re-read on change (FileObserver) and "mark read" goes to core's own receiver in the app process; the orb never writes core's files.
3. **Opt-in does not start the service** (that would turn the mic on). The orb exists only while Jarvis is already running; the explanation screen says so.
4. **Permission revoked at runtime**: every `addView`/`updateViewLayout` is wrapped; the controller re-checks on each service start command and through an `AppOpsManager` watch (no polling); on failure it removes all windows and resets state. A released controller is dropped and rebuilt on the next service start.
5. **Focus and IME**: orb and panels are `NOT_FOCUSABLE | ALT_FOCUSABLE_IM`; only the chat window with an active field is focusable. IME inset delivery under `ADJUST_NOTHING` is unverified (see device checklist).
6. **Untrusted text**: update, notification and agent-prompt text is rendered as plain, length-limited, control/bidi-stripped text (`UntrustedText`) in plain TextViews, never fed to chat, routing or actions. A locked phone shows "Unlock your phone to read it."
7. **Approvals**: two sources, both shown in the approval panel and both answered exactly once. (a) The card flow (`Overlay.approval`, the phone-side `askApproval` and the PC's `/live` pending approval): one shared answer-once wrapper, so the card and the orb cannot both answer. (b) Claude Code / Codex prompts from the PC feed (`feed.approvals`, same payload as `Notifier.approval`): buttons are the prompt's own options (at most 4), answered through `ActionReceiver` exactly as the notification buttons do; anything more complex (multi-select, several questions, more than 4 choices) shows "Open in Jarvis".
8. **No cloud auto-switch**: the orb sends typed text via the service's `askPhone` path, so `LocalOnly` and `PcRouting` decide exactly as for voice. The destination label is informational.
9. **Typed replies**: the existing path also raises the bottom card and speaks the reply. Open issue; a "silent reply" flag in the service would fix it.
10. Dark-only design system: light/AMOLED are proposals, not offered.
