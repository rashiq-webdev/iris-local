# Jarvis Live performance benchmarks

Measurement plan only. No voice latency, capacity, or resource results have been recorded.

## Measurements

| Measure | How to measure |
| --- | --- |
| Room setup | Time from client join request to room connected, and to the first microphone track accepted by the worker. |
| Turn detection and STT | Mark the end of a repeatable spoken phrase, the VAD end-of-turn, STT enqueue and start, and transcript ready. Report end-of-turn delay, queue delay, and recognition time separately. |
| Brain response | Measure from chat submission to first usable text and to `done`. Record resets and distinguish the Ollama default from explicitly requested Deep runs. |
| TTS and playback | Mark synthesis enqueue and start, first PCM, first published frame, and first audible reply on the client. Distinguish queue time, synthesis, transport, and playout where instrumentation permits. |
| User-perceived latency | Measure from phrase end to first audible reply on a common timeline. Use an external timing reference or client-side instrumentation with a documented method. |
| Barge-in | Measure from interruption speech onset to old audio stopping at the client. Count false and missed interruptions and cases where superseded audio reappears. |
| Resource use | Sample per-process CPU and memory, GPU use and memory, and Jarvis GPU queue delay. Record worker and server usage and check for growth across repeated calls. |
| Transport | Collect available WebRTC round-trip time, loss, jitter, and reconnect timings alongside the voice stages. |

## Run method

- Use monotonic timestamps within each process. Correlate events with opaque turn IDs and a defined clock-alignment method when comparing hosts. Report same-process durations separately when alignment is unavailable.
- Use consistent short and long utterances, quiet and noisy conditions, and repeatable interruption points. Include a fresh service start and warm repeated turns. Record hardware, software versions, model choice, client route, and network conditions.
- Compare the existing voice path with the LiveKit path on the same PC where stages are comparable. Add Android over the approved private network once it is available. Include idle GPU and overlapping Jarvis workload runs.
- Record join failures, cancelled turns, and reconnects separately from completed-turn latency. Report sample counts, median and tail latency with the chosen percentile, and variation. Keep the raw timing records free of speech content and credentials.

## Open items

- Add timing markers to the Jarvis bridge and worker, and determine how each client can observe actual playout or a documented proxy.
- Calibrate the repeatable speech-end and playback timing method on hardware before publishing results.


## First measured calls (2026-11-30, owner's PC: i9-14900HX, RTX 4070 Laptop 8 GB; same-PC headless caller)

`scripts/jarvis_live_call_test.py` (run with the LiveKit venv): a headless caller joins a fresh room as Jarvis Desktop,
plays a question synthesised by Jarvis's own voice, and times from the end of its speech to the first non-silent
audio from the agent; the reply is transcribed back to check it. Ollama qwen3.5:9b, Kokoro, faster-whisper, all local.

| Question | End of speech -> first reply audio | Reply heard back |
|---|---|---|
| What time is it? | 2.92 s, 2.47 s | "It's 7.47pm" (correct) |
| How much disk space is free? | 3.19 s (a tool call) | "313 GB free of 952 GB on sea." ("C:" misheard by the check) |
| What day is it today? | 2.84 s | "Today is Monday, 30 November 2026." (correct) |
| Tell me a short joke. | 17.33 s (outlier, under investigation) | correct joke |

Room join 0.12-0.8 s; agent dispatch 0.3-2 s (2 s with no warm job process). Jarvis-side timings from the audit:
STT 0.48-0.92 s per utterance, first-sentence TTS 0.31 s (0.7 s warm, ~9 s on the very first cold Kokoro call).
The 0.8-1.5 s goal is NOT met yet: simple requests take ~2.5-3.2 s. Next: break the time down (VAD endpoint wait,
STT, brain first token, TTS first chunk, WebRTC) and cut the largest parts. Same-PC only; no phone, Wi-Fi or
Tailscale measurements yet.
