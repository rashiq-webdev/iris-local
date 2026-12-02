# Voice model benchmarks

**No comparison has been measured yet.** This page records real measurements only; nothing here is estimated.

## Current Voice Brain

Jarvis Live uses `qwen3.5:9b` on the developer PC (RTX 4070 Laptop, 8 GB). It runs fully on the GPU at a 4,096-token
context next to English Whisper and Kokoro (measured 2026-11-27); Ollama reported 5.55 GB of graphics memory for it on
2026-12-02. It stays the Voice Brain until another model measures better.

## Planned measurements (not done)

Candidates: Qwen3.5 2B, Qwen3.5 4B, Gemma 4 E2B, Gemma 4 E4B, against Qwen3.5 9B. For each: first-token latency,
end-to-end voice latency, English and Tamil accuracy, structured tool-call accuracy, graphics memory, CPU use, and
interruption handling. Also whether a smaller model lets Tamil Whisper and the voice stay on the GPU.

Each candidate needs a download (1.3–6.6 GB) and the owner's approval before it is fetched.
