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

## 2026-12-01 night: round T (Codex t1-t3, reviewed) and fixes

| Area | State |
|---|---|
| Phone callers | Server side done and unit tested: rooms record their caller; the agent proves its room (dispatch metadata) on every request; `/api/v1/live/chat` runs the turn exactly like the phone's own `/api/v1/chat/stream`, admitting it by the phone's `assistant` grant on every turn. `live.session` allows a paired phone with the `assistant` grant. Not yet tried from the phone |
| Phone call page | `/app/live` page + "Jarvis Live (preview)" on the native Home screen; LiveKit signalling relayed over Jarvis's own HTTPS address (`/livekit/rtc`), audio direct to LiveKit over Tailscale. Built (APK), not yet installed or tried |
| Desktop calls | Work through the new caller-scoped path (headless calls, correct replies) |
| Measured (headless, same PC) | fast commands 1.26-1.36 s; model turns 2.83-3.19 s; first call after restart 5.25 s |
| Known limits | Tools in a phone call run with the PC's global grants after admission, as the phone's typed chat does today (no per-device tool grants in the broker yet); the voice environment stays a user install (livekit-local-inference model licence) |

## 2026-12-01 01:05: barge-in, Tamil, security review

| Area | State |
|---|---|
| Barge-in | Fixed and measured (headless): Jarvis stops 0.66-0.70 s after an interruption starts and answers it (7/7 + 1 after the review fixes). The interrupted turn is stopped on the server at once (`/api/v1/live/chat/stop`); a new turn in the same call supersedes it. livekit-agents' 3 s echo warm-up on a call's first reply is kept (tune after a real phone call) |
| Language | Replies follow the language just spoken (Tamil works end to end, 11.5-26 s on this PC because Tamil STT and voice run on the CPU when the GPU is full) |
| Security review | Independent review of round T + night changes: the six guarantees hold; fixed one room per caller, keep a room while the caller reconnects, relay needs the live.session permission (cap 4, 1 MiB), call page files out of static/, lock release on cancelled supersede. Verified after deploy: relay with real LiveKit, /static/live gone (404), page 401 without sign-in |
| Still not tried | A real call from the phone (needs the new APK and the phone's assistant grant); Desktop rebuild with the PC sound switch |

## 2026-12-01 morning: the owner's first phone calls

| Area | State |
|---|---|
| Phone calls | Hardware verified by the owner: connects from the Android app (Jarvis Live (preview)), replies heard. First call after a night failed (no reply: 22.5 s STT, Tamil fallback on the CPU while the model was unloaded) - fixed: warm-up when a call starts, no Tamil load mid-call unless the call is in Tamil |
| Call audio | Earpiece by default (screen off at the ear via the proximity sensor), Speaker / Earpiece button, a headset wins; restored when the call ends. Built and installed; owner's check pending |
| PC actions in a call | Approvals asked on the call itself ("Shall I go ahead?", clear spoken yes/no) or Allow/Deny on the call screen; a waiting approval isn't cancelled by speech. Wordless interruptions (echo, noise) no longer stop a task: Jarvis resumes after 2 s; only words replace a request. PC commands use the owner's normal brain (Claude when allowed), conversation stays local (brain "live") |
| Speech | Streaming synthesis (Codex w1): no pause over 0.35 s in long replies (headless) |
| Still to verify on the phone | earpiece/speaker routing in the WebView, a spoken approval, "open Chrome and pick the office profile" end to end |

## 2026-12-04: Tamil recognition, empty results explained

| Area | State |
|---|---|
| Cause | Calls start as `lang=en`; `_recognize` only used the Tamil model when it was already loaded and nothing loaded it, so the first Tamil question of a call came back empty. Reproduced offline: 7 of 10 Tamil phrases empty (cold model, page `en`); not the test audio (old call-test chain scores the same as native), not the voice lock, not the voice gate. Details: [TAMIL_STT_EVALUATION.md](TAMIL_STT_EVALUATION.md) |
| Fix | The Tamil model now loads in the background at call start (warm hook) and when an unsure English turn finds it missing; its load no longer holds the recognition lock. With it warm: 0 empty in 150 Tamil runs, English controls unchanged (0 empty, CER 0, 0.2-0.6 s). `tests/test_tamil_warm.py` |
| Harness | `scripts/jarvis_live_call_test.py`: filtered resampling instead of sample repetition / every-3rd-sample; optional real-speech WAV as third argument |
| Not verified | Tamil with a REAL human voice, through the phone: nobody has tested it. The evaluation uses Jarvis's own synthetic voice, so accuracy for a person is unknown. Page `en` with the model warm still sometimes accepts Latin-letter transliteration of Tamil (CER 0.29-0.47 on slow/noisy audio vs 0.12-0.14 on a Tamil page): not changed, needs real-voice data. The Tamil model runs on the CPU while the GPU is shared (about 5 s per phrase). The first turn within ~10-20 s of connecting can still miss Tamil. Manual checklist: [TAMIL_MANUAL_TEST.md](TAMIL_MANUAL_TEST.md) |

## 2026-12-06: Live optimization (phase 5) merged on main

| Area | State |
|---|---|
| GPU reserve for Tamil speech | Fixed in `jarvis_core/gpu.py` (reserve follows the Voice profile's model, 0 when any local model is loaded). Unit tests: `tests/test_gpu.py` (7). Details and the before/after table: [LIVE_OPTIMIZATION.md](LIVE_OPTIMIZATION.md) |
| Measured | Tamil Whisper on this PC with synthetic Tamil speech, 6 phrases x 3 repeats: warm median 0.41 s on CUDA against 5.06 s on CPU, same CER (0.216). `scripts/tamil_device_bench.py`, raw data `docs/voice/data/tamil_device_bench.json` |
| Per-turn timing | `scripts/live_stage_report.py` prints per-stage timing of recent Jarvis Live turns from the agent log (merged 7d992a6) |
| Not measured | End-to-end call latency after the fix (needs the owner's running server, which had not been restarted), cold start, barge-in re-measurement, voice plus remote-desktop contention, real-speaker Tamil WER, Bluetooth headsets (design notes only) |
| Not verified on a phone | A real Tamil or English call after this change |

## 2026-12-22: a spoken "stop" ends the request (branch lane21/voice, not deployed)

| Area | State |
|---|---|
| Problem | Since ee56173 nothing in the agent called `/api/v1/live/chat/stop`: saying "stop" silenced the voice, but the request (and its PC task) ran on. It also never reached a waiting "Shall I go ahead?" question, and Tamil had no stop word. This corrects the 2026-12-01 01:05 line "the interrupted turn is stopped on the server at once" |
| Now | "stop", "Iris, stop please", "stop, stop", நிறுத்து / நிறுத்துங்க / நிறுத்துங்கள் (whole utterance only) stop the request last sent and Iris says "Okay, stopping."; an unacknowledged stop is said to have failed. While this call's approval question waits, "stop" declines it and "wait" asks again. After a spoken "yes", "stop" reaches the approved request. "Wait" with no question waiting also stops the request (before: only the voice); "stop talking" silences only the voice. Noise and echo still never stop a task |
| Evidence | Unit tests with fakes only: `tests/test_live_spoken_stop.py` (the real agent entrypoint, fake LiveKit and HTTP), `tests/test_jarvis_live_callers.py`, `tests/test_jarvis_live_agent.py` |
| Not verified | A real call; how Whisper writes the Tamil stop words from a real voice; the wording of the two new Tamil lines (no native review). A tool step already in progress finishes before the request ends. A "stop" in the short time before the server has registered the request is still missed |
