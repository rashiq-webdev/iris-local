# Voice model benchmarks

This page records real measurements only; nothing here is estimated. Speed and a basic tool-call test are measured
for the two installed models; a full voice comparison (end-to-end latency, accuracy) is not done yet.

## Current Voice Brain

Jarvis Live uses `qwen3.5:9b` on the developer PC (RTX 4070 Laptop, 8 GB). It runs fully on the GPU at a 4,096-token
context next to English Whisper and Kokoro (measured 2026-11-27); Ollama reported 5.55 GB of graphics memory for it on
2026-12-02. It stays the Voice Brain until another model measures better.

## Measured on the developer PC (2026-12-02/03)

RTX 4070 Laptop 8 GB, Ollama 0.40.16, 4,096-token context, thinking off, `jarvis_core/model_bench.py` (one uncounted
warm-up prompt, then an English, a Tamil and a reasoning prompt; replies capped at 160 tokens).

| Model | First token (mean) | Tokens/s | Graphics memory | Cold load | Tool-call test |
|---|---|---|---|---|---|
| Qwen3.5 2B (Q8_0) | 0.09 s | 81 | 2.18 GB | 10.1 s | 4/4 passed |
| Qwen3.5 9B (Q4_K_M) | 0.26 s | 39 | 5.16 GB | 13.2 s | 4/4 passed |

The 9B row is from the first run, before the warm-up prompt was added (its first prompt then included a one-off
delay, so its mean is slightly pessimistic). The tool-call test has four easy cases: passing it is a minimum check,
not proof of reliable tool use. End-to-end voice latency, accuracy and interruption handling are not measured yet.

## Voice Brain comparison (2026-12-04)

Real measurements on the developer PC (RTX 4070 Laptop 8 GB, 32 GB RAM, Ollama, 4,096-token context, thinking off),
produced by `scripts/voice_brain_benchmark.py` (results file: `%LOCALAPPDATA%\OpenJarvisLocal\benchmarks\voice_brain.json`).

| Model | First token | Tokens/s | Graphics memory | Tool-call test (v2, 12 cases) | English questions | Tamil questions |
|---|---|---|---|---|---|---|
| Qwen3.5 2B | 0.11 s | 87 | 2.18 GB | 10/12 | 7/8 | 5/8 |
| Qwen3.5 4B | 0.13 s | 66 | 2.87 GB | 12/12 | 8/8 | 7/8 |
| Qwen3.5 9B | 0.15 s | 41 | 5.16 GB | 11/12 | 8/8 | 7/8 |

Questions are eight short fixed factual and arithmetic questions per language, asked with Jarvis's spoken-turn system
prompt; an answer counts when it contains an expected word. Eight questions is a small sample: one miss moves a result.

Real Jarvis Live calls (`scripts/jarvis_live_call_test.py`: a spoken question into a fresh room, time from the end of the
speech to the first reply audio; one uncounted warm-up call first; the everyday model setting was switched per model and
restored afterwards):

| Model | English median (3 calls) | Tamil | Graphics memory used on the whole GPU during Live (with Whisper and Kokoro loaded) |
|---|---|---|---|
| Qwen3.5 4B | 2.18 s (1.84-2.35) | 1 of 3 calls answered, 1.47 s | 5.9 GB |
| Qwen3.5 9B | 1.79 s (1.77-1.85) | 0 of 3 calls answered | 6.4 GB |
| Qwen3.5 2B | not measured: it cannot be chosen as the everyday model yet | | |

**Tamil end-to-end could not be measured.** In 5 of 6 Tamil calls Jarvis's speech recognition returned an empty
transcript (the server audit shows `chars: 0` after the recogniser ran), so no turn started. The question audio is
Jarvis's own Tamil text-to-speech played into the room, so this may be a harness artefact (the recogniser not reading
synthetic Tamil) rather than a fault with real Tamil speech; it is independent of which model is used. Tamil accuracy
above is text-level (the model answering Tamil text), which does not include recognition. Real Tamil speech through the
phone has still to be checked by a person.

**Reading the evidence.** The 4B matched the 9B on accuracy (English 8/8, Tamil 7/8), passed all 12 tool-call cases
(the 9B passed 11 and missed one safety case, the 2B missed two), and needs 2.3 GB less graphics memory, which leaves room
for the voices and a larger Tamil recogniser. The 9B was 0.4 s faster to the first reply sound in the English calls
(three calls each, so this is not conclusive; the 4B decodes faster, so the gap probably comes from elsewhere in the
pipeline). The 2B is the fastest and smallest but missed more questions and tool cases and is not recommended for voice.

**Decision.** The Voice profile default is Qwen3.5 4B (best tool reliability and accuracy per gigabyte, English reply
about 2 s). Qwen3.5 9B stays the Balanced/everyday model. Re-run this script after any change to the voice pipeline, and
add the 2B and Tamil end-to-end rows when they can be measured.

**Verified after deployment (2026-12-04, 15:57).** With the Auto profile active, three real English Jarvis Live calls on the deployed build were answered by `qwen3.5:4b` under the Voice profile (the audit log records profile `voice`, reason "This is a spoken conversation"): 2.05 s, 1.91 s and 2.47 s from the end of the question to the first reply sound, and all three replies were correct (Paris, 132, Mercury).

## Not measured yet

Gemma 4 E2B and E4B (each needs a download and the owner's approval), CPU use, and interruption handling.
