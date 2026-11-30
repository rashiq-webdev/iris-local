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
