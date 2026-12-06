# Jarvis Live optimization (Phase 5)

Branch `live-optimization` (from 082974c). Machine: RTX 4070 Laptop 8 GB shared with Ollama and the speech models.
Everything here ran locally; no owner settings were changed, no server restarted, no paid API used.

## 1. Fix: language/profile-aware GPU reserve (`jarvis_core/gpu.py`)

**Problem.** `llm_reserve()` always reserved the everyday 9B model (6000 MB) unless the 9B itself was loaded. Spoken turns
run on the Voice profile's 4B model (3600 MB). With nothing loaded, or the 4B loaded, Tamil Whisper (850 MB) was placed on
the CPU although it fits. This is the cause of the Tamil turns of 11-26 s recorded on 2026-12-01 (Tamil STT on CPU).

**Change.**
- New `gpu.speech_model()`: the Voice profile's model, falling back to `runtime.MODELS[0]` if the profile is unreadable.
- `llm_reserve()`: 0 when the cloud handles everything or when *any* local model is loaded (the free memory already
  accounts for it); otherwise the size of the Voice model.
- Placement audit entries are unchanged. No network calls added.

**Effect on the placement decision** (free VRAM needed for Tamil on GPU = 850 + reserve + 350 headroom):

| State | Old reserve | Old: needs free | New reserve | New: needs free |
|---|---|---|---|---|
| Nothing loaded | 6000 | 7200 MB | 3600 | 4800 MB |
| 4B loaded | 6000 | 7200 MB | 0 | 1200 MB |
| 9B loaded | 0 | 1200 MB | 0 | 1200 MB |

With the 2026-11-27 reading (5.3 GB free, nothing loaded) the old rule chose CPU and the new one chooses GPU. The
case where the 9B is loaded (balanced brain chosen by the owner) is unchanged. Trade-off: with nothing loaded and 4.8-7.2 GB
free, Tamil takes the GPU and the 9B, if later chosen, calls `gpu.make_room()` which releases Tamil first (existing
behaviour, LRU, tested).

Tests: `tests/test_gpu.py` (7 pass) - new `test_any_loaded_local_model_means_no_reservation`,
`test_speech_model_follows_the_voice_profile_and_falls_back_safely`, and the placement test now covers 4300 MB (CPU) and
5300 MB (GPU).

## 2. Measurement: Tamil Whisper on GPU vs CPU

Method: `scripts/tamil_device_bench.py` (isolated data folder with junctions to installed models; owner data not written),
6 Tamil phrases synthesised with Jarvis's MMS Tamil voice, 3 repeats each, beam 1, same model files, taken under the
bench lock. Raw: `docs/voice/data/tamil_device_bench.json`.

| Device | Load | VRAM by model | First transcribe | Warm median | Warm max | Mean CER |
|---|---|---|---|---|---|---|
| CUDA (int8_float16) | 5.03 s | 934 MB | 0.78 s | 0.41 s | 0.47 s | 0.216 |
| CPU (int8, 12 threads) | 4.41 s | 0 | 5.02 s | 5.06 s | 5.25 s | 0.216 |

Same accuracy, about 12x faster per phrase on GPU. `TAMIL_GPU_MB = 850` underestimates the measured 934 MB by 84 MB
(still inside the 350 MB headroom; not changed here). CER on synthetic TTS is a proxy, not a real-speaker WER.

## 3. Not measured in this pass (and why)

No numbers are invented for these; earlier measured values are in `PERFORMANCE_BENCHMARKS.md` and
`TAMIL_STT_EVALUATION.md` (fast commands 1.26-1.38 s, model turns 2.7-3.4 s, barge-in stop ~0.7 s, Tamil CER 0.12-0.14 on page `ta`).
- **End-to-end English/Tamil call latency after the fix**: needs calls into the owner's running server, which records chat
  history, memory and audit entries and uses the owner's live model state; the running server also still has the old
  `gpu.py` until it is restarted (not allowed here). Re-run `scripts/jarvis_live_call_test.py "<q>" ta` after the owner's
  next restart; expected Tamil STT ~0.4 s instead of ~5-25 s.
- **Cold start, barge-in re-measurement, voice + remote-desktop CPU/GPU contention**: same dependency on the live server;
  `jarvis_live_bargein_test.py`, `perf_idle_sampler.py` and `bench_video.py` exist for this.
- **Real-speaker Tamil WER**: no real recorded corpus is available (voice-debug turns are unlabelled; no transcripts to score).

## 4. Bluetooth audio reliability (design notes, no code change)

- Headsets expose A2DP (high-quality output only) and HFP (mic + output, 8 or 16 kHz mono). Using the headset mic forces
  HFP, which drops output quality and, on Windows, can switch the device to a different endpoint with a different sample rate.
- Keep capture/playback endpoints resolved per call rather than cached; resample from the endpoint's reported rate
  (the pipeline already resamples to 16 kHz in, 24 kHz out) and tolerate a mid-call rate change by re-opening the stream.
- Prefer the PC/phone built-in mic with Bluetooth output (A2DP) when the owner has not picked the headset mic, so audio
  quality does not collapse; offer the HFP headset mic as an explicit choice.
- Detect a profile switch (device name/rate change) and show a visible "audio device changed" state instead of silently
  recognising garbage; keep the existing consent indicators and emergency stop untouched.
- Needs real headset testing; none was possible here, so nothing is claimed as verified.

## 5. Security notes

No new inputs, routes or permissions. The reserve logic reads the local profile setting only. Strict local-only processing
and the owner's brain/cloud settings are untouched.
