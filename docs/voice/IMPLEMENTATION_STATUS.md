# Jarvis Live implementation status

Snapshot as of 2026-11-30 on the owner's Windows PC.

| Phase | Status | Evidence or remaining work |
| --- | --- | --- |
| 1. Windows binary | Done | Official LiveKit Server v1.13.11 installed under `%LOCALAPPDATA%\OpenJarvisLocal\engines\livekit-1.13.11`. SHA-256 verified against the GitHub release digest (`5d071ea4…`). |
| 1. Local configuration | Done | `livekit\livekit.yaml` in the runtime directory has loopback HTTP, configured RTC ports, and one generated API key and secret in an owner-only file. |
| 1. Isolated worker environment | Done | Python 3.11 venv provisioned under `livekit\venv` with the LiveKit packages, Silero plugin, and CPU ONNX Runtime listed in [research](LIVEKIT_RESEARCH.md). |
| 1. Local server startup | Done | `GET http://127.0.0.1:7880/` returned `OK`. RTC TCP wildcard binding and automatic VPN address selection were observed. |
| 2. Jarvis bridge and worker | Planned | Define authenticated STT and TTS contracts, register and dispatch a worker, integrate chat streaming, and implement cancellation. |
| 3. Desktop PoC | Planned | Issue room tokens, join from Desktop, exchange audio, and verify fallback to the existing voice system. |
| 4. Android integration | Planned | Add the SDK, coordinate microphone ownership and the foreground service, and validate private network access. |
| 5. Security and performance validation | Planned | Validate grants, RTC exposure, permission prompts, lifecycle behavior, and latency on hardware. |

The local health response verifies HTTP startup. Worker registration, room connectivity, two-way audio, interruption, and latency remain to be verified.

## Integration notes

- Keep Windows listener and firewall validation open until the effective RTC exposure is measured.
- Review bridge and token issuance changes alongside the server and client work before marking a phase done.

Use [the test plan](TEST_PLAN.md) for acceptance checks and attach evidence to each milestone when it changes state.

## 2026-11-30 evening: first end-to-end calls

A full local call works on the owner's PC: LiveKit Server (started by Jarvis's supervisor, setting `jarvis_live` on),
the agent in its own venv (dispatched into each new room), Silero VAD, Jarvis's faster-whisper STT, the Jarvis brain
(Ollama qwen3.5:9b through the normal broker, tools included) and Kokoro TTS; replies arrive as audio in the room.
5 headless test calls: correct answers, 2.5-3.2 s from end of speech to first reply audio (one 17 s outlier). Fixed on
the way: agent dispatch was missing; Silero must be imported on the main thread; test clients must publish as a
microphone. Not yet: a human caller with a microphone, interruption/barge-in on hardware, Tamil, Windows UI,
Android, phone callers (blocked on passing the caller's own grants to the brain), latency work.

## 2026-11-30 night: round R merged

| Area | State |
|---|---|
| Self-hosted LiveKit server | Running under Jarvis's supervisor when `jarvis_live` is on (on, on the owner's PC); health-checked, restarted on failure |
| Agent worker | Supervised by Jarvis (separate venv), dispatched into each private room |
| Pipeline | Silero VAD -> Jarvis STT -> Jarvis brain (local only: `brain: "fast"` -> `local_only`, never the cloud) -> Kokoro, first clause first |
| Turn-taking | Silero min silence 0.30 s, endpointing 0.25-2 s (dynamic) - not yet tuned with a human caller |
| Windows UI | Jarvis Desktop > Intelligence > Jarvis Live (preview): call, orb from real levels, states, mute, devices, quality, captions if sent, end call (installed; not yet used by the owner) |
| Measured (headless same-PC caller) | fast commands: ~1.2-1.5 s agent-side, 2.4-2.7 s at the caller; model turns ~11-14 s (big tool prompt) |
| Phone callers | Blocked until the caller's own grants reach the brain (calls start on this PC only) |
| Android UI, Tamil, interruption on hardware, session transfer | Not started / not verified |

## 2026-11-30 night: round S (done by Claude while Codex was rate-limited)

| Area | State |
|---|---|
| Spoken chit-chat | Lean prompt (no tool schemas) when a spoken request matches no tool keyword; actions and typed requests keep their tools; a follow-up to a lean turn is chosen afresh |
| Warm-up | Brain, STT and TTS warmed in the background when the supervisor brings LiveKit up (audited timings) |
| Agent start | One executor kept ready with Silero loaded; first call after a restart joins in ~0.2 s |
| Orphans | LiveKit's children run in a kill-on-close job: verified that force-killing Jarvis ends livekit-server.exe and both agent processes |
| Measured (headless same-PC caller, corrected) | fast commands 1.33-1.38 s; model turns 3.1-3.8 s (brain first text 0.8-1.3 s). Earlier caller numbers were ~1 s high (test caller marked its speech end too early) |

Next (for Codex): shorten model turns (first-sentence TTS, STT), Android UI, phone caller grants, interruption and Tamil
on hardware.
