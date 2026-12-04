# Jarvis AI Hub — implementation status

The AI Hub turns Jarvis's two-model Model Manager into a hardware-aware catalog of free local models for Windows (and,
later, control from Android). Work is delivered in slices, each with its own commit and tests. Evidence is linked; any
statement without "measured" or "tested on" is an estimate.

Last updated: 2026-12-02.

## P0 — backend

| Slice | What | State | Evidence |
|---|---|---|---|
| 1 | Versioned catalog, `config/model_catalog.json` + `jarvis_core/model_catalog.py` | Done | 26 models verified on ollama.com 2026-12-02; cloud-only tags excluded; validation tests (`tests/test_model_catalog.py`) |
| 2 | Hardware inventory, `hardware.inventory()` | Done | Every GPU via DXGI (dedicated vs shared memory), NVIDIA free VRAM via NVML, CPU instruction sets, RAM, disk, battery, engines, models. Tested on the real RTX 4070 laptop (found and fixed a duplicate-GPU bug) and on simulated CPU-only, iGPU, AMD and multi-GPU PCs (`tests/test_hardware_inventory.py`) |
| 3 | Recommendation engine, `jarvis_core/recommend.py` | Done | Classes: compatible, reduced context, CPU fallback, slow, insufficient memory or storage, incompatible, experimental; reasons name the numbers. Reserves for Windows, Jarvis's voices, Tamil speech, streaming. Simulated 4–128 GB RAM and 4–48 GB GPU profiles (`tests/test_recommend.py`, `HARDWARE_RECOMMENDATIONS.md`) |
| 4 | Download manager, `jarvis_core/model_downloads.py` | Done | Catalog-only names, confirmation, disk check, progress/speed/time left, cancel/retry (Ollama resumes), install check, history, delete with protection. **Tested against a fake Ollama only — no real model was downloaded** (that needs the owner's OK: several GB) |
| 5 | AI Hub API (`/api/v1/ai-hub…`) + measured memory | Done | `GET /api/v1/ai-hub` (hardware, every catalog model with its fit and reasons, per-purpose recommendations, installed and other installed models, download, storage), `GET/POST /api/v1/ai-hub/downloads` (start/cancel/retry), `POST /api/v1/ai-hub/models/delete`. Built on this PC against the real Ollama in 0.75 s. `model_measure` records real VRAM for models fully on the GPU and uses it instead of the estimate (`tests/test_ai_hub_api.py`) |

Manual selection: the existing `/api/v1/models/choice` still limits the everyday model to the two approved models
(`models.MODELS`). Widening it is deliberately separate (see "Safety boundary").

## Safety boundary (unchanged so far)

- Jarvis's engine runs tools only with the approved local models (`qwen3.5:9b`, `qwen3.5:4b`). A catalog model can be
  downloaded and recommended, but it gets tools only after it passes Jarvis's structured tool-call tests on that PC —
  that gate is the next step before any new model can be chosen as a brain.
- Downloads and deletions: Jarvis Desktop on this PC only, confirmed, audited (`models.download`, `models.delete` in
  the permission broker). Phones get model control later, with their own per-device grant (off by default).
- Model names sent to Ollama come only from the catalog, never from client text.

## P1 / P2 — done so far

| What | State | Evidence |
|---|---|---|
| Windows AI Hub screen | Done | Designed in Stitch from real data; Overview, Explore, Installed, Downloads, Brains (the old Models page folded in). Installed and checked by screenshots against the live server |
| Phone access | Done | Per-device `models` grant (off by default); phones read the Hub without the PC's folders (`tests/test_ai_hub_phone.py`) |
| Android AI Hub screen | Built, not yet seen on a device | Designed in Stitch; build + 150 JVM tests pass. The phone's debugging port changed and the emulator couldn't run (low memory) |
| First-run model step (desktop) | Done | One-time step after sign-in; never downloads on its own (`ModelStep.test.tsx`) |
| Website hardware advisor | Done (not deployed) | TypeScript port of `recommend.py`; `scripts/check_website_recommend.mjs` matches the Python engine on 456 simulated PCs |
| Real download through the manager | Done | qwen3.5:2b, 2.68 GB in 150 s, Ollama sha256 check passed, then installed |

## Still to do



- Windows AI Hub screens (Obsidian Cyan Precision), brain profiles (Reflex, Lite, Voice, Balanced, Coding, Deep, Auto),
  dedicated Voice Brain and its benchmarks, Android AI Hub screen, first-run onboarding, website hardware advisor,
  benchmark suite, bring-your-own-model import, llama.cpp/Colibri catalog entries.

## Hardware actually tested

Only one PC: Intel i9-14900HX, 32 GB RAM, NVIDIA RTX 4070 Laptop (8 GB) + Intel UHD, Windows 11. Every other profile in
these documents is simulated.
