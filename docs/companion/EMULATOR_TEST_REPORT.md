# Jarvis 2.0 emulator end-to-end test (main b876d42), 2026-12-06

Rig: Android emulator `jarvis_emu` (Pixel 7, android-35 google_apis x86_64, software-rendered, `-ports 5580,5581`), the debug APK built from main,
paired to the owner's real PC (6-digit code, device `<emulator device id>`). Screenshots: a local screenshots folder.
All timings, if any, are "emulator, software-rendered" and are not phone numbers. (Work in progress: this file is appended as the run goes.)

## Setup notes
- adb: the emulator registered with the default adb server (5037), not the 5038 one; every command used `-s emulator-5580` only. Owner's phone never addressed.
- A build from a worktree without `android/local.properties` has an empty PC address (`BuildConfig.JARVIS_URL`) and opens Setup. Not a product bug; copy local.properties (gitignored).
- Emulator device got these grants for the test (PC, via Desktop): assistant, screen.view, screen.input, agents, pc.power (defaults), plus clipboard, files.write, files.read, notifications, privacy, models. Revoked at the end by removing the device.

## Results (A..G), PASS/FAIL/NOT TESTED
| Area | Case | Result | Evidence |
|---|---|---|---|
| A | Install, first run, pairing by code, native Home online | PASS | 02_paired, 03_shell: "PC online" |
| A | Tabs Home/AI/Devices/Activity/Settings render and navigate | PASS | tab_*.png, no crash |
| A | Update in place (`install -r`) keeps pairing | PASS | still "PC online", device key file kept |
| B | Overlay permission already allowed in image; Turn on -> orb | PASS | window ty=APPLICATION_OVERLAY 147x147, 06_after_turnon |
| B | Collapsed orb NOT_FOCUSABLE; taps outside reach app | PASS | `fl=NOT_FOCUSABLE NOT_TOUCH_MODAL`; tapping Chrome icon beside the orb launched Chrome |
| B | Drag, snap to edge | PASS | frame (912,1339) -> (21,725) left edge, f1.png |
| B | Drag-to-dismiss | PASS | toast "Jarvis is hidden. Turn it back on in Jarvis > Settings > Floating orb." |
| B | Tap opens panel; unread badge | PASS | 07_panel, p1.png |
| B | Back key closes the panel | FAIL (finding F-3) | panels are NOT_FOCUSABLE, Back goes to the app below; tapping outside closes (window count 1 -> 0) |
| B | Orb after app update/process death | FINDING | orb is gone until a service start (see F-2) |
| C | PC status tile | FAIL then fixed | 404 from `/api/v1/live`; fix in 7f4583d |
| C | What this phone may do | PASS | lists "See shared files: not allowed", matches grants |
| C | Approvals / Recent chats / Reminders list / Remind in 30 min / Model downloads / Paired devices | PASS | w_*.png; reminder #19 verified on PC then deleted |
| C | Privacy on: first tap asks, no PC call without second tap | PASS | c1.png; no privacy audit entry |
| C | Send file to PC (picker, jarvis-e2e-test.txt) | PASS with grants files.read+files.write | audit `connect_files uploaded` 16 B; file landed in share "Pictures" (not an inbox) and was deleted |
| C | Send file without files.read | FINDING | the tile lists shares with `files.read`; a files.write-only device gets "refused: not granted" (audit) |
| C | Claude Code now / Codex now / Running tasks / PC status (after fix) | PASS | PC status matches /api/v1/status; Claude "4 sessions, 1 working" matches the PC |
| C | Clipboard to PC (tile) | PASS (flow), content NOT verifiable | "Copied to the PC."; audit length only. Emulator clipboard is shared with the host's, so the test text could not be isolated |
| C | Broker: clipboard grant removed -> PC refuses with its own reason | PASS | "This device isn't allowed to: share the clipboard. Change it in Jarvis Desktop > Devices." (cc_noclip.png) |
| C | Lock PC / Privacy on: first tap only asks, never confirmed | PASS | c1.png, x_status.png; no PC call in audit |
| C | Revoked device refuses everything | NOT TESTED | the device was revoked only at the end |
| B | Runtime revoke of overlay while orb shown (appops deny) | PASS | orb window removed, process alive, orb back after allow |
| B | Rotation (wm size swap) | PASS | orb moved to the right edge (2232,472) and back; small ~25 px vertical drift after the round trip |
| B | Force-stop | PASS | orb, service and notifications gone; no restart until the service is started again (F-2) |
| B | Reduced motion (animator_duration_scale 0) | PASS (no crash) | orb panel opens |
| B | Double tap voice, long press customize, swipe minimize, TalkBack actions, emergency stop tap, mute/resume | NOT TESTED | adb taps cannot do reliable multi-touch/gestures on the overlay; emergency stop button is present in the panel |
| D | Events arrive: pc_link, transfer finished, action refused | PASS | EventStore file, `dumpsys notification` (channel companion_updates, importance low, grouped) |
| D | Read round trip by tapping a card | PASS | events.json `read:true` |
| D | Updates panel is FLAG_SECURE | PASS | screenshots show black; `dumpsys window` fl=...SECURE |
| D | Lock-screen redaction | PASS (structure) | every companion notification is vis=PRIVATE with a publicVersion ("Jarvis / N new updates"); the real lock screen was not rendered |
| D | WorkManager job | PASS | `androidx.work.systemjobscheduler:u0a209/1` registered |
| D | Briefing preview, rules add/list/remove, memory edit/export/delete-one/delete-all(confirm), prefs | PASS | PC API as Desktop with device=emulator id: briefing text; rule added then removed; memory edit by PC refused 403; delete-all without confirm 400 |
| D | Phone-key prefs round trip / other device id 403 | NOT TESTED | needs the device key (Keystore-encrypted); covered by tests in tests/test_companion_personal* |
| D | DND mapping, quiet hours, dedupe, offline queue, snooze/dismiss, doze sync resumption | NOT TESTED / INCONCLUSIVE | no safe way to trigger a fresh event on demand (a due reminder would alert the owner's PC); offline taps were not verifiable |
| D | Widgets / QS tile / shortcuts | PARTIAL | JarvisTileService and widget receivers registered in the package; not placed or tapped |
| D | Share sheet with hostile text | PARTIAL | ShareAskActivity shows the choice sheet only (Summarize, Translate, ...), nothing sent, PC not locked; sending it to the PC's tool-using brain was NOT done (would risk locking the owner's PC); covered by ShareRequestTest |
| E | Live view with ?stats=1: page reports stats, PC client-stats route shows them | PASS | window.jarvisVideoStats, read_client_stats.py (emulator, software-rendered: ~22-25 fps, not phone numbers) |
| E | Profiles saver/low/high/smooth/balanced | PASS | stats grouped per profile and engine |
| E | Python served without exe; Rust served with exe+sidecar; stop/restart feed | PASS | stats backend=python / rust |
| E | Kill Rust worker mid-stream | PASS | audit `native_fallback exit_midstream`, feed continued on Python |
| E | Remove exe -> Python | PASS | backend=python; exe, sidecar, bin\ removed |
| E | Probe window (pointer nudge) | NOT TESTED | the probe moves the PC pointer; the rules forbid input to the PC desktop |
| F | Non-JSON POST -> 415, no auth -> 401 | PASS (as Desktop) | clipboard/pc and reminders/add 415; 401 without auth |
| F | Clipboard text not in audit/logs | PASS | grep of audit.jsonl, audit.1.jsonl, video-worker.log, process-logs (lengths only) |
| F | Orb never grants itself a permission | PASS (by observation) | no grant changed except by the PC-side calls |
| G | Trim memory, airplane mode, doze with orb up | PASS | orb and process survive, no crash |
| G | Uninstall/reinstall leaves no orb | PASS | overlay window count back to 1 (not ours), fresh setup guide |

## Defects and findings
- D-1 (medium, FIXED in 7f4583d): the Companion "PC status" tile and the lock-screen availability call used `GET /api/v1/live`, which the PC does not serve (404, tile said "The PC couldn't do it (error 404)"). Now `/api/v1/status`. tests/test_android_api_paths.py checks every /api/v1 path in the app against the server's routes (failed before, passes after); RemotePcActionsTest updated; testDebugUnitTest passes.
- F-2 (medium, open, design): with the native shell as the default, a cold start does not start JarvisService, so "Turn on" shows no orb (and none after an app update or force-stop) until something starts the service (the classic screen, a call). The setup screen says only "The orb shows while Jarvis is running." Suggestion: start the service when the orb or updates sync is on and the app opens.
- F-3 (low, open): Back does not dismiss the panel/updates (windows are not focusable); CompanionPanelView.dispatchKeyEvent only works while focusable. Tapping outside dismisses.
- F-4 (low, open): "Send file to PC" lists shares with the files.read grant, so a device with only files.write is refused ("not granted") although it may upload. The file went to the "Pictures" share because no inbox is set.
- F-5 (info): the pc_link events include other devices' names (the owner's phone going offline appears on the emulator).
- F-6 (info): the pairing grants the new device pc.power by default; a stale key after reinstall shows "PC rejected the status request" on Home.
- The orb's panel result text overlaps and scrolls under the tile grid on a short panel (cosmetic).

## Logcat
`adb logcat -d`: 0 FATAL EXCEPTION, 0 crash-buffer entries, no ANR, no StrictMode lines from com.jarvis.local during the session. Warnings seen: HWUI "Failed to initialize 101010-2 format" (emulator GPU), "Toast already killed", "Input channel ... disposed without first being removed" (overlay windows), "Noting op not finished" (AppOps code 24, overlay).

## Not testable in an emulator
Real microphone/wake word and voice calls, GPU video decode and real performance numbers, OEM background-kill behaviour, real network routes (the emulator reaches the PC through the host), lock-screen rendering, TalkBack.

## Restore (verified)
- emulator device <emulator device id> revoked: devices list shows only the owner's phone.
- companion_enabled false (the key was absent originally = default false; now written as false), events cleared (removed 4), memory delete-all ok. video_engine auto / native_accepted true (never changed).
- exe + sidecar + bin\ removed; live folder `git status --short` shows only `?? scripts/wake-probe.ps1`; jarvis-video process count 0; bench lock released.
- reminder #19 deleted (only the owner's #18 remains); jarvis-e2e-test.txt deleted from the Pictures share (the share the PC chose) and the phone/temp copies; PC clipboard restored to the original text (126 chars, same length) after being overwritten by the emulator's clipboard (179 chars) during the test.
- emulator killed (`emu kill`), adb forward removed, owner's phone never addressed (every command used `-s emulator-5580`).

## Follow-up fixes (branch emulator-e2e)
- F-2: AppShellActivity starts the listener service on any open when the orb or update sync is on (a launcher open always did); the orb setup screen starts it when turned on (asks for the microphone first, the service is a microphone service). Companion off: nothing new starts. Not verified on a device (pairing needed).
- F-3: panel windows (panel, chat, updates, customize) are focusable while open so Back reaches them; the collapsed/minimized orb and an approval stay non-focusable. Cost: an app underneath loses key focus while a panel is open.
- F-4: "File transfer" (Send file to PC) now needs files.read (lists shares) and files.write (upload). The PC upload routes alone need only files.write, but the share list route needs files.read. The "Pictures" inbox choice is unchanged.
- Open: tile result text overlapping the grid on short panels (not reproduced without the emulator).

## Verification of the follow-up fixes (2026-12-07, emulator, debug build of the branch emu-verify)
Same emulator image (software-rendered, wiped and reinstalled, paired again by a 6-digit code). Not phone numbers.
Rig notes: the default adb server showed the emulator as offline/unauthorized, so a private adb server was used and the
emulator was reached through its adb TCP port; the PC name did not resolve inside the emulator until a tiny local
name-resolver stub answered it (the emulator was started with that resolver as its DNS server). Both were removed afterwards.

| Fix | Case | Result | Evidence |
|---|---|---|---|
| F-2 | Companion on, orb enabled, app force-stopped, launcher open | PASS | orb window present again (overlay 147x147) with the service running |
| F-2 | Orb setup screen "Turn on" with overlay allowed | PASS | orb appears at once, no restart needed |
| F-2 | Companion off, force-stop, launcher open | PASS (no orb) | no overlay window. The listener service does start on a launcher open (the pre-existing launcher rule: microphone allowed and paired), so "no service" holds only for non-launcher opens, which are covered by ServiceStartPolicyTest, not driven here |
| F-3 | Back with the orb panel open | PASS | companion windows 9 -> 4 (panel gone, collapsed orb stays) |
| F-3 | Back with the Updates panel open (it is FLAG_SECURE, shows black) | PASS | same, orb stays |
| F-3 | Collapsed orb lets taps through | PASS | flags NOT_FOCUSABLE NOT_TOUCH_MODAL; tapping a launcher icon beside the orb opened that app |
| F-4 | Device with files.write only, tile state | FAIL, then fixed | the tile stayed usable and the picker opened: the app never knew its own grants (the snapshot always passed none), so the F-4 gate in the feature registry was dormant. The PC refused only after the file was picked |
| F-4 | After the fix: files.write only / files.read only | PASS | Send file to PC greyed (also the other tiles whose grants are missing) |
| F-4 | After the fix: files.read and files.write | PASS | tile enabled |

Fix for F-4 (commit on emu-verify): `/app/connect-info` now also returns the calling device's own grants; ConnectSync stores
them (DeviceGrants) and the orb reads them. An older PC or a missing file means "unknown", so tiles stay usable and the PC
still decides on every call; nothing here grants anything. Tests: tests/test_connect_pairing (server), DeviceGrantsTest
(parse, unknown vs none, file round trip, the Send-file gate from saved grants). On the emulator the phone half was driven by
placing the saved grants file, because the running PC build predates the new field; the server half is covered by the test.

Cosmetic: the tile result text on a short panel. Reproduced with "What this phone may do" (seven lines): the text now takes
most of the panel and pushes the tile grid down to about one and a half rows, which stay scrollable, but nothing overlaps or is
hidden in this build. No layout change was made (a cap on the result height would have to hide or scroll data).

Restore: the test device was revoked on the PC (only the owner's phone remains), the pairing window was cancelled, the emulator
was stopped, the private adb server and the resolver stub were stopped, no port forwards were left, no reminders, files or PC
settings were created or changed, and the live checkout stayed clean.
