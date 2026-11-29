# Software and model license audit (Jarvis 2.0 milestone 8.5)

Done on 2026-11-27 against `requirements.lock` (132 Python packages), the Android app's dependencies and the models
in `%LOCALAPPDATA%\OpenJarvisLocal`.

Labels:
- **[V]**: read from the package's own metadata or license file on this PC.
- **[A]**: taken from the project's published license page. The model folders don't contain license files.

This is an engineering inventory, not legal advice. Have a lawyer review before any commercial release.

## Summary

**For personal use on your own PC, nothing here is a problem.** Selling or distributing Jarvis would hit three
blockers and one condition. Each needs a decision before Jarvis Enterprise, or any paid or public build.

| # | What | License | Why it matters | Options |
|---|---|---|---|---|
| 1 | **openWakeWord's pretrained `hey_jarvis` classifier** (PC, and the phone's fallback) | CC BY-NC-SA 4.0 [A] | Non-commercial only | The phone already relies on the personal model + LiveKit's Apache-2.0 `hey_jarvis` (2026-11-26); drop the openWakeWord classifier from shipped builds (its Apache-2.0 melspectrogram/embedding front-end can stay) |
| 2 | **Meta MMS-TTS Tamil voice** (`tts/mms-tam`) | CC BY-NC 4.0 [A] | Non-commercial only | Ship without it (Tamil speech via a commercial-friendly voice or Gemini TTS by user choice) |
| 3 | **GPL-3.0 pieces pulled in by the voice stack**: `phonemizer` and the espeak-ng data from `espeakng-loader` (needed by `kokoro-onnx`) | GPL-3.0 [V for phonemizer; A for espeak-ng] | Distributing them with Jarvis makes the combined program subject to the GPL | Keep them optional/user-installed, or ship Jarvis itself under the GPL, or use a non-GPL phonemiser |
| 4 | **NVIDIA CUDA wheels** (`nvidia-cublas-cu12`, `-cudnn-`, `-cuda-runtime-`, `-cuda-nvrtc-`, `-cufft-`) | NVIDIA proprietary EULA [V] | Redistribution only on NVIDIA's terms | Let the installer download them from NVIDIA/PyPI rather than bundling them |

Everything else is permissive: MIT, BSD, Apache-2.0, PSF, ISC, MPL-2.0 (file-level copyleft only: `certifi`,
`tqdm`, `pywebpush`, `py-vapid`) and LGPL-3.0 (`pystray`, `python-telegram-bot`: fine when used unmodified as
separate libraries). The obligation for these is keeping their notices.

## Privacy note found during the audit
- **OpenJarvis contains a PostHog analytics client.** `openjarvis/analytics/client.py`; `AnalyticsConfig.enabled` defaults to true. [V]
- **It only starts inside OpenJarvis's own web server** (`openjarvis/server/app.py`). Jarvis never imports that server. It uses only the agent, engine, types, tools and security modules. [V]
- **Nothing has been sent.** No analytics id file exists on this PC. [O]
- **Regression guard.** `test_openjarvis_analytics_never_starts` fails if a Jarvis request ever loads `posthog` or OpenJarvis's server.

## Models

| Model | Used for | License | Label |
|---|---|---|---|
| qwen3.5:9b / 4b (Ollama) | Local brain | Apache-2.0 | [V] `ollama show` |
| Qwen3-1.7B Q4_0 GGUF (phone) | On-phone model | Apache-2.0 | [A] |
| Whisper large-v3-turbo, base (faster-whisper CTranslate2) | English speech recognition | MIT | [A] |
| vasista22/whisper-tamil-medium | Tamil speech recognition | Apache-2.0 | [A]: check the model card before shipping |
| Kokoro-82M v1.0 (`kokoro-onnx`) | English voice | Apache-2.0 | [A] |
| Meta MMS-TTS `tam` | Tamil voice | **CC BY-NC 4.0** | [A]: see blocker 2 |
| openWakeWord melspectrogram + embedding | Wake-word front-end | Apache-2.0 | [A] |
| openWakeWord `hey_jarvis_v0.1` classifier | Wake word (PC; phone fallback) | **CC BY-NC-SA 4.0** | [A]: see blocker 1 |
| LiveKit `hey_jarvis` (livekit-wakeword v2.0.0) | Phone wake word, second check | Apache-2.0 | [V] `assets/wakeword/LIVEKIT_NOTICE` |
| Personal wake model (`wake-personal.json`) | Phone wake word | Trained by Jarvis from the owner's own recordings; the owner's | [O] |
| Silero VAD | Voice activity | MIT | [A] |
| 3D-Speaker CAM++ (sherpa-onnx) | Voice lock | Apache-2.0 | [A] |
| Claude, Gemini (cloud, opt-in) | Cloud brain / TTS | Provider terms of service; not redistributed | [A] |

## Android app
- **ONNX Runtime Android**: MIT.
- **anthropic-java**: MIT [A].
- **androidx core-ktx**: Apache-2.0.
- **llama.cpp v1.0.0** (built in via JNI): MIT [A].
- **Test-only libraries**: JUnit 4 (EPL-1.0, never shipped in the app) and org.json (JSON license; test only).

## Web / HUD
- **three.js**: MIT. It is in `static/vendor/` with its license. [V]

## Python packages (from `requirements.lock`)
Declared licenses [V] (package metadata):
- **Permissive:** MIT, BSD-2/3-Clause, Apache-2.0, PSF-2.0, ISC, MIT-CMU, CNRI-Python. This covers 120 of the 132 packages.
- **MPL-2.0:** certifi, tqdm (MPL/MIT), pywebpush, py-vapid.
- **LGPL-3.0:** pystray, python-telegram-bot (pulled in by OpenJarvis; not used by Jarvis).
- **GPL-3.0:** phonemizer (pulled in by kokoro-onnx and transformers).
- **NVIDIA proprietary:** the five CUDA wheels.
- **No license in metadata:** clr_loader, espeakng-loader and kokoro-onnx. [A] Their repositories state MIT, GPL-3.0 (espeak-ng data) and MIT respectively.

To regenerate the package list, run `python scripts/check_lock.py`. To see licenses, read each package's metadata the way this audit was produced.
