# Changelog

All notable changes, newest first. Iris has not had a public release yet; versions below are internal milestones.

## 2.0.0-beta.4.1 — Phone access with one button (2026-12-24)

- **Set up phone access** in first-run setup and in My devices > Pair. It installs Tailscale, opens its sign-in page, lets only your own
  Tailscale login in, turns the connection on and checks that the address answers. Before, you had to run commands in a terminal, and
  Windows blocks scripts by default.
- The pairing QR code carries this PC's address, so a new phone knows where to go. You type the 6 digits after scanning. Before, a new
  phone that scanned the code had no address and pairing failed.
- Pairing says so when a new phone has no way to reach this PC yet.
- The pairing screen says what a new phone needs first, shows the address to type, and has a separate QR code for a phone that was paired
  with this PC before.
- Iris says so when the phone uses another Tailscale account than the PC, when Tailscale blocks incoming connections, and when a
  device could not be removed.
- The Iris window on this PC keeps working when only one Tailscale login is allowed in. Before, that setting signed it out.

## Unreleased — Lock screen: taps, keys and encrypted PIN typing (2026-12-19)

- The PC live view now shows UAC prompts and the lock screen also on a fresh connection (the picture size was sent as 0 x 0), and an enrolled phone can tap and press Enter/Tab/Esc/Backspace/arrows there (signed input). Settings > Lock screen has Enrol a phone, Remove a phone and Show typing key buttons (administrator approval and the phone's fingerprint are still required), and the desktop switch for lock screen control shows its real state.
- Typing a PIN is encrypted to the unlock helper's own key (`etext`; design in `docs/connect/LOCK_SCREEN_CONTROL.md`). Needs `scripts\setup-unlock.ps1 -Update` once, and the phone trusting the key after comparing its fingerprint. Evidence: unit tests (CNG vs `cryptography`, Kotlin vs Python vector); not yet a real UAC prompt.

## Unreleased — Linux tarball (2026-12-18)

- `scripts/linux/make_tarball.py` builds a reproducible `iris-<version>-linux.tar.gz` plus `SHA256SUMS` from committed files. Tests in `tests/test_linux_tarball.py`. Nothing is published yet: the website keeps saying "no download yet" until a release asset exists.

## Unreleased — CI (2026-12-17)

- **Removed:** the four GitHub Actions workflows (`.github/workflows/*`) and `tests/test_release_workflow.py`. They never ran (billing lock). AppVeyor is the only CI. A signed release build has to be re-created on AppVeyor before any release.

## Unreleased — round three: review fixes, hold-to-talk wiring, pill, Wayland, Linux packaging (2026-12-17)

Six more lanes merged. Everything new is behind a flag and off by default; unit-tested (Linux parts also in WSL), nothing
verified on a real keyboard, microphone, compositor or Linux desktop.

- **Security fixes (found by an adversarial review, each with a regression test):** Background mode and the Drive-consent
  fallback now refuse the pointer-click tools (`pointer_click`, `screen_point_click`); `pointer_click` only clicks in the
  window you approved; the MCP server respects the stored dry-run setting; update downloads re-check every redirect against
  the allow-list.
- **Added (experimental, off):** hold-to-talk wiring (`ptt`: microphone opens only while the chord is held, local
  speech-to-text, voice-channel submit, mic-state feed); confirmation pill (`confirm_pill`: non-modal Now/Cancel countdown for
  approvals typed in the desktop app); Wayland capture and input through xdg-desktop-portal (`linux_wayland`).
- **Linux:** tray and opt-in autostart, a hardened systemd user unit generated from one tested function, `.deb`/AppImage
  build script (never signs or publishes), distro detection with per-family install commands (printed, never run; non-Ubuntu
  needs `--allow-untested`).
- **Fixed:** a dry run whose model answer was blank now reports the recorded steps; scroll and shortcut summaries name the
  window instead of its number.

## Unreleased — round two: Linux backends, act modes, screen stream (2026-12-16)

Eight more lanes merged. Everything is behind a flag and off by default; unit-tested (Linux X11 also under Xvfb in WSL), nothing
hardware-verified on a real Ubuntu desktop or with a physical keyboard. Full suite on the integration branch: see TEST evidence.

- **Linux (experimental):** X11 screen capture (RandR multi-monitor) and pointer/keyboard input over ctypes, refusing while the
  user is on the keyboard or mouse (`linux_capture`, `linux_input`); Wayland refuses honestly pending portal support
  (`docs/linux/WAYLAND_DESIGN.md`); AT-SPI accessibility backend (`linux_a11y`, passwords never touched); volume, media keys,
  lock, power, disk space and clipboard through fixed argv tools; `check_update.py` and `install.sh --update`/`--rollback`
  with SHA-256 verification and no default source.
- **Acting modes:** one `act_mode` setting (Drive, Background, Guide, Dry run) with a Settings switch. Background acts through
  accessibility patterns without moving the mouse or taking focus. Drive now has a one-time revocable consent (`drive_mode`).
  Non-modal confirmation pill event store.
- **Screen awareness (off):** `screen_look` and `screen_point_click`; change-gated in-memory frames with Private mode.
- **Fast decisions (off):** decision model for an extra risk signal; streaming-action library (not wired); instant click,
  double click, right click and `type <text>`.
- **Voice (off):** PC hold-to-talk logic (`ptt`) and early endpointing; microphone capture is not wired yet.
- **Owner tools:** `scripts/verify_live.py`, a guided live-verification kit that records owner-judged evidence.

## Unreleased — parity and Linux groundwork (2026-12-17)

Eight parallel lanes merged; unit-tested only, nothing hardware-verified. See `docs/product/MASTER_ROADMAP.md`.

- **Added (experimental, all off by default):** Guide mode and a click-through overlay window (`guide_mode`, `overlay_companion`);
  an Iris MCP server for Claude Code and Codex (`mcp_server`, `mcp_server_live_actions`); per-app notes (`app_memory`) and
  display facts for the model; a platform layer for desktop automation with fail-closed Linux stubs (`linux_capture`,
  `linux_input`, `linux_a11y`).
- **Added:** a local per-request action timeline (durations, tool names and risk tiers only; `IRIS_TIMELINE=0` turns it off),
  `assistant.py --replay`, `scripts/bench_request_latency.py`, `scripts/bench_voice_offline.py`, and the audits
  `docs/linux/CONNECT_LINUX_AUDIT.md` and `docs/voice/OFFLINE_VOICE_AUDIT.md`.
- **Security:** `type_text` refuses a focused password box; every helper subprocess is windowless; the pinned-fingerprint
  probe is allow-listed in `security_check`.
- **Fixed:** streaming routes (camera, mic, audio, input sharing, live relay) could hang when stopping on Python 3.11
  (`wait_for` swallowing a cancel); the MCP HTTP server refused requests without reading the body.
- **Linux:** Iris Connect refuses clipboard sync, shared-folder serving and delete, input sharing and Windows network
  detection with clear messages instead of errors.

## Unreleased — dry run (2026-12-16)

- **Added:** *Dry run.* Say "dry run: <request>" and Iris plans and checks it as usual but does nothing and asks nobody;
  every step comes back as "would do X". Read-only tools still run so the plan uses the real screen. Setting
  `dry_run` does it for every request. All rules (pause, Stop, modes, channels, untrusted-content gate) still apply and
  each simulated step is audited. See `docs/security/DRY_RUN.md`.

## Unreleased — safer, faster screen control (2026-12-16)

Ideas from Freefall (MIT, github.com/walidboulanouar/freefall), written fresh for Iris. Windows PC. Not released.

- **Added:** *Input guard.* Pressing Esc twice within a second stops the running request, and touching the keyboard or
  mouse while Iris is typing or clicking stops it too, so Iris never types over you. Only physical input counts:
  Iris's own input and the phone's remote control are ignored. It stops the request (like the phone's Stop), it does
  not pause Iris. Setting `input_guard` (on by default). See `docs/security/INPUT_GUARD.md`.
- **Added:** instant screen commands without a model: "scroll down/up [N | a bit | a lot]", "page up/down", "next/previous
  tab", "zoom in/out", "press ctrl+t" (only the allowed shortcuts), and "again" / "a little more" within 15 seconds of
  a scroll. They run on the window in front through the same broker, approvals, pause and audit as every tool call.
- **Fixed:** password boxes are no longer listed by `screen_elements`, their text is not read by `read_window`, and
  `screen_act` refuses them.
- **Fixed:** `screen_act` checks that the numbered control is still the same one (type and name) right before it clicks,
  and asks for a fresh `screen_elements` if the window changed.

## Unreleased — "Hey Iris" only (2026-12-08)

- **Changed:** "Hey Iris" is the only wake phrase, on the phone and the PC. "Hey Jarvis" no longer wakes anything. This is
  the owner's decision, made knowing the measured results: 18 of 20 in a normal room, 95th percentile latency 300 ms,
  8 of 20 with TV or music, and a false-trigger run that did not finish. Not described as "supported".
- **Android:** the live wake path loads the Hey Iris model (threshold 0.5, cooldown 2 s) from a build-time input,
  `-PirisWakeModel=<path>` (`scripts/build-android-iris.ps1`; swap the model by replacing one file). The model is not in git.
  A build without it has no voice wake, says so in Settings and the notification, and Talk still works.
  Removed: the Hey Jarvis model, the openWakeWord pipeline, personal wake training and the `wake_hey_iris` setting.
  "Wake word test" is now "Wake word check" and shows the model's SHA-256.
- **PC and web:** the PC wake mode recognises "Hey Iris" in the transcript only; the old PC wake model is no longer used.
  User-visible "Jarvis" text renamed to Iris in the server pages, voice call page, help articles and website; internal
  identifiers are unchanged. The remaining-name ratchet baselines went down.

## Unreleased — public launch preparation (2026-11-29)

### Desktop

- Grouped navigation with icons, favourites and Ctrl+K search. Overview shows devices, quick actions and connection state.
  Choose System, Light, Dark or AMOLED, reduce motion, and use accessible confirmation dialogs.
- Open Quick ask from the tray or with Ctrl+Alt+J. The small window stays on top, and Esc hides it.
- Typed chat streams replies for supported models, with Stop and Retry controls.
- Preview: browse, upload and send shared files to the Recycle Bin in a two-pane file manager.
- Live call accepts spoken approvals and quieter speech.
- Preview: Check for updates in About shows GitHub release links, installer sizes and SHA-256 checksums on request.

### Android

- This phone shows pairing status, the PC address and permissions. The permission guide opens on first run.
  Preview: enter an address during public-build setup, change it later, and check GitHub for updates from This phone.
- Preview: try the native Home, AI, Devices, Activity and Settings screens from This phone.
- Wake word detection is more reliable. Preview on Android 13 and later: say “Hey Jarvis” and your request in one breath.

### Connect

- Preview: drag in touch mode or use a trackpad with click buttons, a Drag switch and a scroll strip.
  A held mouse button releases if the phone disconnects.
- Preview: the remote desktop toolbar groups controls and hides in full screen. The LIVE indicator shows frame rate
  and timing for the PC, phone and connection.
- Phone mirroring stays connected on slow links. PC media controls can play, pause and skip tracks on the phone.
- Preview: switch on Privacy Mode from Desktop. Privacy Mode mutes the PC speakers and restores screens and sound
  after a crash.
- Preview: ask Jarvis to list phones, check the battery, send links or text, ring a phone or control media.
  Phone actions follow device permissions, and Pause clears queued actions such as sends and rings.

### Intelligence

- Optional Colibri deep brain remains off by default. Added benchmarks for comparing brains.
- Models recommends options for your PC. Preview: install a recommended model or choose an installed everyday model.
- Preview: turn on Deep in Chat for a request. Chat keeps the toggle across views and shows which model answered.
- Settings shows whether your own provider keys are stored. Preview: add, replace or remove keys from Settings.
- Local chat keeps the model warm between requests and uses a stable prompt layout for caching.

### Security

- Web pages are read only when the connection reaches a public address. Open on PC checks that two DNS lookups agree
  and blocks unresolved names, disallowed local destinations and non-standard ports.
- Jarvis controls its browser over a private pipe and closes it when the server stops.
- Secure session cookies use the direct or trusted proxy connection. The phone and HUD pages only load local scripts.
- Claude Code requests bypass the Windows command shell. Phone file copies require approval or a standing grant.
- Removed devices lose their LAN connection. Waiting for phone updates no longer ties up other requests.
- Preview: Android Pause uses the live control route, address changes protect the previous PC's key, and other apps
  can no longer open the Screen tab.

### Release tooling

- Apache-2.0 for Jarvis's own code, with NOTICE and THIRD_PARTY_NOTICES. The source is now in a public repository.
- Preview: Desktop setup bundles the server and offers optional voice, NVIDIA acceleration and Ollama.
  The Windows installer is unsigned.
- Android release signing is set up, and the signed APK and app bundle were checked.
- Added install and release-candidate checks for sign-in, speech, privacy and version matching.

### Website

- The public site is live. The download page shows when a public build is available and gets installer links and
  SHA-256 checksums from published GitHub releases.
- The screenshot gallery appears when screenshots are available.

## Jarvis Connect C1–C10 (2026-11-27 – 2026-11-28)

Device registry and per-device permissions, secure pairing, H.264 remote desktop, Privacy Mode, files and transfers,
phone notifications on the PC, clipboard, phone screen on the PC, continuity (links, text, ring, media keys), calls and
replies. Details: docs/connect/CHANGELOG.md.

## Jarvis 2.0 (2026-11-26 – 2026-11-27)

Security audit and fixes, a modular core with one permission check, Jarvis Desktop (Tauri), tasks, memory, MCP and
skills, maintenance tools. Details: docs/v2/.
