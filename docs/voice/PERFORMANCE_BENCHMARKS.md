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


## After round R (2026-11-30 20:33, warm models; agent-side stage timings)

| Turn | VAD end wait | STT | Brain first text | First audio | Agent: speech end -> first frame | Caller: -> reply heard |
|---|---|---|---|---|---|---|
| What time is it? (fast command, no model) | 0.32 s | 0.53 s | 0.08 s | 0.42 s | 1.37 s | 2.28-2.66 s |
| What day is it today? (fast command) | 0.32 s | 0.50 s | 0.02 s | 0.67 s | 1.54 s | 2.56 s |
| How much disk space is free? (fast command + tool) | | | | | | 2.74 s |
| Tell me a short joke. (LLM: qwen3.5:9b local, tool groups desktop/system/web) | | 0.52 s | 11.3 s | 0.61 s | 12.8 s | 13.95 s |

Findings: (1) inside the agent, fast commands now reach the first audio frame in ~1.4-1.5 s; the caller hears it ~1 s
later (WebRTC buffering, Kokoro's leading silence, the test's detection threshold - to measure). (2) The quick turns
never used the language model (Jarvis's fast commands answer them directly). The first real model turn (open
conversation) takes 11.3 s to first text, local (local_only works: audit shows brain local qwen3.5:9b) but with the
default tool groups' schemas in the prompt. That's the gap to close next. (3) Right after a server restart the first
STT took ~38 s and TTS ~30 s (models loading): Jarvis Live needs a warm-up at start.

Follow-up (20:48): Kokoro's leading silence is only 20-40 ms (not the gap). The test now waits for its own audio to
play out before marking the end of speech; the caller still measures 2.4-2.7 s while the agent measures 1.2-1.5 s to
its first audio frame for the same turns. The remaining ~1.2 s is between the agent sending audio and the caller
detecting it (agent output buffering, WebRTC jitter buffer, the caller's detection) - not yet attributed. A human
call is the real measure.


## After round S (2026-11-30 21:27, first call straight after a Jarvis restart; headless same-PC caller)

Changes: spoken chit-chat gets a lean prompt (no tool schemas); voice models are warmed at start; one agent executor
is kept ready with Silero loaded (the first call after a restart used to wait ~10 s for a cold executor and, in one
run, got no reply in time).

| Turn (in order, first right after restart) | Agent join | STT | Brain first text | First audio | Agent: speech end -> first frame | Caller: -> reply heard |
|---|---|---|---|---|---|---|
| Tell me a short joke. (model, lean) | 0.20 s | 0.42 s | 1.25 s | 0.83 s | 2.82 s | 3.92 s |
| What time is it? (fast command) | 1.02 s | 0.44 s | 0.05 s | 0.30 s | 1.10 s | 2.19 s |
| Tell me a short joke. (model, lean) | 0.48 s | 0.56 s | 0.78 s | 0.59 s | 2.26 s | 3.39 s |
| Why is the sky blue? (model, lean) | 1.62 s | 0.45 s | 0.83 s | 0.91 s | 2.51 s | 3.67 s |
| What time is it? (fast command) | 0.50 s | 0.55 s | 0.06 s | 0.30 s | 1.23 s | 2.30 s |

Model turns: brain first text 0.78-1.25 s (was 11.3 s with the default tool prompt); caller-measured 3.4-3.9 s
(was ~14 s). Warm-up audit at start: brain 0.01 s (already loaded), STT 1.9 s, TTS 2.3 s. The 0.8-1.5 s goal is NOT
met: the agent-side STT (~0.5 s) and the unattributed ~1.1 s between the agent's first frame and the caller hearing
it remain. Same-PC headless caller only; no human call measured yet.


## Correction: the "unattributed ~1.1 s" was the test caller (2026-11-30 21:40)

The caller and the agent run on the same PC and both log `time.monotonic()` (one system-wide clock), so one call was
lined up event by event: the caller started sending a 1.17 s question at 518.625; the agent's VAD placed the end of
speech at 519.805 (start + length, within 10 ms); the agent's first reply frame was at 521.359 and the caller heard it at
521.453 (94 ms). The caller's old "speech end" mark (after `AudioSource.wait_for_playout()`) was at 518.796: that call
returns when frames are handed to WebRTC, not when they have been sent in real time, so it was ~1 s early. **Every
caller-measured number above this section is ~1 s too high.** The caller now marks the end as start + question length.

Corrected caller measurements (two batches of 5-6 headless same-PC calls, warm models):

| Turn | Caller: end of question -> reply heard |
|---|---|
| Fast commands (What time is it? / What day is it today?) | 1.33-1.38 s |
| Model turns, lean prompt (joke, fun fact, why is the sky blue) | 3.1-3.8 s |

Fast commands are inside the 0.8-1.5 s target on this setup; model turns are not (VAD end wait 0.32 s + STT ~0.5 s +
brain first text 0.8-1.3 s + first sentence TTS 0.6-0.9 s). One model turn (21:38) waited 8.6 s for its first token
with the model loaded and the same context size; a typed request with web tools had started at 21:35 and Ollama serves
one request at a time, but that can't be confirmed from the logs. It did not recur in the next batch. A human call is
still the real measure.

## After round T and the night fixes (2026-12-01 00:00; headless same-PC caller; first call right after a restart)

Round T moved the agent to the caller-scoped `/api/v1/live/chat` (room proof on every request), shortened the lean
spoken prompt and overlapped synthesis. Measuring it found and fixed:
- every model turn rebuilt the local engine: two HTTP clients each loading the certificate store, ~0.42 s per turn
  (typed or spoken). Now one engine per profile, reused; a later fix stops assistant/describe_screen closing it;
- the first turn after a restart spent ~8 s in Python (agent library imports) before reaching Ollama: the Jarvis Live
  warm-up now does those imports ("turn" step);
- the server's start-up preload held the speech lock while loading the Tamil voice (~21 s), so the first reply
  after a restart waited 20-27 s for TTS. The Tamil load has its own lock now;
- the room checks added ~100 ms per agent request; a confirmed room is trusted for 3 s (grants still checked on
  every request).

| Turn (in order) | Caller: end of question -> reply heard |
|---|---|
| Tell me a short joke. (first call after restart) | 5.25 s (before these fixes: 12.8 s, 23.2 s, 29.8 s) |
| What time is it? / What day is it today? (fast commands) | 1.26-1.36 s |
| Why is the sky blue? / fun fact / joke / capital of France / sleep tip (model) | 2.83-3.19 s |

Agent-side for model turns (previous run, same build minus the Tamil-lock fix): STT 0.48-0.63 s, brain first text
0.61-1.1 s, first token -> first audio frame ~1.3 s (waiting for the first clause from the model, then its TTS).
The 0.8-1.5 s goal is met for fast commands only. Same-PC headless caller; no human or phone call measured yet.

## Barge-in and pauses (2026-12-01 00:15-00:35, headless same-PC caller, no echo)

`scripts/jarvis_live_bargein_test.py`: a short exchange first, then "Tell me a long story about a friendly dragon.",
interrupted 1.5 s into the reply. Findings, each fixed or explained:
- The follow-up after an interruption got HTTP 409 (3/3): the interrupted turn still held the server's turn lock.
  Fixed: a new turn in the same call supersedes it, and the agent now stops its turn on the server the moment it is
  interrupted (`/api/v1/live/chat/stop`).
- livekit-agents ignores interruptions during the first 3 s of the agent's first reply in a call (echo-cancellation
  warm-up, `aec_warmup_duration`). Kept: on a phone speaker, echo could otherwise cut Jarvis off at the start of a
  call (false interruptions are not resumed). Tune only after a real phone call.
- The test caller's own 1 s audio queue had delayed its speech by ~1 s (fixed in the test: 100 ms queue).

| Measure (interrupting the second reply) | Result |
|---|---|
| Jarvis stops talking after the interruption starts | 0.69-0.70 s (4 runs where Jarvis was mid-sentence) |
| Answer to the interruption (after the interruption ends) | 1.28-4.33 s (fast command or short model answer) |
| Answer correct | 7/7 ("It's 12.19am", "The capital of Japan is Tokyo.") |

Pauses inside a long reply (`scripts/jarvis_live_gap_test.py`, 7 replies): sentence breaks 0.38-0.55 s; in 2/7 a
1.2-1.8 s pause about 3 s in, after the short opening clause, while the rest of the first sentence was still being
synthesised (the price of starting to speak at the first clause; a streaming TTS would remove it). A human should
judge whether the earlier start is worth it.

## Tamil (2026-12-01 00:45-00:56, headless same-PC caller; question spoken by Jarvis's own Tamil voice)

Before the fix a Tamil question was answered in English (the call kept its starting language); the agent now follows
the language STT detects each turn.

| Question (Tamil) | Caller: end of question -> reply heard | Reply (transcribed back) |
|---|---|---|
| இப்போது நேரம் என்ன? (first Tamil turn) | 25.98 s | இப்போது காலை பன்னிரண்டு ஐம்பத்து மூன்று மணி (correct time, in Tamil) |
| இன்று என்ன கிழமை? | 11.82 s | in Tamil (partly garbled in the transcription) |
| ஒரு சிறிய நகைச்சுவை சொல்லுங்கள். | 11.54 s | the atoms joke, in Tamil |
| What time is it? (English, right after) | 1.28 s | It's 12.54am |

Tamil is slow on this PC: with the local model, English Whisper and Kokoro on the 8 GB laptop GPU, only ~270 MB was
free, so the Tamil Whisper model was placed on the CPU (audit `gpu placed tamil_whisper cpu`, one turn's STT 25.7 s),
and the Tamil voice (MMS) runs on the CPU. Not tuned tonight: it needs a decision on GPU memory (e.g. release English
Whisper while a call is in Tamil, or a smaller local model during Tamil calls).

## Streaming speech (2026-12-01 08:45, headless same-PC caller)

| Measure | Before | After |
|---|---|---|
| Pauses over 0.35 s inside a long reply | 1.2-1.8 s after the opening clause in 2/7; 0.38-0.55 s sentence breaks | none in 3/3 replies |
| Model turns, end of question -> reply heard | 2.83-3.19 s | 2.73-3.36 s |
| Barge-in: Jarvis stops after the interruption starts | 0.66-0.75 s | 0.72 s |
| Barge-in: answer to the interruption | 1.28-4.33 s | 4.24 s (the interrupted request is no longer stopped early: only words replace it) |

Owner's phone call (Tailscale), agent side: ordinary turns 1.6-2.8 s from the end of speech to Jarvis's first audio;
a turn with PC tools 10.6 s.

## Jarvis speaks first; "On it." for PC commands (2026-12-01 11:50, headless same-PC caller)

| Measure | Result |
|---|---|
| Call connected -> agent joined | 0.42-0.45 s |
| Agent joined -> greeting heard ("Good morning, Jarvis here. How can I help?") | 0.45-0.69 s (3 calls) |
| "Open Notepad on my PC." -> first words ("On it.") | 1.61 s (before: 5.11 s to "Opening the app.") |
| "What time is it?" (fast command) | 1.31 s |
| "Tell me a short joke." (local model) | 3.51 s |

`scripts/jarvis_live_call_test.py` now ignores the greeting (it only counts audio after it starts asking) and waits 4 s
after the agent joins; `scripts/jarvis_live_greeting_test.py` measures the greeting.
