# Implementation status (public launch)

Updated 2026-11-28, from the Phase 1 audit of branch `jarvis-connect-v1` and the same day's real-device session (Windows
PC with an RTX 4070 Laptop GPU (8 GB); an Android 16 phone). Statuses: Planned → Implemented → Unit tested → Integration tested →
Hardware verified → Release ready → Released. A mock or unit test never counts as hardware verification.

Older status files (`IMPLEMENTATION_STATUS.md` at the root, `docs/v2/IMPLEMENTATION_STATUS.md`,
`docs/connect/IMPLEMENTATION_STATUS.md`) keep their detailed evidence; where they disagree with this file, this file and
the 2026-11-28 notes win (contradictions listed at the end).

**Nothing is Release ready yet.** Blocking for any release: unsigned Windows installer; Android build is
`versionName "1.0"`/`versionCode 1` with no release signing; CI has never started on GitHub; four licence blockers
(see OPEN_SOURCE_READINESS.md).

## Intelligence

| Feature | Status | Evidence / gap |
|---|---|---|
| Fast brain: Ollama (qwen3.5:9b) | Hardware verified (dev PC: RTX 4070 Laptop GPU 8 GB, i9-14900HX, 32 GB RAM) | `jarvis_core/models.py`, `ollama_runtime.py` |
| llama.cpp local brain (optional) | Unit tested | not installed on the dev PC |
| Deep brain: Colibri | Integration tested on the dev PC (provider + real engine), off by default | `tests/test_colibri.py`; benchmarks in docs/product/BENCHMARKS.md: new prompts 1-6 min to first token, warm prefix 5-7 s, ~7 tok/s; quality vs Ollama not measured yet |
| Cloud brain: Claude, Groq, consent guard | Integration tested; used live | `models.py`, `ensure_cloud_allowed` |
| Reflex brain (no model: clock, fast commands) | Hardware verified | `assistant.clock_answer`, `router.py` |
| Routing | Integration tested | `tests/test_routing_eval.py` (37 cases) |
| Tools (~81) behind the permission broker | Hardware verified (partly) | some rows in `CAPABILITIES.md` still unit only |
| Memory (FTS5; embeddings optional) | Unit tested | no embedding model pulled |
| MCP client | Unit tested | fake server only |
| Skills | Unit tested | |
| Autonomous tasks, retries | Hardware verified (dev PC) | `tasks.py`, `claude_retry.py` |
| Voice: English | Hardware verified | Whisper turbo + Kokoro on the GPU |
| Voice: Tamil | Implemented; live accuracy unconfirmed | Tamil recognition falls to CPU (~4 s) when the GPU is busy |
| Desktop Live call + spoken approvals | Hardware verified 2026-11-28 | `f8f5d60`, `6037a47` (works without voice lock: owner's choice) |
| Phone wake word ("Hey Jarvis") | Hardware verified 2026-11-28 | `b57db76`, refresh fix `5bd0cfb` |
| Phone → PC address entered on the phone (public launch) | Hardware verified 2026-11-29 on the owner's phone (Android 16) | `562cf66`: the new build with the owner's built-in address opened signed in, no address asked, no re-pairing (live PC screen shown); This phone shows Paired and the PC address with Change (not tapped). A public build with no address (setup asks first) not yet run on a phone |
| Your own keys (public launch) | Hardware verified 2026-11-29: Settings > Your keys shows stored yes/no, never the key | `115a4f5`; set/replace/remove not yet exercised by hand (unit tested with Credential Manager stubbed) |
| Model manager / hardware-aware recommendations | Implemented: "Recommended for this PC" card (`55a8345`); Install button for recommended models only (`49a0ac3`) | Install tested against a simulated Ollama only; no real download run yet. Loading/switching models from the app: planned |
| Streaming chat responses | Hardware verified 2026-11-29 (dev PC, installed app): Jarvis Desktop typed chat streams; per-reply Stop, Retry | `25c8e62`, `3ccf2fd`. Live: Claude via the local proxy, first words 1.3-1.8 s, whole reply 2.2 s, streamed text equals the final reply; in the installed app the bubble grew 11 → 165 → 360 characters with Stop shown, then became the final message. Local 9B (engine-level): 0.14 s vs 1.6 s. Groq and Colibri replies arrive whole; Stop doesn't cut a Claude reply short. Voice and phone replies unchanged |

## Jarvis Connect

| Milestone | Status | Gap |
|---|---|---|
| C1 Device registry, per-device grants | Hardware verified | grant on/off against the phone not re-checked |
| C2 Pairing, identity, LAN, presence | Hardware verified: presence, pinned key | LAN path, QR and 6-digit code not verified (home Wi-Fi must be Private) |
| C3 Remote desktop (H.264) | Hardware verified (~13 fps, ~55 ms decode at 1080p on the phone) | lock/unlock, UAC, resolution change, sleep, 2nd monitor untested; glass-to-glass latency unmeasured |
| Phone → PC trackpad mode, drag | Implemented, unit tested (pad, click buttons, Drag switch, scroll strip; held button auto-release) | redesigned 2026-11-28 after the owner found the first version hard to use; not yet confirmed on the phone |
| C4 Privacy Mode | Hardware verified (from the phone, Virtual Display Driver) | Jarvis Desktop switch added 2026-11-28: integration tested (faked display layer), rendered on the PC, never pressed on real hardware; multi-monitor + audio mute untested |
| C5 Files and transfers | Hardware verified: upload, delete, download | share sheet integration tested only |
| C6 Notifications on the PC | Hardware verified (incl. dismiss) | |
| C7 Clipboard | Integration tested; PC side checked live 2026-11-29 (a PC copy was sent "to phone" within seconds, not held back) | arrival on the phone and phone → PC not confirmed (wireless debugging dropped; owner not at the phone) |
| C8 Phone screen on the PC | Hardware verified (after `0e84cb1`, `5bd0cfb`) | minor lag reported |
| C9 Continuity | Hardware verified: link, text, ring, stop ring, phone→PC media; PC→phone media 2026-11-29 (YouTube Music: play, next, pause, previous each reached the phone in about 1.2 s, read from Android's own media state) | file send, battery alert not verified |
| C10 Calls and replies | Integration tested | phone not verified |
| C11 Keyboard/mouse sharing | Planned | |
| C12 Screen extension | Planned | needs a tablet |
| C13 Cross-device audio | Planned | virtual audio driver decision |
| C14 Phone as webcam/mic | Planned | virtual camera/audio driver decision |
| C15 AI tools for Connect | Planned | no Connect capability is an agent tool yet |
| C16 Connect UI | Implemented (partly) | desktop views (tabs, Privacy Mode, Models, deep brain) exist; Android: native This phone screen hardware verified 2026-11-29; remote toolbar not |
| C17 Release work | Planned | |

## Apps, distribution, website

| Area | Status | Gap |
|---|---|---|
| Windows app (Tauri 2 + React, 15 views) | Hardware verified (dev PC) | unsigned; premium redesign planned (milestone C) |
| Android app (Kotlin, WebView UI + native services) | Hardware verified (one device) | Compose introduced: This phone (switches, permissions) and Set up this phone run on the owner's phone (2026-11-29); the main screens are still the WebView page (tabs fixed, switches, readable buttons, same day); one manufacturer tested |
| Onboarding | Implemented (desktop); Android permission guide hardware verified (2026-11-29) | no model download step; Android guide isn't yet shown automatically on first run |
| Installer | Desktop: implemented (unsigned NSIS, per-user). Server (D3): `scripts/install.ps1` + `scripts/stage_payload.py` + `requirements/core.txt`, integration tested 2026-11-29 in temp folders on the dev PC | Tested: a staged payload (allowlist; no stored-PIN unlock or power-on sign-in) installs into a fresh folder with an existing Python 3.11 in 6.3 min (exact lock versions, `--no-deps`); the installed copy imports all 88 modules and answers health/status/models after a desktop sign-in; a second run updates in 2 s; it refuses a folder with a setup it didn't make and an unstaged source. Python download (owner's choice 2026-11-29: the installer fetches it): nuget.org's python 3.11.9 package, SHA-256 pinned after checking its python.exe is validly signed by the Python Software Foundation, and that signature is checked again on every install; a fresh install with -DownloadPython downloaded it, built the venv on it and passed scripts/check_install.py (sign-in, screens). Not done: the sign-in task and a real start (not run on the dev PC: port 8765 and the live install), the NVIDIA GPU tier, Ollama. Voice tier (`-Speech`, 2026-11-29): `requirements/speech.txt` (17 lock pins, onnxruntime-gpu, 693 MB on disk) + `requirements/speech-models.json` (7 models, 505 MB, official URLs whose sizes match, SHA-256 pinned); tested in the temp install with the models copied through `-ModelSource`: Jarvis's own code spoke a sentence and Whisper heard it back exactly; the voice-lock model loads; a model with one byte changed is refused and nothing is replaced; a re-run repairs only what's missing. Runs on the CPU without the NVIDIA libraries (onnxruntime logs that it can't find them). Desktop's setup screen offers it as "Also set up voice" (off by default; the page can only add the literal -Speech flag). The real downloads haven't run (URLs checked by headers only). GPU tier (`-GpuSpeech`, with `-Speech`; refused without an NVIDIA driver): `requirements/gpu-speech.txt` (5 NVIDIA pins, 2.2 GB); in the temp install Kokoro ran on CUDA and Whisper transcribed on the GPU in 0.33 s; a later run beside the live Jarvis hit a cuDNN error and fell back to the CPU (still spoke), likely GPU memory. `scripts/check_install.py` (written by Codex, reviewed) checks an installed copy (imports, sign-in, screens, speech round trip, voice lock): passed on the temp install. `.github/workflows/install.yml` runs stage → install -Speech → check → install again on a clean runner, which would exercise the real downloads; it can't run until GitHub Actions starts for the account (billing). Ollama (`-Ollama`): the official installer (about 1.95 GB, ollama.com → Ollama's GitHub release) runs only if its Authenticode signature is valid and from Ollama Inc. (`scripts/check-signature.ps1`; checked against the signer of the owner's installed ollama.exe; a copy with one byte flipped, an unsigned file and a wrong publisher are refused). Skipped when Ollama is installed (tested here; untouched). The download and silent install haven't run (would overwrite the owner's Ollama). Desktop's setup screen: "Use the NVIDIA graphics card for voice" (written by Codex, reviewed), only on PCs with an NVIDIA driver and only with voice; "Also install Ollama" (written by Codex, reviewed): not shown when Ollama is already installed (its per-user folder or PATH); Rust adds -Ollama only then. Desktop's "Set up Jarvis" screen: the installer bundles the staged server files (0 owner values found in them), the setup commands work in the installed app on the dev PC (`setup_state` finds the bundled installer and the hand-made setup; `run_setup` refuses there before doing anything); the setup run itself only on a PC without Jarvis (unverified). Fresh-machine install unverified. Review 2026-11-29 (Codex, findings checked one by one): fixed: a failed first run is resumed (install.started marker), the update swap keeps the old code until the new one is in place and recovers an interrupted swap, the bundled Python is signature-checked on reuse, literal paths, a first install refuses while another Jarvis answers on 8765, the signature check reads the decoded subject one attribute per line, payload: NUL-separated file list and no symlinks, the install check imports from its own folder, release data: encoded tags, date order, atomic write, privacy scan: non-ASCII values, shipped file names and nested archives (only the shipped part of a name: the build machine's folders would otherwise always match), setup.rs: run lock before the state read, lossy progress lines; uninstall now also removes Jarvis-Server. Tested: resume, refusal, port guard, swap recovery, tampered python.exe refused. Not fixed (low): one task name per user, two installers at once (Desktop prevents it), a Windows PowerShell 5.1 CI run |
| Updates | Unit tested (git fast-forward for the server) | no signed app updater (Windows or Android) |
| Website | Deployed 2026-11-29 on Vercel: https://jarvis-sable-eight-33.vercel.app (project rashiq-webdev/jarvis, deployed from the CLI; Git auto-deploys disconnected on purpose: the repository is still private) | Download page reads `website/data/releases.json`, now written only by `scripts/release_metadata.py` from a published GitHub Release (attached installers at their real URLs, GitHub's own SHA-256 digest per file, drafts refused; checked 2026-11-29 that GitHub returns digests). Empty until a release is published. `website/vercel.json` builds the static export; checked live: 7 pages 200, security headers (HSTS, nosniff, DENY, referrer, permissions) present, download page shows "No public build yet" |
| CI | Implemented, never ran | GitHub Actions `startup_failure` with 0 jobs on every run (account side, owner to check billing) |
| Public repository | Export ready, not published | `scripts/export_public_repo.py`: a fresh-history export (443 files, 0 owner values, 517 tests OK) built locally 2026-11-29; publishing needs the owner's approval (OPEN_SOURCE_READINESS.md) |

## Open defects and limits carried over

- A stop does not end `claude --bg`, Codex or Chrome (v2 2.6).
- M14 fixed 2026-11-29 (owner's choice: pipe): Jarvis's browser runs through Playwright over a pipe, owned by one server thread; no DevTools port (checked live: `--remote-debugging-pipe`, no port flag, no listening TCP port; open/read/tabs and YouTube play → status → pause all worked). Hardware verified on the live server the same day with the owner's profile: "Play lofi hip hop on YouTube" then "Pause the YouTube video" as two requests (paused at 0:16); Jarvis's Chrome ran with the pipe flag, no port flag and no listening TCP port; port 9333 closed. It now closes when the Jarvis server stops; a browser left from the old design is closed on first use (only Chrome with Jarvis's own profile).
- Open security items: L6–L7 (the owner-only unlock helper, not in the public build) (docs/v2/SECURITY_AUDIT.md). L2 fixed 2026-11-29 (written by Codex, reviewed): the session cookie is Secure when the request came through the HTTPS proxy (Tailscale's forwarding headers) or over https, never because of x-forwarded-proto alone; uvicorn runs with proxy_headers off, so the scheme can't be rewritten. L3 fixed 2026-11-29: the HUD/phone page's script is served from /hud.js (voice_call.html stays one file) and the policy is `script-src 'self'`; checked in Chrome under the real policy, signed out and signed in (all tabs): no violations, no page errors. Hardware verified after the deploy the same day on the owner's phone (the app's web view, reloaded): script from /hud.js, no CSP violations, no script errors, no failed requests; each of the five tabs shows its own sections. L9 fixed 2026-11-29: long-polls wait on their own threads (a separate limiter of 32), so they can't take the shared pool's threads; the test was checked to fail the old way. L5 fixed 2026-11-29: text for Claude Code never goes through cmd.exe (a claude.cmd shim runs its node script directly, or the native claude.exe; otherwise refused). L10 fixed 2026-11-29: copying a PC file to the phone (`android_push_file`) is asked first, or a standing "android_files" grant. M14's second half (private addresses in Jarvis's browser) was already covered: they need approval.
- Flaky test: `test_connect_notifications ... dismiss_reaches_the_phone_quickly` errored once in a full run on a busy PC (a timer thread races a long-poll); it passed alone and in the next full run.
- "Open on PC": names are now looked up first (localtest.me-style names refused); DNS rebinding between that lookup and the browser's remains (docs/connect/SECURITY_REVIEW.md).
- Web search rate-limited; the 9B model's tool choice varies between runs.

## Contradictions found in older docs

Corrected 2026-11-29: docs/v2 row 6.6 (the app is installed, with voice-lock enrolment and Live call); the root status file's note on spoken approvals; docs/connect C9/C10 "not deployed" (both deployed 2026-11-28); the Connect security review's Privacy Mode hotkey (there is none: Win+P and sign-in restore the screens); the feature-parity matrix is marked as a 2026-11-27 snapshot. C16 "Pending" stays: partly built.
