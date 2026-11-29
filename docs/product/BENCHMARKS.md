# Benchmarks (measured only)

Every number here was measured on the stated hardware with `scripts/benchmark_brains.py` (raw records in
`%LOCALAPPDATA%\OpenJarvisLocal\benchmarks\brains.jsonl`). Nothing is extrapolated to other machines.

## Local brains on Jarvis-shaped requests — 2026-11-28

Dev PC: Windows 11, Intel i9-14900HX, 32 GB RAM, NVIDIA RTX 4070 Laptop GPU (8 GB), NVMe. Jarvis's speech models
(Whisper, Kokoro) resident on the GPU in every run. Requests: the real Jarvis system prompt, a planning question, and 0,
6 or 18 real tool schemas; thinking off (`reasoning_effort: none`, as Jarvis runs the local brain); 256 tokens out.

### Ollama, qwen3.5:9b (the current Fast brain)

| Tools | Prompt tokens | First token (warm) | Decode |
|---|---|---|---|
| 0 | 477 | 0.33 s (0.81 s cold) | 40.5 tok/s |
| 6 | 1280 | 0.39–0.45 s | 40.5 tok/s |
| 18 | 2503 | 0.41–0.48 s | 40 tok/s |

### Colibri v2.2.0, Qwen3.6-35B-A3B (int4, 23 GB), CUDA, `--vram 5 --auto-tier`, Ollama's model unloaded

| Tools | Prompt tokens | First token, new prompt | Decode | First token, same prompt again |
|---|---|---|---|---|
| 0 | 477 | 51 s | 11.4 tok/s | 0.24 s (13.5 tok/s) |
| 6 | 1367 | 144 s | 1.3 tok/s | 1.0 s (6.5 tok/s) |
| 18 | 2790 | 339 s | 5.8 tok/s | 1.1 s (5.9 tok/s) |
| 18, cached system prompt + tools, **new question** | ~2765 | **5.0–7.2 s** | **6.8–7.1 tok/s** | |

Also observed: the server was healthy 3 s after start (1823 experts placed in VRAM); a client that disconnected
mid-answer did not wedge the single KV slot (the next request answered in 3.7 s), so upstream issue #2869 did not
reproduce here. Not measured yet: answer quality and tool-call accuracy against Ollama (the reason to use a bigger model).

### What this means for the Deep brain (B3)

- Colibri is **not** a replacement for the Fast brain on this PC: 5–6x slower to decode, and the first request with a
  new system prompt or tool set takes 1–6 minutes.
- It is usable for explicit "think hard" work with a **stable, warm prefix**: ~5–7 s to the first token, ~7 tok/s.
- It needs most of the machine: Ollama's model had to be unloaded, so it can't run beside the Fast brain on 8 GB.
- Decision for now: stays **off by default**. Next, a quality comparison (agent eval cases) decides whether it earns an
  opt-in "Deep" mode that warms its prefix once and swaps with Ollama under the GPU manager.
