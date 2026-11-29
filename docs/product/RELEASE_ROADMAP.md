# Release roadmap (Windows + Android + website)

Order follows the launch brief (A → G). Each work package ends with tests, a security review, the status update in
IMPLEMENTATION_STATUS.md and a commit; deploys and pushes only with the owner's OK. Items marked **Owner** need a decision
or an action only the owner can take.

## A. Stabilisation (now)

| # | Work | Notes |
|---|---|---|
| A1 | Finish phone verification: C5 share sheet, C7 clipboard, C9 PC→phone media keys, C10 calls/replies | needs the owner at the phone; calls only to numbers the owner picks |
| A2 | Privacy Mode control in Jarvis Desktop; test lock on disconnect, multi-monitor, local audio mute, crash/network recovery on the real PC | physical monitors observed before "release ready" |
| A3 | Correct the stale older docs (contradictions listed in IMPLEMENTATION_STATUS.md) | |
| A4 | CI: **Owner** checks GitHub billing (every run is `startup_failure`, 0 jobs); then make the pipeline green. Jobs: Python (tests + security), Jarvis Desktop (tsc + vitest, added 2026-11-28). Android needs llama.cpp fetched in CI first (its source is outside the repo); THIRD_PARTY_NOTICES --check needs Rust in CI | |
| A5 | Open security items: M14 DevTools port auth, `read_webpage` DNS rebinding, L2/L3 and the rest of docs/v2/SECURITY_AUDIT.md; "Open on PC" public-DNS bypass | |
| A6 | ~~Parameterise personal values now, in the private repo~~ Done 2026-11-28 (app URL via `local.properties`; getting it from pairing moves to onboarding C6) | no behaviour change for the owner |

## B. Intelligence

| # | Work | Notes |
|---|---|---|
| B1 | Colibri provider: OpenAI-compatible client to a local `coli serve` (127.0.0.1, API key on), `/health` readiness, supervised start/attach, `max_tokens` always set, timeouts; on 429/503/timeout it says so and the request can go to the local Ollama brain (never to a cloud brain unless cloud is already the active choice); behind the existing broker. Provider done 2026-11-28 (`tests/test_colibri.py`); supervisor and routing after the first real run | optional engine, off by default |
| B2 | Benchmark script (first token, tokens/s, tool-call accuracy) for Ollama vs Colibri on the dev PC (RTX 4070 Laptop GPU, 8 GB VRAM; i9-14900HX; 32 GB RAM), CPU-only and iGPU where available | numbers published only as measured |
| B3 | Deep-brain routing: only "deep"/planning requests, reduced tool set and short prompts (Colibri's prefill is slow on CPU paths) | enable by default only if B2 justifies it |
| B4 | Model Manager: hardware detection (exists: `hardware.py`, `gpu.py`) → recommendation with download size → consent install/pull → load/unload, VRAM reservations | |
| B5 | Streaming chat replies + Stop/Retry in Jarvis Desktop | |
| B6 | Coding brain (local coding model via Ollama) | |

Colibri candidate model: Qwen3.6-35B-A3B (23 GB download; tool calling). Known upstream Windows issues (CUDA hangs,
KV slot leak on disconnect) are tracked before enabling it anywhere.

## C. UI/UX

| # | Work |
|---|---|
| C1 | Design system: tokens (light/dark/AMOLED, optional cinematic), type scale, spacing, motion with reduced-motion; DESIGN_SYSTEM.md |
| C2 | Windows navigation regrouped (Home / Intelligence / Connect / Productivity / System), global search, favourites; UX_AUDIT.md first |
| C3 | Chat: streaming, tool cards, approval dialogs, attachments; voice-reactive visualisation tied to real states; compact assistant window |
| C4 | Remote desktop toolbar and dual-pane file manager on the real APIs |
| C5 | Android: Compose introduced screen by screen (Home, AI, Devices, Activity, Settings) keeping the services, wake word and voice |
| C6 | Onboarding (Windows and Android) per the brief, nothing sensitive enabled silently |

## D. Distribution

| # | Work | Notes |
|---|---|---|
| D1 | LICENSE, NOTICE, THIRD_PARTY_NOTICES, community files | **Owner** approves Apache-2.0 |
| D2 | Wake word on LiveKit's Apache-2.0 model only (no openWakeWord in the APK); MMS Tamil opt-in | licence blockers |
| D3 | Windows installer that sets up Python and its packages for the user (downloaded at install, not bundled: keeps GPL/CUDA parts out of our binaries), repair, clean uninstall | no manual Python |
| D4 | Android release build: versioning, signing keys outside the repo, AAB | **Owner** creates/keeps the signing key |
| D5 | Signed updates with SHA-256 for Windows and Android | |
| D6 | Sanitised public repository (fresh history) | **Owner** approves publication |
| D7 | Code signing for the Windows installer | **Owner**: certificate is paid; unsigned beta otherwise |

## E. Website

Started 2026-11-28: `website/` (Next.js 16 static export, Tailwind 4, MDX): home, features with honest states, download centre reading `website/data/releases.json` (empty until a real release), hardware advisor (measured vs not measured), docs, FAQ, privacy, security, changelog. Builds to `website/out/`; not hosted anywhere yet.


Next.js + TypeScript + Tailwind + MDX, static export (GitHub Pages / Cloudflare Pages free tier), download centre from
real GitHub Release metadata only, hardware compatibility tool, docs. **Owner**: hosting choice; no domain purchase
without approval.

## F. Public beta → G. Stable v1.0

Only after A–E, with the owner's approval for every publication. Acceptance: the 15 criteria in the launch brief,
checked on a fresh Windows machine and at least two Android manufacturers.
