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

## Planned measurements (not done)

Candidates: Qwen3.5 2B, Qwen3.5 4B, Gemma 4 E2B, Gemma 4 E4B, against Qwen3.5 9B. For each: first-token latency,
end-to-end voice latency, English and Tamil accuracy, structured tool-call accuracy, graphics memory, CPU use, and
interruption handling. Also whether a smaller model lets Tamil Whisper and the voice stay on the GPU.

Each candidate needs a download (1.3–6.6 GB) and the owner's approval before it is fetched.
