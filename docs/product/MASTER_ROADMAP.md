# Master roadmap (updated 2026-12-16)

Replaces the milestone list in `ROADMAP.md` as the working plan. Older detail stays in `RELEASE_ROADMAP.md` (A to G) and
`IMPLEMENTATION_STATUS.md` (evidence). All tracks run in parallel, each in its own git worktree and branch. Nothing is
released, pushed to `main`, deployed or installed on a device without the owner's approval.

## Rules for every lane

- Work in your own worktree and branch (`feat/<lane>-<topic>`); never edit the live folder; commit locally.
- Evidence is labelled honestly: unit test, WSL, hosted CI (AppVeyor), emulator, AI-simulated, physical device, live human.
  A mock never counts as hardware verification. No fabricated results.
- Experimental behaviour sits behind a feature flag, off by default (registry below).
- Core features must work offline with no paid API key. Models must fit the dev PC: RTX 4070 laptop GPU, **8 GB VRAM**,
  32 GB RAM. Any model or speed claim is published only as measured.
- Prefer Rust for hot native paths (capture, input hooks, video) where it pays off; Python stays the glue.
- Existing behaviour is preserved: the full Windows suite and the Linux suite stay green.
- Licences: reuse only compatible open-source code, keep notices, update `THIRD_PARTY_NOTICES.md`.
- Never put credentials in the repo, logs or reports.

## Workstream 1: Linux (Ubuntu LTS first)

State: platform layer, installer, systemd units, `.deb` and AppImage built by AppVeyor (Ubuntu 22.04) and launched under
WSLg (Ubuntu 26.04); server and first chat verified in WSL. Evidence: `docs/linux/LINUX_SUPPORT.md`, `DESKTOP_UBUNTU.md`.

| Area | Windows | Linux today | Next task (lane) |
|---|---|---|---|
| Package: `.deb`, AppImage | NSIS installer | built in CI, launched in WSLg; not on a real Ubuntu desktop | real-machine test (owner or VM) |
| Platform layer | n/a | done: data root, `winapi` stub, secret store, process groups | keep green |
| Screen capture | DXGI / GDI, H.264, tiles | missing | X11 (XShm / RandR) and Wayland (xdg-desktop-portal ScreenCast + PipeWire) behind one `capture` interface (L-capture) |
| Accessibility | UI Automation | missing | AT-SPI over D-Bus backend for `screen_elements` / `screen_act` (L-a11y) |
| Keyboard and mouse automation | SendInput | missing (desktop tools refused) | XTest on X11; RemoteDesktop portal on Wayland; permission-aware, fail closed (L-input) |
| Clipboard | works | not audited | audit then `wl-clipboard` / X11 selections (L-system) |
| File sharing | works | off on purpose | enable with an XDG-safe root check (L-system) |
| System controls | volume, lock, power | not audited | `pactl`/`wpctl`, `loginctl`, `systemctl` mapped to the same tools (L-system) |
| Microphone, audio, local voice | WASAPI, local STT/TTS | untested | PipeWire/PulseAudio test, local whisper and TTS on CPU and CUDA (L-voice) |
| GPU acceleration, Ollama | CUDA verified | Ollama runs (CPU in WSL); NVIDIA GPU untested | NVIDIA driver detection, `ollama` GPU check in `install.sh` (L-gpu) |
| Iris Connect | full | server runs; pairing, file, camera, input not tested | Connect compatibility audit and tests (C-linux) |
| Tray, autostart | tray | tray registered; autostart toggle untested | test on real desktop |
| systemd, updates, uninstall | tasks | units and `uninstall.sh` done; **updates missing** | signed update check and `install.sh --update` (L-update) |
| Distros | n/a | Ubuntu only | Debian, Fedora (`.rpm`), Arch (PKGBUILD) after Ubuntu is stable (L-distro) |

Reference code with a compatible licence: Freefall's Linux client (`clients/linux`, MIT) for X11, portal and AT-SPI
ideas; it was never run on real hardware by its author, so treat it as a sketch.

## Workstream 2: Freefall parity

The full matrix is `FREEFALL_PARITY.md` (36 rows). Lanes: F-core (modes, instant commands, decision model, streaming),
F-overlay (companion and Guide), F-vision (screen stream, grounding, multi-monitor, private mode), F-memory (app memory),
F-timeline (timeline, replay, latency benchmark), F-mcp (MCP server), F-voice (push to talk, endpointing).
Done on 2026-12-16 (unit tested, not hand-verified): input guard (Esc twice, touch to stop), instant scroll / tab /
zoom / press / again, password-box skip, control re-check, dry run.

## Other tracks (continue)

| Track | Next work |
|---|---|
| Iris Connect | phone verification list in `docs/product/IMPLEMENTATION_STATUS.md` (needs the owner at the phone); Linux compatibility (C-linux) |
| Voice AI | offline voice stack on the 4070: STT, TTS, wake word, Tamil; benchmarks; hold-to-talk (V1, F-voice) |
| Security | open `security_check` findings on main, `type_text` into a focused password box, M14 DevTools port, `read_webpage` rebinding (S1) |
| Beta 2 stabilisation | flaky timing tests, evidence reports, owner checklist (`OWNER_CHECKLIST_BETA2.md`) (B2) |
| Intelligence, UI, distribution, website | unchanged from `RELEASE_ROADMAP.md` |

## Feature-flag registry (all default off; setting name in `state.DEFAULTS`)

| Flag | Lane | What it turns on |
|---|---|---|
| `dry_run` | F-core | every request is a dry run (already shipped; "dry run:" works without it) |
| `ptt` | F-voice | PC hold-to-talk hotkey |
| `overlay_companion` | F-overlay | floating companion and Guide drawing |
| `screen_stream` | F-vision | change-gated frames to a vision model |
| `visual_grounding` | F-vision | click by pixel from a vision model, behind approval |
| `stream_actions` | F-core | run planner output line by line |
| `decision_model` | F-core | small local classifier for risk and step-done |
| `app_memory` | F-memory | per-app desktop notes |
| `mcp_server` | F-mcp | local MCP server for Claude Code and Codex |
| `linux_capture`, `linux_input`, `linux_a11y` | L-* | Linux desktop automation backends |

## First implementation tasks (assigned 2026-12-16; all eight delivered and merged, unit-tested only)

| Lane | Branch | Task | Done when |
|---|---|---|---|
| L-platform | `feat/linux-desktop-backends` | Define the platform interfaces (capture, a11y, input, clipboard, system) with a Windows adapter that wraps today's code, and Linux stubs behind `linux_*` flags that fail closed; tests with fakes | interfaces + fakes + tests pass on Windows and in WSL |
| F-overlay | `feat/guide-mode` | Guide mode: `point/circle/arrow/highlight` verbs, the rule that Guide never acts, overlay event protocol, and a click-through overlay window MVP in the Tauri app behind `overlay_companion` | tests + `cargo check`; screenshot evidence labelled |
| F-timeline | `feat/action-timeline` | Per-request timeline (observation, inference, dispatch, tool, feedback clocks), `iris replay`, request-to-first-action benchmark | tests + a report on the dev PC |
| F-mcp | `feat/mcp-server` | Iris MCP server (stdio and 127.0.0.1 with a bearer token) exposing screen tools through the broker; flag `mcp_server` | tests incl. denied/approval paths |
| F-memory | `feat/app-memory` | Per-app desktop notes store with limits, privacy rules and tool; multi-monitor facts for the model | tests |
| C-linux | `feat/connect-linux-audit` | Audit Iris Connect on Linux; fix what runs in WSL; list what needs a phone | audit doc + tests |
| V1 | `feat/voice-offline-audit` | Audit the offline voice stack on the 4070 and benchmark what can run today | measured report, no claims beyond it |
| S1 + B2 | `fix/security-and-flakes` | The `type_text` password-focus gap, the open `security_check` findings, the known flaky tests | suite stable over 3 runs |

Every agent reports: branch, commits, tests run (named), what is verified and how, what is not, and any approval needed.
