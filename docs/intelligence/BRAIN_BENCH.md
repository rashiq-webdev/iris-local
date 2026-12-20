# Brain benchmark (measured)

Generated from `eval/results/brainbench-2026-12-18-2.json` by `scripts/bench_brains.py` (`--render`). Every number below came from that real run on the machine described here; anything not in the table was not measured.

## Machine

- Date: 2026-12-18; commit `5ba58fb`
- GPU: NVIDIA GeForce RTX 4070 Laptop GPU (8188.0 MiB), driver 616.56
- RAM: 32476 MiB total, 5029 MiB free at start; CPU: Intel(R) Core(TM) i9-14900HX
- Ollama 0.40.16 at http://127.0.0.1:11436; fixed num_ctx 4096, temperature 0 to 0.3, think off
- Rails: free RAM >= 2500 MiB to start, abort below 1200 MiB, other-process GPU < 3000 MiB, 3 runs per probe

## Results

| Model | Status | Load s | TTFT s | Prompt tok/s | Gen tok/s | GPU % | Peak GPU +MiB | Peak Ollama RAM MiB | Min free RAM MiB | Quality |
|---|---|---|---|---|---|---|---|---|---|---|
| qwen3.5:2b | ran | 31.25 | 0.219 | 5361.93 | 87.54 | 100.0 | 3029 | 24 | 2847 | 0.91 |
| qwen3.5:4b | aborted: free RAM below the abort rail (free RAM fell under 1200 MiB) | 24.99 | 0.312 | 2452.93 | 65.36 | 100.0 | 3755 | 26 | 1151 | 0.9 |
| dolphin-llama3:8b | not run: stopped after qwen3.5:4b: aborted: free RAM below the abort rail | - | - | - | - | - | - | - | - | - |
| qwen3.5:9b | not run: stopped after qwen3.5:4b: aborted: free RAM below the abort rail | - | - | - | - | - | - | - | - | - |

Quality is the pass rate over all probe runs (unsupported probes excluded): category pass rates per model:

- qwen3.5:2b: tool_json 1.00, tool_native 1.00, reasoning 1.00, format 0.89, language 0.75, coding 1.00
- qwen3.5:4b: tool_json 1.00, tool_native 1.00, reasoning 1.00, format 0.89, language 0.75, coding 1.00

Run stopped: stopped after qwen3.5:4b: aborted: free RAM below the abort rail.

## Recommended roles for this machine (from the rows above only)

**Read this first:** only qwen3.5:2b finished. qwen3.5:4b was aborted by the RAM safety rail (other programs were using memory during the run) and dolphin-llama3:8b and qwen3.5:9b were never loaded. The table below therefore names the 2b for every role only because it is the single finished measurement; it is NOT evidence that a 2b is the right 'deep' or 'coder' brain. Rerun `scripts/bench_brains.py` when more than about 6 GB of RAM is free to measure the larger models.


| Role | Model | Evidence |
|---|---|---|
| fast | qwen3.5:2b | qwen3.5:2b: 87.54 tok/s, quality 0.91, GPU offload 100.0%, peak GPU +3029 MiB |
| chat | qwen3.5:2b | qwen3.5:2b: 87.54 tok/s, quality 0.91, GPU offload 100.0%, peak GPU +3029 MiB |
| deep | qwen3.5:2b | qwen3.5:2b: 87.54 tok/s, quality 0.91, GPU offload 100.0%, peak GPU +3029 MiB, reasoning 1.00 |
| coder | qwen3.5:2b | qwen3.5:2b: 87.54 tok/s, quality 0.91, GPU offload 100.0%, peak GPU +3029 MiB, coding 1.00 |
| vision | not measured | this harness has no vision probe |
| verifier | deterministic checks first; model only when undecided: qwen3.5:2b | qwen3.5:2b: 87.54 tok/s, quality 0.91, GPU offload 100.0%, peak GPU +3029 MiB |

Small sample: 3 runs per probe, one machine, one day. Treat differences of a few points as noise.

## Settings worth trying (documented, NOT measured here, NOT implemented)

These are real Ollama / llama.cpp options. None was tested on this machine by this benchmark, so no speed or quality
claim is made for them. Ollama reads them from the server environment (restart needed), not per request.

- KV-cache quantisation: `OLLAMA_KV_CACHE_TYPE=q8_0` (about half the cache memory of f16) or `q4_0`. Needs flash
  attention. Expect more context for the same VRAM; quality impact not measured.
- Flash attention: `OLLAMA_FLASH_ATTENTION=1`. Lowers attention memory use; speed effect not measured.
- CPU offload: per-request option `num_gpu` (layers on the GPU). Fewer layers frees VRAM for context but is slower;
  `OLLAMA_GPU_OVERHEAD` reserves VRAM for other apps.
- Residency: `keep_alive` per request and `OLLAMA_MAX_LOADED_MODELS` decide how many models stay loaded.
- Vision, and any model not in the table: not measured.

