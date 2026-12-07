# Jarvis Companion: real-phone test report (Phase 1)

Date: 2026-12-07. Branch companion-device (from main e5cb749). Device: the owner's phone (Android 15, realme-class ROM),
paired as usual, running the `fast` build of this branch (commit 0a8f365) for the tests and main's `fast` build again afterwards.
An earlier attempt the same day was BLOCKED (phone not visible to adb); this is the rerun with the phone connected.

## Outcome: PASS with 2 defects fixed and 4 open

Every row below was driven with adb taps/keyevents and checked by screenshot or uiautomator dump, only while the keyguard was
off and no call was active. No other app's content was touched, nothing was sent, Privacy on/off and Lock PC were stopped at
their first-tap confirmation (never confirmed).

## Defects found and fixed on this branch (commit 0a8f365, unit tests pass)

1. Setup screen drew under the status and navigation bars on Android 15 (edge-to-edge is enforced). Fix: `enableEdgeToEdge`
   and system-bar insets in `CompanionSetupActivity`.
2. Panel too short on a tall phone (fixed 380 dp). Fix: `OrbGeometry.gridPanelHeightDp` (60% of the free height, 380 to 520 dp),
   test `gridPanelHeightGrowsOnTallScreensWithinBounds`.
3. Regression from F-3 (focusable panel): the clipboard and file tiles hung because the panel kept window focus and the helper
   activity could not read the clipboard or open the picker. Fix: `releasePanelFocus()` before a foreground action and
   re-position the panel after the result. Verified on the phone ("Copied to the PC.").
4. Feature-tile deep link used the launcher intent; it now resolves through `FeatureRegistry` and `FeatureIntents`.

## Matrix

| Area | Result on the real phone |
|---|---|
| 1 Setup, overlay permission, orb outside the app (launcher, Settings, Chrome) | PASS after fix 1; orb cold start about 0.74 s |
| 2 Drag, snap, dismiss and re-enable, long-press customise, panel open and close, Back closes the panel (F-3) | PASS. Swipe minimise: adb swipe was retried but not confirmed, left to the owner. Rotation: NOT TESTED (`settings put` rotation had no visible effect). Reduced motion: NOT TESTED |
| 3 Panel tiles against the real PC | PASS: PC status, devices, network, clipboard both ways, send file (picker cancel), reminders (create then removed), notification sync (first tap, confirm window timed out, no change), Privacy and Lock PC (first tap only). Grants greying after a grants refresh PASS (F-4), refresh lag noted below |
| 4 Voice and chat | Panel chat PASS (typed "what is 2 plus 2", answered on the phone, Stop works, keyboard and panel dismissed). Double-tap voice, Bluetooth and a live call: owner steps (below) |
| 5 Events, DND, redaction, emergency stop | Dedupe by key PASS; DND hold and release PASS; private notification shows the redacted public version PASS; grouping PASS. Offline queue and quiet hours: NOT TESTED on the phone (unit tests only). Emergency stop: not pressed |
| 6 Quick Settings tile, widget, shortcuts, Share Sheet | Share Sheet hostile text PASS (summarised; stopped at the confirm screen; nothing sent). Feature-tile deep link PASS (classic-target features open Home, see defects). Tile, widget and shortcut surfaces: NOT TESTED |
| 7 Overlay revoke, process kill, update in place | Update in place PASS (config kept). Force-stop and OEM kill: orb gone until the app is opened, then it returns PASS. Overlay revoke while shown: NOT TESTED (`appops set` is denied to the shell user on this ROM; owner can revoke it in Settings) |
| 8 Restart | Documented from code only (below); the phone was not restarted |
| Battery and performance | Single A/B run, see BATTERY_BENCHMARKS.md section 7 |

## Open defects

| Severity | Defect |
|---|---|
| Medium | A companion event published on the PC from outside the server process does not wake the phone's long-poll; it shows up only on the next sync (up to the periodic interval). Events raised inside the server (`app_devices.publish` path) were not re-tested live. |
| Low | Feature tiles whose target is a classic screen open the Home tab instead of that screen. |
| Low | The device-grants snapshot refreshes every 30 minutes, so a just-changed grant greys or un-greys tiles late. |
| Low | The orb can sit over a dialog's buttons; drag it away. |
| Info | The listening process holds 1.4 to 1.6 GB PSS (pre-existing native memory) and the ROM sometimes kills it at about 2.5 GB RSS; the companion adds nothing measurable. |

## Owner steps (not done by the agent)

- Voice: double-tap the orb, speak, confirm the same listener answers (only one microphone indicator).
- Bluetooth headset: start Talk from the orb with a headset connected.
- Phone restart: restart, unlock, confirm no orb and no crash, open Jarvis once, confirm the orb returns and pairing is intact.
- 24 h unplugged A/B: see BATTERY_BENCHMARKS.md section 7.

## Share Sheet safety (code review, task 6)

`ShareAskActivity` is a user-initiated dialog. The shared text is capped and quoted line by line with a per-request nonce,
and a system line says it is untrusted data. It is sent to the PC only after the user taps "Send to PC", and the PC's own
permission broker still gates every tool. The summariser on the PC is the normal assistant, which does have tools; the quoting
is a mitigation, not a hard barrier. Therefore the hostile-text test must stop at the confirm screen on a real phone (the
emulator report reached the same decision). `ShareRequestTest` covers forged delimiters.

## Restart behaviour (task 8, from code)

- The manifest has no `RECEIVE_BOOT_COMPLETED` permission and no BOOT_COMPLETED receiver. After a phone restart nothing
  of Jarvis runs until the user opens the app (or something else starts it). So the orb is absent after boot.
- On open, `AppShellActivity` starts `JarvisService` when `ServiceStartPolicy.shouldStart` is true (launcher open, or the orb or
  update sync is on). The service is a microphone foreground service, which Android 14+ allows only from a visible
  activity or other exemption; starting from the background after boot would throw, which is why none is attempted.
- The update sync (WorkManager job) is persisted by the system and resumes after boot on its own schedule.
- Owner's manual check: restart, unlock, confirm no orb and no crash, open Jarvis once, confirm the orb returns if it was on
  and that the pairing is intact.

## Features versus companion entry points (from FeatureRegistry and the quick-action catalogue)

Entry points: Tile = one-tap panel tile; Pin = pinnable feature tile that opens the app at that feature (any stable feature,
chosen in the orb customise screen); Chat/Voice = panel chat or talk; Open = open app only.

| Feature | Entry from the companion | Gap |
|---|---|---|
| Ask Jarvis, chat history | Chat, Tile "Recent chats", Pin | none |
| Voice assistant | Voice (double-tap or Talk action) | none |
| Jarvis Live | Pin (opens the classic live tab) | no one-tap call start; open-app only |
| AI Hub, model selection | Tile "Current brain", Tile "Model downloads", Pin | none |
| Brain profiles, AI Security Lab | not pinnable (preview) | by design while unstable |
| Remote desktop, keyboard/trackpad | Pin (opens app) | needs the app screen by nature |
| Privacy Mode | Tiles Privacy on/off (confirm) | none |
| Power controls | Tile Lock PC (confirm), Pin | unlock/switch account: app only (by design) |
| PC file manager | Pin | browsing needs the app |
| PC camera, microphone, sound, talk through PC | not pinnable (preview) | by design while unstable |
| PC status | Tile | none |
| Paired devices, network status | Tiles | none |
| Phone mirroring, keyboard and mouse sharing, media controls | Pin | open-app only |
| File transfer | Tile "Send file to PC" | none |
| Clipboard sharing | Tiles both directions | none |
| Notification sync | Tile (confirm) | none |
| Claude/Codex activity, approvals, running tasks | Tiles | approve/deny of a developer approval is in the Activity tab, not in the panel |
| Scheduled tasks, personal updates | Pin to Activity tab; updates panel in the orb | scheduled tasks: open-app only |
| Reminders | Tiles list and 30 min / 1 h / tomorrow | none |
| Pause, emergency stop, mute, stop request | Safety actions in the panel | none |
| Device revocation | not pinnable (done on the PC) | by design |
| Privacy settings | Tile "What this phone may do", Pin | none |

No code change was made for gaps: none were found that is a missing tile where one is safe; the open-app items are by nature.
