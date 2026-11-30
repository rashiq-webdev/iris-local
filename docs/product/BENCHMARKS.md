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

## Prompt caching on the local Fast brain (2026-11-30, dev PC, RTX 4070 Laptop 8 GB, qwen3.5:9b warm)

`scripts/bench_prompt_cache.py`, the same 3-turn conversation twice per layout, both layouts run twice.

| Layout | prompt_eval_count per turn | First text token |
|---|---|---|
| Time in the system prompt (old) | 466 / 487 / 506 every pass | 550-630 ms (one cold 952 ms) |
| Time at the end of the message (new, c02) | 467 / 488 / 507 every pass | 549-602 ms |

Ollama evaluated the whole prompt on every turn in both layouts: no prefix-cache reuse with this model, so the new
layout gives no measurable gain (and costs nothing). A plausible cause (not verified): qwen3.5 mixes recurrent
(linear-attention) layers with attention, and Ollama may not reuse cached prefixes for such models. Worth re-checking
with a pure-attention model or a newer Ollama.

## Remote desktop on the owner's phone (2026-11-30, phone and PC on the same Wi-Fi, over Tailscale, 1080p, NVENC)

A moving window on the PC, the phone's live view at default quality (Auto = balanced, 30 fps), 25 s per run:

| ACK window | fps (viewer / server) | Link (ACK wait) p50 / p95 | Time blocked on a full window | Capture p50 | Encode p50 | Phone decode |
|---|---|---|---|---|---|---|
| 3 | 30 / 29.9 | 16 / 32 ms | 2 samples | 6.2 ms | 14.1 ms | 16 ms |
| 6 | 29 / 29.5 | 16 / 32 ms | 2 samples | 5.9 ms | 14.1 ms | 16 ms |
| 10 | 29 / 29.8 | 16 / 32 ms | 0 | 6.0 ms | 14.3 ms | 18 ms |

On this link the ACK window is not the limit: the stream runs at the profile's 30 fps cap. The earlier ~13 fps was most
likely a mostly still screen (unchanged frames aren't sent) or a slower network.

Sharp ("high", 60 fps capture, 12 Mbit/s), same setup: 31-32 fps (server 31.9), link p50 16 ms, phone decode 19 ms,
capture p50 5.9 ms, encode p50 13.6 ms, the worker's whole frame ~31 ms. The limit is the worker doing capture,
conversion, change check and encode one after another per frame; pipelining them is the next step (Codex h1).

Pipelined worker (Codex h1, capture thread + encode thread), same setup at Sharp: server 25 fps, phone 11 fps, capture
p50 18.6 ms (was ~6 ms), ACK wait p95 94 ms. Slower than the serial worker, so it was reverted (7b2c9cb). The phone
may have been in use during this run, but the PC-side numbers alone rule it out. Next ideas: a lower-latency NVENC
preset to cut the ~14 ms encode, and overlapping the websocket send with the next capture in the server.

Switchable experiments (Codex i1), A/B on the phone at Sharp: baseline 24 fps (a 94 ms link hiccup during that run),
encfast (NVENC p1/CBR/no lookahead) 31-32 fps, overlap (next frame requested during the send) 32 fps, both 31 fps.
Encode p50 stayed ~14 ms in every case: reverted.

Open question: the same worker encodes a frame in ~2.8 ms in `scripts/bench_video.py` (also as a hidden windowless
process: 50.8 fps, so it isn't Windows power throttling) but ~14 ms inside a live session, where ~21 ms of work per
frame misses every other screen refresh (hence ~30 fps). Measured with nvidia-smi: during a live phone session the GPU stays in P8
(graphics 210 MHz, video 765 MHz, memory 405 MHz, encoder ~11 % busy); during bench_video it runs in P0 (1605 / 1515 /
8001 MHz). So the live session's encodes run on an idle-clocked GPU: that is the ~14 ms encode and the ~30 fps cap.
Next: find why the live worker doesn't raise the clocks (NVIDIA per-application power management for Jarvis's
python.exe, or what differs between the worker started by the server and the benchmark), then re-measure.

Follow-up the same morning: a live phone session with bench_video running alongside (to force the GPU busy) still
showed P8 / 210 MHz and ~30 fps (encode p50 15 ms); the PC was on AC power (Balanced plan). So the earlier P0 reading
during bench_video alone isn't reliably reproducible, and the GPU's clock behaviour during streaming is still the
open question. Candidate next steps (owner's choice, they change the PC's settings): NVIDIA Control Panel ->
Manage 3D settings -> python.exe (Jarvis's venv) -> Power management mode: Prefer maximum performance; or the
Windows power plan "Best performance" while streaming. Re-measure with `nvidia-smi` and the phone's stats line.

With NVIDIA "Prefer maximum performance" set for Jarvis's Python (owner, 2026-11-30), same test at Sharp: the GPU
stays in P0 (1605 MHz) during the stream, encode p50 3.96 ms (was ~14), the PC sends 40.2 fps (was 31.9), but the
phone still shows 32 fps with decode ~21 ms per 1080p frame: the phone's decoder is now the limit. Options for higher
phone fps: a lower resolution at 60 fps (e.g. 1600x900 or 1280x720), or checking that the phone uses its hardware
decoder (WebCodecs hardwareAcceleration "prefer-hardware").

Hardware-decoder check (WebCodecs hardwareAcceleration "prefer-hardware", the phone reports 1080p H.264 hardware
decoding as supported): decode 19 ms default vs 20 ms preferring hardware, so the phone most likely already decodes
in hardware; switch removed. Both runs had a 94 ms link and encode back at ~12.5 ms: the max-performance setting
didn't hold the GPU at P0 every time. Remote desktop fps on this phone today: ~30-32 fps shown, ~40 fps sent at best.

Smooth (720p 60, Codex j1), same phone, moving window, 2026-11-30 (link and GPU clocks varied between runs):

| Quality | ACK window | Link p50 | Encode p50 | PC sends | Phone shows | Phone decode |
|---|---|---|---|---|---|---|
| Smooth | 3 | 94 ms | 8.9 ms | 26.5 fps | 27 fps | 12 ms |
| Sharp (1080p) | 3 | 94 ms | 12.5 ms | 25 fps | 26 fps | 20 ms |
| Smooth | 6 | 16 ms | - | 40.9 fps | **42 fps** | 15 ms |
| Smooth | 10 | 16 ms | - | 41.4 fps | 40 fps | 14 ms |
| Smooth | 3 | 16 ms | 13.9 ms | 29.6 fps | 30 fps | 17 ms |
| Sharp (1080p) | 3 | 16 ms | 13.9 ms | 31.4 fps | 30 fps | 17 ms |

Smooth cuts the phone's decode to 12-17 ms (vs ~20 ms at 1080p) and gave the best result so far (42 fps shown with
window 6). The runs are noisy: the GPU often stays in P8 (encode ~14 ms) despite "Prefer maximum performance", and on
a slow link (94 ms) the 3-frame window caps fps near 3 / RTT. Candidates to make it reliable: keep the GPU clocked up
while a stream is active, and a larger ACK window for Smooth (6) - to confirm with repeated runs.

GPU keep-awake (Codex k1: a 1 MB CUDA memset every 5 ms through nvcuda.dll in the worker): it ran (gpu_awake true on
every frame) but the GPU still fell from P0 to P8 after ~8 s; removed. Through the real worker process (VideoSession)
Smooth produced 46 fps on the PC even in P8, so 720p60 doesn't depend on the clocks the way 1080p does. Smooth keeps
an ACK window of 6 by default (k2).

Smooth with its default window 6 on a slow link (2026-11-30, round trip 109-125 ms): Smooth 36 and 42 fps shown vs
Sharp (window 3) 17 fps on the same link: on slow links Smooth gives about twice the frame rate.

## Brain quality: tool choice and short reasoning (2026-11-30, `scripts/eval_brains.py`, token cap 256)

| Brain | Tool choice | Reasoning | Tool cases first token | Reasoning first token / speed |
|---|---|---|---|---|
| Ollama qwen3.5:9b (default Fast brain, think off) | 6/6 | 5/10 | 0.9-2.8 s (12.9 s on the first, cold) | ~0.6 s, ~35 tok/s |
| Colibri qwen36-35b (Deep brain, run for the eval only; settings untouched) | 6/6 | 9/10 | 4-528 s (6-9 min when the long tool list is a new prefix) | 7-51 s |

qwen3.5:9b missed: a discount-then-tax price, a clock-time sum, a taps/work rate, an LCM and a probability fraction
(arithmetic with several steps, answered in under a second with thinking off). Colibri answered all of those and only
missed "all but 7 of 19 birds", but takes minutes on new prompts: it stays the optional Deep brain, chosen per
request; Ollama qwen3.5:9b stays the default.
