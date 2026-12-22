# Jarvis AI Hub — implementation status

The AI Hub turns Jarvis's two-model Model Manager into a hardware-aware catalog of free local models for Windows (and,
later, control from Android). Work is delivered in slices, each with its own commit and tests. Evidence is linked; any
statement without "measured" or "tested on" is an estimate.

Last updated: 2026-12-04 (afternoon).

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

## 2026-12-04: community models, profiles, voice brain, review

| What | State | Evidence |
|---|---|---|
| Experimental community catalog (18 Ollama listings), import (GGUF, Ollama model, local endpoint), model trust gate, AI Security Lab | Done, deployed to the PC server, desktop app, phone and website | Stages 1-7 in `docs/intelligence/COMMUNITY_MODELS.md`; Security Lab run for real on one community model (Llama 3.2 3B abliterated vs Qwen3.5 2B): the community model failed 3 of 8 trust checks and stays chat-only |
| Independent security review (Codex gpt-6.2-astra, 15 findings) | 14 fixed, 1 deferred (stored broker approvals), 3 sub-parts deferred | `tests/test_review_fixes_trust.py`, `tests/test_review_fixes_import.py`, `tests/test_security_lab.py`; merged tree: 1272 Python tests, only the known timing flake `test_pc_mic.test_thirty_minute_cap` errors in a full run and it passes alone |
| Configurable brain profiles (Reflex, Lite, Voice, Balanced, Coding, Deep, Community, Custom, Auto) | Built and merged (not yet deployed to the running server) | `docs/intelligence/BRAIN_PROFILES.md`; `tests/test_brain_profiles.py` (22 tests); desktop 168 vitest tests; Profiles section in the Brains tab. Not yet seen on screen. The engine allow-list now admits catalog, community and imported models (before, a selected community model could never run); tools still go through `model_trust` |
| Voice Brain benchmark (Qwen3.5 2B / 4B / 9B) | Measured, decision made | `docs/intelligence/VOICE_MODEL_BENCHMARKS.md`: 4B passed 12/12 tool cases and matched the 9B on accuracy with 2.3 GB less graphics memory; real Live calls: English median 2.18 s (4B) vs 1.79 s (9B), 3 calls each. Voice profile default = Qwen3.5 4B. **Tamil end-to-end latency not measured**: the recogniser returned empty text for the synthetic Tamil question in 5 of 6 calls; the 2B cannot yet be run through Live |
| Website on https://jarvis-local-ai.duckdns.org | Live, verified | All 15 pages return 200 (unknown path 404); HTTPS certificate valid; security headers incl. Content-Security-Policy and COOP; headless-browser check: no CSP violations, filters hydrate, no element wider than the viewport at 390 px on 9 pages |

## 2026-12-22: code work in the agent loop (Intelligence 2.1, coding track)

| What | State | Evidence |
|---|---|---|
| A failed command is shown to the model with its end (the assertion), files keep their line breaks and indentation | Built | Before: 300 characters of the failure, file text on one line. `tests/test_agent_coding.py` |
| `Files involved:` line while a run is red: files from the traceback and the request, read or not, library files left out | Built | same tests |
| No completion on code changed after the last test run; that run is really repeated after an edit (before: the stored pass was returned) | Built | same tests, one with real files and real unittest runs in the eval sandbox |
| The loop's command rules know the app's own tools (`run_dev_command`, `run_shell`, `read_code`), not only the sandbox names | Built | same tests |

Unit-test evidence with a scripted model only: **no real model was run**, so the effect on 4B/9B results is not measured.
Not built: a diff of the changes shown before finishing; protection of tests the user said not to change; steps that only ask
the model to think ("examine the error"), which still cannot be verified; long tool results are cut to 3500 characters from
the start before the loop sees them (`tooling.to_openjarvis`), so the end of a very long test log can still be lost.

## Still to do

- Strict local-only mode (agent finished building; not yet verified or merged), optional LiveKit setup in the Windows installer
  (in progress), Android AI Hub on real hardware (the phone's debugging port changed; needs a new port), Jarvis Connect
  hardware tests (extended display, clipboard, remote desktop performance, Privacy Mode recovery), clean-machine install /
  uninstall / reinstall, signed APK/AAB, release-candidate package with SHA-256 checksums, Tamil end-to-end voice
  measurement with real speech, Gemma 4 voice candidates.

## Hardware actually tested

Only one PC: Intel i9-14900HX, 32 GB RAM, NVIDIA RTX 4070 Laptop (8 GB) + Intel UHD, Windows 11. Every other profile in
these documents is simulated.
