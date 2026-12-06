# Native audio engine: evaluation and proof of concept

Branch `native-audio`. Measured 2026-12-06 on the owner's PC (Windows 11, default output device; other agents' benchmark jobs shared the machine, serialised through `%TEMP%\jarvis-bench.lock`). Raw results:
`docs/performance/audio/*.json`. Nothing here is on by default: `audio_engine` is `python` unless the owner chooses
otherwise, and the owner's setting was not touched.

## Recommendation

1. **Do not make a native audio worker the default, and do not build a native microphone, Talk-through-PC or echo-cancellation
   path.** The expensive parts of those paths are already native code (FFmpeg libopus, WebRTC AEC3 from the LiveKit SDK,
   PortAudio) that a Rust worker would call or re-link, not replace. Measured, the Python glue around them is small for PC sound
   and the visible-notice machinery that dominates the microphone worker has to stay in the Python supervisor anyway.
2. **Keep the proof-of-concept `jarvis-audio worker loopback` as an opt-in for PC sound only.** It is correct, protocol
   compatible, passes its tests and showed modest measured gains (below). The gains are small in absolute terms, so shipping
   it is a judgement call for the owner: it needs the real-phone listening acceptance listed under "Not verified" before
   anything beyond opt-in, and its installer packaging is deliberately not added.
3. **Fix the libopus build before anyone benchmarks Rust audio again.** Both Opus-for-Rust crates compile libopus *without
   optimisation* through the `cmake` crate (3.1x slower than FFmpeg's libopus). `scripts/build-native-audio.ps1` builds it
   properly.

## What was measured, before (Python) and after (Rust)

All numbers are from `scripts/audio_profile.py` (the server's pull loop: one request, wait for the packet, hand it over, ask
again) unless noted. Loopback = what the PC plays, with a quiet 440 Hz tone (-40 dBFS) played on the default output through
`winsound` so there is audio to capture. Three alternating 15 s steady runs per engine (`loopback-<engine>-<n>.json`). CPU is
measured over exactly the steady 15 s window; the sampler only reads cumulative CPU time every 0.5 s (an earlier version also
polled memory in the loop and stalled the pull loop: those runs are kept in `superseded/` and are not used here).

### PC sound (loopback): Python worker against the Rust PoC

| Metric | Python worker (runs 1 / 2 / 3, mean) | Rust PoC (runs 1 / 2 / 3, mean) | Note |
|---|---|---|---|
| Worker CPU, mean over the steady window (% of one core, whole process tree) | 4.64 / 3.48 / 2.95, mean 3.69 | 3.28 / 1.90 / 2.32, mean 2.50 | the runs overlap (spread is as large as the gap); a lower figure for Rust is likely, not established |
| Worker CPU, p95 of 0.5 s samples | 21.3 / 24.4 / 18.4, mean 21.4 | 6.1 / 6.1 / 6.1, mean 6.1 | Python has periodic spikes, Rust does not |
| Worker CPU, max sample | 28.5 | 7.1 | |
| Working set (MB) | 58.8 | 18.0 | stable across runs |
| Threads / handles | 33 / 463 | 8 / 258 | |
| Packets delivered per second (50 produced), discarded | 49.98, 0 discarded | 49.98, 0 discarded | with an unperturbed consumer neither worker drops anything |
| Delivery interval p50 / p95 / max (ms) | 15.85 / 31.7 / 34.2 | 20.00 / 20.4 / 30.8 | Python delivers in a bursty 16 ms / 32 ms rhythm, Rust at a steady 20 ms: less jitter reaching the network |
| Onset latency, play call to first packet with energy (median of 6 trials, ms) | 384 | 372 | dominated by Windows' render path and `winsound` start; the engine's share is below this method's resolution (about +-20 ms) |
| Decoded tone (PyAV libopus decoding both) | 440.0-440.1 Hz, -39.5 dBFS, SNR 27 / 27 / 39 dB | 440.0 Hz, -39.5 dBFS, SNR 31 / 33 / 29 dB | no dropouts in either; SNR varies with what else the PC plays |
| 60 s growth (handles / threads / working set) | -1 / -4 / 0.0 MB | 0 / -2 / 0.0 MB | `audio_leak_check.py`: neither worker grows |

An earlier, perturbed measurement (memory polled inside the loop) showed 4.7 % against 2.3 % discarded packets and
smoother Rust pacing; with the perturbation removed the discard difference disappeared (and the 60 s leak check, which has no
sampler, delivered 3001 of 3001 packets for both). That earlier discard comparison is withdrawn. The jitter shape of the
delivery interval did reproduce.

Idle (nothing playing): both answer the consumer with empty "silence" records about every 100 ms (28 in 3 s).

### Where the CPU goes: the encoder is the same C library either way

`scripts/audio_encode_bench.py` and `jarvis-audio bench-encode` encode the same 10 s of synthetic stereo (tone plus noise,
500 packets, 237 bytes mean) with no device involved:

| Encoder | Per 20 ms packet (mean / p50 / p95 ms) | Real-time CPU (% of one core) |
|---|---|---|
| Python: numpy float to int16 + PyAV (FFmpeg libopus), 96 kbps, FEC | 0.428 / 0.405 / 0.600 | 2.14 |
| Rust, libopus as built by the crate (no optimisation) | 1.340 / 1.305 / 1.625 | 6.70 |
| Rust, libopus built by `scripts/build-native-audio.ps1` (Release, /O2, runtime SIMD), complexity set to 10 like FFmpeg's wrapper | 0.384-0.396 / 0.365-0.370 / 0.46-0.49 (two runs; 0.374 / 0.364 / 0.448 before complexity was set explicitly, same packet size, so 10 was already libopus' default here) | 1.87-1.98 |

The float-to-16-bit conversion in numpy costs 0.0064 ms per packet, so the Python glue on the encode path is not the
cost. Resampling is not done by either worker: both ask the Windows audio engine for 48 kHz stereo float
(`AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | SRC_DEFAULT_QUALITY`), so its cost is not in the worker's CPU. Rust's measured edge
therefore comes from the process (no interpreter, no numpy/PyAV import: 18 MB and 8 threads against 59 MB and 33) and from
event-driven capture (it sleeps until Windows signals a 10 ms period; Python polls every 4 ms), which most likely explains the
smoother pacing and the lower CPU spikes (not isolated by a separate experiment). The codec itself is a wash (Rust 0.38-0.40 ms against 0.43 ms: about 8-10 % less encode time, within run-to-run noise on a shared PC).

### PC microphone (Python only; the Rust microphone mode was not measured end to end)

`audio_profile.py mic`, one 10 s run per row, the real `mic_worker` with its visible notice (top left) showing; the room was
digitally silent (-112 dBFS median, nothing was kept). The microphone worker's CPU is spiky (single 0.5 s samples up to 67 %), and
**two sets of runs disagreed**, so no figure here is firm:

| Variant | Run set | CPU mean / p95 / max (% of one core) | Working set | Threads / handles | Delivered /s | Delivery p50 / p95 (ms) |
|---|---|---|---|---|---|---|
| Python mic worker as shipped (notice + WebRTC AEC3) | first (sampler stalled the loop) | 12.4 / 44.5 / 67.6 | 88.0 MB | 76 / 599 | 46.3 | 15.9 / 32.9 |
| same | second (clean sampler, steady window) | 7.8 / 66.8 / 66.8 | 88.0 MB | 76 / 599 | 49.5 | 15.9 / 31.6 |
| echo cancellation switched off in the process (attribution run only) | first | 5.3 / 16.2 / 38.0 | 72.5 MB | 42 / 541 | 46.2 | 15.9 / - |
| same | second | 8.2 / 36.6 / 36.6 | 72.5 MB | 42 / 541 | 49.0 | 16.0 / 31.7 |

So the share of echo cancellation (AEC3 on 10 ms frames, fed by a second loopback capture) is **not established**: the first runs
suggested about 7 points of a core, the second showed none within the noise. What the runs do show repeatably is that AEC adds
about 15 MB and 34 threads, and that the mic worker costs roughly 2-3 times the PC-sound worker in CPU. The notice, the
single-microphone mutex, the 30-minute limit and the heartbeat watchdog are the owner's consent mechanism and live in that Python
process (the notice checks every 50 ms); a Rust capture would still sit behind it, and AEC3 is already native code. No
echo-cancellation quality (ERLE) was measured and none is claimed for either implementation.

### Talk through PC (Python only; no Rust render path was built)

`audio_profile.py speak`, 12 s: quiet Opus mono packets at 50/s into the real `speak_worker` (notice at top right), observed
through a loopback capture: worker CPU 2.8 % mean / 9.2 p95 / 9.2 max over the steady window (an earlier run with the perturbing sampler: 2.4 / 5.2 / 8.4),
75.9 MB, 44 threads, 611 handles; first sound 281 ms after the first packet was written (247 ms earlier); 0 silent 20 ms blocks in
the clean run (2 of 547 in the earlier one, when the observing loopback worker was itself discarding packets). One run each. Opus decoding and PortAudio are native already;
a Rust render worker would save a few MB and perhaps 1-2 points of a core and was not worth building before the above.

## What was built

- `native/crates/jarvis-audio`: `info`, `worker loopback` (and `worker mic`, compiled only with `--features mic`),
  `bench-encode`. WASAPI shared-mode event-driven capture through the `windows` crate (one `unsafe` COM call per block),
  libopus through `opus2`, the Python workers' pull protocol and the same codec settings (identical packet sizes in the benchmark): 96 kbps, 20 ms, `application=audio`,
  in-band FEC, 10 % expected loss, stale-packet drop (80 ms), encoder reset on a discontinuity or a gap over 100 ms, packets
  made with no waiting consumer discarded, an empty record after 100 ms of silence. 9 unit tests (framing, conversion,
  packetising, pacing rules) and 7 protocol tests that start the real exe (capability table, hostile arguments, dead parent,
  closing the pipe stops it with code 20, a stray byte stops it, its own time limit ends it with code 22, one record per request
  from the real default output). Built both with and without `--features mic`; all pass.
- `jarvis_core/audio_stream.py`: `choose_engine`, `native_capable` (integrity sidecar check first, then `info` must report
  protocol 1, Opus, 48 kHz stereo, 960 samples and the loopback mode), `engine_status`, and `AudioSession` that starts the
  native worker only for PC sound and falls back once, with an audit entry (`audio_engine / native_fallback`, kind and a short
  reason, never audio), to the Python worker if the native one dies or answers an error before its hello.
- Setting `audio_engine` (`python` default, `rust`, `auto` needs `audio_engine_native_accepted`), route
  `GET/POST /api/v1/settings/audio-engine`, permission `settings.audio_engine`: this PC only, not in safe mode, anything but
  `python` needs a confirmation (the same rules as `video_engine`). The owner's setting is unchanged.
- Tools: `scripts/audio_profile.py` (loopback / mic / speak, either engine, under the benchmark lock), `audio_encode_bench.py`,
  `audio_leak_check.py`, `build-native-audio.ps1`.
- Tests: `tests/test_native_audio_engine.py` (19: selection matrix, capability and integrity checks, fallback paths, the
  microphone never uses the native worker, supervisor rules before any engine), `tests/test_audio_engine_setting.py` (7).

## Consent, authorisation, limits: unchanged by the engine

The engine is chosen below the supervisor: `jarvis_server/audio.py` still authenticates the caller, requires a paired phone
with the PC-sound grant, checks the PC's own opt-in, the pause switch and the lock, takes the single-listener slot, audits,
and runs its guard every 0.5 s (revocation, pause, lock end the stream and close the session) and its 15-minute limit before
and after any worker exists. `tests/test_native_audio_engine.py` proves every refusal still happens before a session is
created with `audio_engine=rust`, and that a mid-stream revocation closes it. The native worker adds: it ends with the server
process that started it (handle on the parent held open for the session), it ends when its request pipe closes, and it keeps
its own copy of the time limit (15 min 30 s) as a backstop. The microphone and Talk through PC (visible notices, mutex,
emergency stop button, echo cancellation) never use the native worker: `AudioSession(microphone=...)` always starts the Python
worker and a test asserts it.

## Security review (self-review of this change; not independent)

- Trust boundary: the worker is not a security boundary against code running as the same Windows user (that code can open
  WASAPI itself). It adds none and removes none. Nothing it reads is attacker-controlled apart from stdin bytes and argv.
- `unsafe` is confined to `capture.rs`: COM calls, one `slice::from_raw_parts` over the endpoint buffer bounded by the
  frames GetBuffer returned (validated against the buffer capacity, null-checked) and copied before `ReleaseBuffer`, which
  runs on every path. Release builds `panic = "abort"`.
- IPC: stdin accepts only `N` bytes (anything else ends the session), stdout records are capped at the supervisor's
  8192 bytes, the Opus buffer is 4000, error text is sanitised to 120 characters without quotes or controls.
  Hostile-argument and dead-parent tests cover the parser.
- **Microphone surface:** a worker that opens the microphone for anyone naming a running PID would be a ready-made recorder
  for other local software, so the microphone mode is not compiled into the default build (`--features mic` only), the
  capability check requires only `loopback`, and the mode refuses to start without a live parent. This is a lifetime tie, not
  authentication; it was not wired to production and was not run against the real microphone.
- Dependencies added: `opus2` 0.4 (MIT/Apache-2.0) and `libopus_sys` 0.3 (bundles libopus, BSD-3-Clause), build-time `cmake`
  and `cc`. A licensing audit and SBOM belong to the release-candidate work.
- Integrity: the existing `.sha256` sidecar rule (an installed exe must match it) is applied to this exe too; a development
  build has no sidecar, like the video worker.
- Residual: the captured audio of the last packet stays in a process buffer until the process exits (zeroed on drop);
  a stale `jarvis-audio.exe` in `native/target/release` would be used by a development install if the owner chose `rust`.

## Not verified / limits

- **Not tested through the owner's phone and the real server** (it would have meant restarting or loading the owner's live
  server): the Rust output was decoded and checked in the profiler (tone frequency, level, SNR, no dropouts), but a listening
  test on the phone, over Tailscale/relay, is still needed.
- Default-device changes mid-stream, Bluetooth output, exclusive-mode applications, sleep/resume, protected content, several
  outputs, and a session longer than 60 s were not tested for Rust (the Python worker binds the device at start as well).
- Onset latency has a floor of about 350 ms from the render path in this method; engine-level latency differences smaller than
  about 20 ms cannot be seen with it.
- Runs overlapped with other agents' work on the same PC (the lock serialises the timed runs, not everything), the loopback
  numbers include whatever else the PC played, and three runs per engine give a rough spread, not a confidence interval.
- The microphone Rust mode, a Rust speak/render path and Rust echo cancellation were not built or measured; there is no
  claim about them.
- Installer packaging (`bin/jarvis-audio.exe` plus sidecar) was not added to `stage_payload.py`, and there is no Settings UI.
- Building needs the Visual Studio Build Tools and CMake (`scripts/build-native-audio.ps1`); a plain `cargo build` works but
  produces the slow libopus.
