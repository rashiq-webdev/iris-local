# Changelog

All notable changes, newest first. Iris has not had a public release yet; versions below are internal milestones.

## 2.0.0-beta.6 (not published yet) — Use one PC from another (2026-12-29)

- **My devices has a new tab, Other PCs.** Connect to another PC of yours that runs Iris with the code it shows, then see and control its
  screen, copy files both ways and copy text. The other PC decides what this one may do. At home or over Tailscale. Not yet tried with two real
  PCs. Details: `docs/connect/PC_TO_PC.md`.
- **Tasks that did the work no longer say they failed.** An action that worked in an earlier step counts for the step that asks for it, a reply
  in which the model copied the word `tool_name` from its instructions is understood, and a browser closed in between is opened again. Looking
  at the screen, or saving a note, is no longer accepted as proof that something was typed or closed.
- **The assistant answers to Iris everywhere** the old name was still needed, and texts, guides and code say Iris. Names that installed copies and
  paired phones depend on are unchanged.

## Unreleased — The home Wi-Fi is used when it is there (2026-12-25)

- **The phone's live view of the PC goes straight over the home Wi-Fi** when that way is proven. Before, it always used the saved address: with
  a tunnel or Tailscale saved, every picture took that way, also at home. It moves over by itself a few seconds after the home Wi-Fi is proven,
  and goes back to the saved address if the Wi-Fi fails. The connection is signed and trusts only the paired PC's certificate.
- **A slow moment in Windows no longer closes the home Wi-Fi.** When Windows did not answer which networks are Private, Iris took that as "none"
  for a minute and refused the phone. Now it asks again within seconds, and once more before it refuses a phone. Without an answer the last
  real one counts for at most two minutes, then nothing does. A network Windows calls Public is refused as before.
- **Iris asks Windows directly which networks are Private**, in about 20 ms, instead of starting PowerShell each time. On a busy PC PowerShell
  did not answer for more than two minutes and the owner's own Wi-Fi was still refused. PowerShell is now only the second try. Unchanged: a
  Public network is refused, and no answer for 2 minutes counts as not at home.
- **One slow answer no longer moves the phone off the home Wi-Fi.** The app asks the PC for a sign of life first, and asks again on the same
  route when it gets one. Only without a sign of life does it use another way. Anything that does something on the PC is never sent twice.
- After a refusal the phone tries the home Wi-Fi again after 30 seconds, then after growing waits up to 5 minutes. Before, it stayed away for
  5 to 10 minutes, and an open app window could stay away until it was opened again.
- **The on-phone AI model is loaded when it is needed** and leaves memory after 5 minutes without use (it takes about 2 GB). The first phone command
  after a break takes a few seconds longer. "Hey Iris" uses its own small model and is not affected.

## Unreleased — A calmer, clearer desktop app (2026-12-25)

- The highlight slides to the menu item or tab you choose, and screens fade in. Everything stands still with "Reduce motion" or the
  Windows animation setting.
- Refresh and Check again show that they work, and say "Updated" only when new data really arrived.
- Loading screens hold the place of what is coming, so the page jumps less.
- The message box glows softly while you type.
- Fixed: Send and the session state were cut off in Developer; a long list of sessions stretched every card on Home; the arrow keys in
  search could move to a line you could not see; the knob of the "Reduce motion" switch sat above its track.
- When Iris is paused, every screen says so and has a Resume button.
- Something that waits for your approval shows on every screen, with its whole text.
- Ask Iris starts with examples you can press. Activity shows your reminders. AI Hub describes models in plain words.
- Narrow windows keep every button in reach.
- My devices > Pair is two steps: let the phone reach this PC, then pair it. The rarely needed ways are folded away.
- If anyone on your Tailscale network can still open the sign-in page, a warning says so, and one button lets in only your own account.
- Files starts with the folders people share most and says what to do next. Security shows its record in plain words, with the technical
  lines one press away. The long Settings page has a row of links to its parts.
- Android: Home says what is wrong and offers one button to fix it. Approve and Deny show that the answer is on its way, and say so when the
  PC did not confirm it. The check-code screen shows the full warning, in your language, and its buttons stay in reach. Sending a file never
  says "Done" when a file did not arrive. Buttons grow with large text. The models tab is called AI Hub.

## Unreleased — Easier from the first minute (2026-12-24)

- **The first AI model downloads on a new PC.** The setup wizard and AI Hub start Iris's own Ollama first. Before, the download could fail
  because nothing was running yet.
- Setup downloads carry on where they stopped after a dropped connection, or when setup is run again. Setup waits for a slow first start
  and says plainly why Iris didn't start.
- Iris Desktop has buttons to repair Iris and to add parts you left out, such as voice.
- **The update check sees betas.** A beta is offered newer betas and the finished release. Betas 1 to 4 can't do this, so update from them by hand.
- A PC without a local AI model still does quick commands and cloud answers. Messages say what to press next, not which script to run.
- Android: scan the QR code before setup, pair again from a link, see what Tailscale is doing, and get a clear reason when pairing fails.
- An email draft opens when no address was given.
- Help, README, the website guides and the privacy text use the real screen names and steps that work with only the app installed.
- Linux: `scripts/linux/iris.py` opens Iris, gets a model and pairs a phone without the desktop app.

## Unreleased — Early macOS support, not tried on a Mac (2026-12-24)

- Code, installer and guide for Apple silicon Macs with macOS 14 or later. It has only been tested with a pretend Mac inside the test suite.
  There is no voice or screen control on macOS yet. See `docs/macos/MACOS_SUPPORT.md`.

## 2.0.0-beta.4.1 — Phone access with one button (2026-12-25)

- **Set up phone access** in first-run setup and in My devices > Pair. It installs Tailscale, opens its sign-in page, lets only your own
  Tailscale login in, turns the connection on and checks that the address answers. Before, you had to run commands in a terminal, and
  Windows blocks scripts by default.
- The pairing QR code carries this PC's address, so a new phone knows where to go. You type the 6 digits after scanning. Before, a new
  phone that scanned the code had no address and pairing failed.
- Pairing says so when a new phone has no way to reach this PC yet.

## Unreleased — Website security review (2026-12-24)

- The website blocks every inline script (`script-src 'self'`): `website/scripts/csp.mjs` moves the ones Next.js writes into files after the build and stops the build if one is left. `node scripts/csp.mjs https://openiris.in` checks the live site. Next.js is 16.5.3.
- The download page says which beta each platform's build is and links to the checksums on GitHub. `scripts/release_metadata.py` records the release's `SHA256SUMS.txt` and which files it lists.
- Privacy, FAQ, Help and the guides now agree on how a phone reaches the PC: Tailscale, home Wi-Fi (off by default) or your own WireGuard VPN (experimental, not for pairing). They also say that a pairing code lasts 5 minutes and stops after 5 wrong tries.
- Security problems: the site has `/.well-known/security.txt`, which leads to GitHub's private report form. Renew its `Expires` date before 30 November 2027.

## Unreleased — Security review fixes (2026-12-24)

What changes for you after the update:

- **Browsers signed in with the call PIN can do less.** From another device, such a browser can now only talk to Iris. It could also
  see and control the PC screen, use Claude Code and Codex, and unlock the PC. This also applies to browsers that are signed in
  already. To allow more: Iris Desktop > My devices > Pair > PIN sign-in (or `iris-settings remote-pin allow assistant screen.view`).
  Paired phones, Iris Desktop and the window on this PC are not affected.
- **PIN sign-in from other devices can be turned off** in the same place (or `iris-settings remote-pin off`). Iris suggests it once a
  phone with its own security key is paired. It ends the browser sessions other devices opened with the PIN.
- A phone that registers through a PIN sign-in gets only what that sign-in may do.
- **Knowing the PIN is not enough to approve anything.** A browser signed in with it can say no to a waiting action, not yes: not to Iris, a
  background task, or a Claude Code or Codex prompt. The same goes for a phone that registers with only the PIN, also when it says "yes" on a
  call, until you turn on **Trusted** for it in Iris Desktop > My devices or accept its security key. Phones that are paired already, and
  phones paired with a code from the PC, are not affected. If you let PIN browsers control the screen, they can still click on it.
- **Wrong PINs lock only the one who types them.** They are counted for each Tailscale login and for this PC, and a restart no longer
  resets the count. After 5 wrong PINs: wait 5 minutes. After 10: wait 30 minutes. After 15: locked until you press **Let them try
  again** in Iris Desktop > My devices > Pair > PIN sign-in (or run `iris-settings remote-pin unlock`). The right PIN starts the count again.
- **New call PINs have 8 digits.** Your old 6-digit PIN keeps working; Iris Desktop suggests a new one. Making a new PIN unpairs every
  phone and signs out every browser, so Iris asks first and never does it by itself.
- **Turning on phone access now lets in only your own Tailscale login.** `remote-call.ps1 Enable` reads it from Tailscale and says which
  one it set; it does not turn anything on when it can't read it. Before, everyone on your tailnet could reach the sign-in page. To use
  another login: `.\scripts\remote-call.ps1 AllowLogin -Login you@example.com`. If phone access was already on, nothing changes by
  itself: Iris Desktop > My devices > Pair now shows this command.
- **A newly paired phone can only talk to Iris.** To let it see or control the PC, use Claude Code and Codex, or unlock the PC, switch that
  on in Iris Desktop > My devices. Phones you paired before keep everything they were allowed to do, until you
  pair them again.
- **Iris answers only to its own addresses:** `127.0.0.1:8765`, `localhost:8765`, `[::1]:8765` and, while phone access is on, this PC's
  Tailscale name. A web page that points its own name at your PC is refused. If you put your own web proxy in front of Iris, it must send
  one of these as the Host.
- **Update the phone app too.** On home Wi-Fi and over your own VPN, the phone now signs the whole request, not only its address. A phone
  you paired before keeps working with the old app during this release; the next release will need the new app. If you pair a phone
  that still has the old app, home Wi-Fi and the VPN won't work until you update the app. Tailscale works either way.
- For developers: the Linux CI job installs only fixed versions of uv, rustup and the Python packages, each checked against a checksum
  (`requirements/linux-ci.lock`).
- The window on this PC signs in without putting its secret token in an address. Nothing changes for you.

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
