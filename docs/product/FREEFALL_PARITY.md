# Freefall parity matrix

Reference: [Freefall](https://github.com/walidboulanouar/freefall) (MIT, "Copyright (c) 2026 Freefall contributors"),
source read at commit `b015caa` (2026-12-16). This file compares Freefall's features with Iris and tracks the work to
reach equivalent behaviour **inside Iris's own architecture** (Python server, broker, UI Automation tools, Tauri desktop
app). We reimplement ideas; we do not copy Freefall's branding, names, artwork or architecture, and any code taken from
it keeps its MIT notice (see "Attribution" below). Written 2026-12-16 by an audit of both code bases.

Status scale (same as `IMPLEMENTATION_STATUS.md`): **Missing** → Planned → Implemented → **Unit tested** → Integration
tested → **Hardware verified** → Release ready. A mock or unit test never counts as hardware verification. "Partial"
means some of the behaviour exists. Nothing in this table is Hardware verified for the Freefall-inspired items yet.

| # | Freefall feature | Iris today | Status | Next step (lane) |
|---|---|---|---|---|
| 1 | Push to talk from any app (hold a hotkey) | Wake word "Hey Iris" (phone, PC transcript), Iris Live calls. No global hold-to-talk on the PC | Partial | PC hold-to-talk hotkey, flag `ptt` (F-voice) |
| 2 | Early endpointing: transcribe after a 250 ms pause, discard if you keep talking | LiveKit with Silero VAD | Partial | Evaluate against the VAD; low priority (F-voice) |
| 3 | Spoken replies, on your machine, interruptible | Local TTS, barge-in in Iris Live | Unit tested | none |
| 4 | Speak your language (STT language setting) | Tamil, Hindi and others; ASR fix 2026-12-11 | Integration tested | none |
| 5 | Local voice (no cloud STT) | `local_speech.py`, strict local mode | Integration tested | RTX 4070 benchmark (V1) |
| 6 | Continuous change-gated screen stream to the model | Change-gated tiles and H.264 for the **phone viewer** only; the model sees UI Automation text, plus one-off `describe_screen` (local vision, needs approval) | Partial | model-facing frame stream with change gate, flag `screen_stream` (F-vision) |
| 7 | Accessibility-first UI understanding, numbered elements `#N`, re-check before acting | `screen_elements` / `screen_act` (numbered), re-check of type and name added 2026-12-16; password boxes skipped | Unit tested | live check on real apps (F-core) |
| 8 | Visual grounding fallback (click by pixel) | None for the model; pixel clicks only for the phone's remote view | Missing | vision-grounded click behind approval, flag `visual_grounding` (F-vision) |
| 9 | Streaming action execution (run each command line as it is written) | Blocking tool loop (`MAX_TURNS` 12) | Missing | measure first; stream only for the fast local planner, flag `stream_actions` (F-core) |
| 10 | Cancellation of a running plan | `CancelToken`, Stop on phone, emergency stop, hotkey | Integration tested | none |
| 11 | Instant commands without a model (scroll, tabs, zoom, press, again, open) | `router.py`: media, lock, open app/site, plus scroll, page, tab, zoom, press, again (2026-12-16) | Unit tested | add click/double/right click at pointer and `type <text>` (F-core) |
| 12 | Fast decision model (is this for me, is it done, is it risky) | Rule-based `assess_*`, keyword lists; no model | Partial | small local classifier for "step done" and risk; benchmark on 8 GB VRAM, flag `decision_model` (F-core) |
| 13 | Advanced planning model, any provider | Ollama (qwen3.5), cloud keys, Colibri deep brain | Hardware verified | none |
| 14 | Dry-run mode | `dry_run` setting and "dry run: ..." (2026-12-16) | Unit tested | try on the live model; Android and phone paths (F-core) |
| 15 | Guide mode (point, circle, highlight, arrow; never acts) | `guide.py` verbs and limits, broker rule `guide_mode`, signed-in feed route (`feat/guide-mode`, flag off) | Unit tested | run the overlay on the PC and look at it (F-overlay) |
| 16 | Background mode (act inside the target app, pointer untouched) | Partly: `click_element` uses UIA invoke; `screen_act` moves the real pointer | Partial | UIA invoke / value patterns first, pointer only as fallback (F-core) |
| 17 | Drive mode (real mouse and keyboard, opt-in) | `screen_act`, `type_text` use real input (the current behaviour) | Unit tested | explicit mode switch and consent (F-core) |
| 18 | Floating companion cursor with states and a trail | Click-through overlay window with companion dot (Tauri, flag `overlay_companion`, off); never seen on screen | Implemented | visual check, DPI and multi-monitor (F-overlay) |
| 19 | Confirmation pill with countdown, Cancel / Now | Modal message box, phone tap, voice cannot approve | Partial | non-modal pill in the overlay (F-overlay) |
| 20 | Esc twice stops everything; touching mouse or keyboard pauses | Esc twice and touch-to-stop (`input_watch.py`, 2026-12-16); hotkey, tray, phrase | Unit tested | verify by hand on the PC (F-core) |
| 21 | Password and secure fields never read or sent | UI Automation `IsPassword` skipped; `type_text` and `screen_act` refuse a focused password box and stop if the focus moves to one | Unit tested | live check on real apps (F-core) |
| 22 | Private mode (share one app only) | Privacy Mode (detach monitors) is a different feature; no per-app capture | Missing | per-app capture scope with the screen stream (F-vision) |
| 23 | Asks only before irreversible things | Risk tiers, standing grants, `SENSITIVE_WORDS` | Hardware verified (partly) | none |
| 24 | "What leaves your computer" disclosure | `PRIVACY.md`, strict local mode, consent guard for cloud | Integration tested | per-session indicator in the overlay (F-overlay) |
| 25 | Multi-monitor awareness for the model | `active_window` and `screen_elements` report the display (`monitor_facts.py`) | Unit tested | check on a real multi-monitor PC (F-vision) |
| 26 | Context-aware application memory (notes per app) | `app_notes.py` and tools, flag `app_memory` (off), local brain only | Unit tested | try with the live model (F-memory) |
| 27 | Action timeline, six latency clocks, replay | `timeline.py` (durations only), `assistant.py --replay` | Unit tested | live end-to-end check (F-timeline) |
| 28 | Benchmarks (`bench-speed`) | `scripts/bench_request_latency.py`: router median 16 ms (10 runs, cold 5.7 s); model request not measured (Ollama off) | Partial | measure a model request (F-timeline) |
| 29 | MCP server (other agents use the screen and send commands through the gate) | `mcp_server.py` (stdio, loopback HTTP with token, `mcp` channel, flag `mcp_server` off); never tried with a real Claude Code or Codex client | Unit tested | try with a real client (F-mcp) |
| 30 | Live mode (one realtime model hears you and watches the screen) | Iris Live (voice, LiveKit); no screen | Partial | after the screen stream (F-vision) |
| 31 | Routines | Reminders, scheduled jobs | Partial | out of scope for now |
| 32 | Open an app, folder, URL, mail draft | `open_app`, `open_path`, `open_website` | Unit tested | mail draft only if wanted |
| 33 | Deny rules for dangerous typed text | Shells and consoles are protected processes; command tools classified | Integration tested | none |
| 34 | Stale-frame drop, frame ring | Not applicable (no model frames yet) | Planned | with the screen stream |
| 35 | Windows and Linux clients | Windows done; Linux in Workstream 1 | Partial | see `MASTER_ROADMAP.md` |
| 36 | Local WebSocket protocol between app and brain | Iris uses its own HTTP/WebSocket API v1 | Not applicable | keep Iris's own |

## What Iris has that Freefall does not (keep)

Standing grants and per-device capabilities, the untrusted-content taint gate, strict local-only mode, an audit log of
every decision, phone approval and a voice channel that cannot approve, Iris Connect (phone, files, camera, input
sharing, extended display), Privacy Mode with a watchdog, Tamil and other Indian-language voice, offline operation on an
8 GB GPU.

## Freefall weaknesses we do not copy

Risk gating that relies on a cloud model score; a local session socket without authentication; unencrypted run logs of
prompts and typed text; regex deny lists that miss `rm -r -f`; a Linux client its author never ran on real hardware.

## Attribution

Where Iris code is derived from Freefall (so far: ideas and test cases only, no copied files), the file header says so
and this notice applies:

> MIT License. Copyright (c) 2026 Freefall contributors. Permission is hereby granted, free of charge, to any person
> obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software
> without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute,
> sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so,
> subject to the following conditions: The above copyright notice and this permission notice shall be included in all
> copies or substantial portions of the Software. THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.

## Round two status (2026-12-16)

Updates from the second round of lanes (all unit tested only unless stated; none hardware verified):

| Rows | Update |
|---|---|
| 1, 2 | Partial: hold-to-talk state machine, exact-chord hook and early endpointing done and tested with fakes; microphone capture and hardware checks pending |
| 6, 8, 22, 34 | Implemented behind `screen_stream` / `visual_grounding`, unit tested; no real vision model run |
| 9 | Library and tests only (`stream_actions.py`); runtime wiring missing |
| 11 | Unit tested: click, double click, right click, `type <text>` |
| 12 | Partial: offline rules plus a fail-closed model interface behind `decision_model`; latency not measured |
| 14 | Also via `act_mode=dry_run` |
| 16, 17 | Implemented, unit tested with UI Automation fakes (Background and Drive modes) |
| 19 | Partial: pill event model and routes done; overlay rendering pending |
| Linux capture/input | X11 implemented, verified under Xvfb in WSL; Wayland design only |
| Linux accessibility | AT-SPI backend, fake-registry tests; real bus connected but no app was available |
| Linux system, clipboard, updates | Unit tested with fake tools; off by default |

## Update 2026-12-22 (unit tested only; no real typing, hook or app was used)

| Rows | Update |
|---|---|
| 10, 20 | A stop now ends typing that has already started. Before, `type_text` and `screen_act` sent every remaining character (up to 4000) and then Enter after Esc twice, touch-to-stop or an emergency stop. They now also stop when another window comes to the front. Details: `docs/security/INPUT_GUARD.md`. Tests: `tests/test_typing_stop.py` |
| 21 | The already focused password box was covered before this date. New: a Tab or Enter inside the text that lands in a password box stops the typing there |
| 9 | Runtime wiring exists for the agent loop only (`agent/loop.py`, flag `agent_loop`, off); the normal request path is not streamed |

Still open for 10 and 20: a check by hand on the PC, and stopping a request that types in another Windows account
(the session helper does not receive the stop; the front-window and password checks do apply there).

The live-verification kit (`scripts/verify_live.py`) is how a row moves to Hardware verified.

If any Freefall source file is copied (for example the Rust AT-SPI or X11 code for Linux), it goes in with its licence
header intact, and `THIRD_PARTY_NOTICES.md` gets an entry in the same change.
