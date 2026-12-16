# Offline voice audit (lane V1), 2026-12-16

Dev PC: Windows 11, RTX 4070 Laptop GPU (8188 MB), 32 GB RAM, Python 3.11.9 venv, driver 616.56.
All numbers below come from `scripts/bench_voice_offline.py` run once on this PC (CPU mode, no `--gpu`, no
`--turbo`), while the owner's other processes were running (Android emulator and a pythonw process held the GPU at
2462 of 8188 MB used, 5487 MB free; the Ollama port 11436 did not answer a probe at the time). One run only, so treat
differences under about 20% as noise. Reproduce with:

    python scripts/bench_voice_offline.py --md voice_bench.md --json voice_bench.json [--gpu] [--turbo]

The script never downloads, never touches the microphone or the network, never writes to the data folder, and skips
whatever is not installed.

## Components (read from code and the data folder)

| Role | Component | Files / size on disk | Device in code | Offline, no key |
|---|---|---|---|---|
| STT (English, default) | faster-whisper, Whisper large-v3-turbo | `speech-model-turbo` 1546 MB | CUDA int8_float16, CPU int8 fallback (`jarvis_core/speech.py`) | yes |
| STT (fallback) | Whisper base | `speech-model` 141 MB | CPU int8 | yes |
| STT (Tamil) | whisper-tamil-medium (CTranslate2) | `speech-model-tamil` 1458 MB | CUDA only if `gpu.place` finds room, else CPU | yes |
| TTS (English) | Kokoro v1.0 via kokoro-onnx, voice bf_emma | `tts/kokoro` 337 MB | onnxruntime-gpu CUDA, CPU fallback | yes |
| TTS (Tamil) | Meta MMS-tam (VITS) | `tts/mms-tam` 277 MB | torch is the CPU build (2.15+cpu): CPU only | yes |
| TTS (fallbacks) | Windows SAPI, eSpeak NG | OS / `espeak` folder | CPU | yes |
| TTS (optional cloud) | Gemini TTS | none | cloud | no, needs a key; blocked by `strict_local` |
| VAD | Silero VAD: inside faster-whisper (`vad_filter`, 500 ms silence), the LiveKit agent plugin (`VAD_MIN_SILENCE` 0.30 s), and `wakeword/silero_vad.onnx` | 1.7 MB | CPU | yes |
| Wake word | openWakeWord (`hey_jarvis_v0.1` plus melspectrogram and embedding models) and the personal wake config | `wakeword` 8.8 MB | CPU | yes |
| Speaker check | CAM++ 3D-Speaker via sherpa-onnx (`voiceprint.py`) | 27 MB | CPU | yes |

The owner's wake weights and voice recordings were not opened or used.

## Measured (CPU, one run, this PC)

Cold import in a fresh interpreter (`python -I`): numpy 0.18 s, onnxruntime 0.40, faster_whisper 0.48,
ctranslate2 0.14, kokoro_onnx 0.59, sherpa_onnx 0.32, sounddevice 0.36, pynvml 0.04, torch 2.61, openwakeword 13.2,
transformers 20.6 (these two are the outliers: avoid importing them on a latency path).

Model session loads on CPU: Whisper base 0.60 s, Kokoro 1.11 s, Silero VAD 0.08 s, CAM++ 0.76 s, openWakeWord models
0.01 to 0.02 s each.

Kokoro on CPU (8 intra-op threads, bf_emma, 1 warm-up then 3 timed calls, median): "Opening the calculator." 0.62 s for
1.6 s of audio; a 3.95 s sentence 1.35 s (real-time factor 0.34). The code comments record 0.22 s on CUDA for a short
sentence (2026-11-25); that was not re-measured here.

Whisper base on CPU int8 (beam 5, English forced, median of 3): 0.61 s for 3.95 s of synthetic Kokoro speech
(real-time factor 0.15), transcript matched the sentence exactly. This is a round trip on machine speech and says
nothing about accuracy on a real voice.

## Could not measure

- Real-voice accuracy, wake false accepts or rejects: needs microphone audio. There is no audio fixture under `tests/`,
  and the only recordings on disk are the owner's, which this audit must not use.
- Turbo and Tamil Whisper speed, MMS Tamil synthesis speed: heavy loads, available through `--turbo` but not run, to
  avoid contending with the live server. Documented figures in code comments (0.5 s turbo per phrase on GPU, 0.32 s
  Tamil on GPU, 4.2 s Tamil on CPU) are the owner's earlier measurements.
- Any GPU number: `--gpu` was not used so the running server's VRAM view stayed unchanged.
- Ollama chat model VRAM: not queried; sizes come from `jarvis_core/gpu.py` constants.
- Full-turn latency (mic to first audio): needs the live server.

## What fits in 8 GB beside the chat model

Arithmetic on the sizes documented in `jarvis_core/gpu.py` and `speech.py` (not measured), budget 8188 minus 350 MB
headroom:

| Resident on GPU | Documented MB | Fits |
|---|---|---|
| qwen3.5:4b + turbo Whisper + Kokoro | 5360 | yes, 2478 MB spare |
| the same + Tamil Whisper | 6210 | yes, 1628 MB spare |
| qwen3.5:9b + turbo Whisper + Kokoro | 7760 | yes, only 78 MB spare |
| qwen3.5:9b + turbo + Kokoro + Tamil | 8610 | no |

Recommendations (all already installed, nothing new to download): use qwen3.5:4b as the voice model (already the
Voice profile default) so every speech model stays on the GPU; with the 9B everyday model keep Whisper and Kokoro on
the GPU and let Tamil Whisper fall to CPU or load on demand, which is what `gpu.place` already does. Keep MMS Tamil on
CPU (the installed torch is CPU-only). Whisper base is a sensible degraded fallback at 141 MB and about 0.15x real time
on CPU. Anything bigger than the current set (for example a larger Whisper) would not fit beside the 9B.

## Design note: PC hold-to-talk (flag `ptt`), not implemented

Goal: a keyboard-driven alternative to wake word and open-mic VAD on the PC, reliable in noise.

- Hotkey: a global hotkey registered by the desktop shell (default Ctrl+Alt+Space, configurable, conflict check on
  save). Press and hold starts capture, release ends it. It must work with Iris unfocused, so it belongs in the native
  shell or the Rust input worker, not in the web page. Respect the existing emergency stop and the muted/paused flags
  (`microphone-muted`, `paused`): a muted mic never starts, and the HUD shows the mic state while held.
- Capture: open the microphone only while the key is down (privacy benefit), keep a 300 ms pre-roll ring buffer so the
  first syllable is not clipped, cap a press at 30 s, ignore presses under 200 ms.
- Early endpointing: after release, no further wait. For a tap-to-start variant, end the utterance when Silero VAD sees a
  250 ms pause (down from the current 500 ms in `OPTIONS` and 300 ms in the LiveKit agent), then send the audio straight to
  STT. Keep the 500 ms setting for open-mic mode, where short pauses inside sentences are common.
- Pipeline: reuse `speech.transcribe`; skip the wake-word and speaker-lock stages for the press (the key press is the
  consent), but keep the hallucination and quiet-clip filters. Barge-in: pressing the key while Iris speaks stops the reply
  first.
- Flag and tests: `ptt` default off; unit-test the state machine (press, release, short tap, mute, cap) with a fake
  audio source; measure release-to-transcript latency with this benchmark's synthetic clip before enabling.
