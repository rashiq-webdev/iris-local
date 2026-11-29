# Local Jarvis — repository audit (Phase 1)

Audited 2026-11-26 on branch `jarvis-v2` (from `main` @ `f29642d`). Read-only: no code was changed for this audit.

**Evidence labels**
- **[V]** verified: read in the code at the cited `file:line`.
- **[O]** observed: checked on the running machine (ACLs, settings, processes, test runs).
- **[A]** assumption: inferred, or depends on platform/model behaviour not tested here.

Line numbers refer to `f29642d` and will drift.

Security findings are only summarized here. The full list is in [SECURITY_AUDIT.md](SECURITY_AUDIT.md), and test numbers are in [BASELINE_TEST_REPORT.md](BASELINE_TEST_REPORT.md).

## 1. What the product is today

A single-user, Windows-first personal assistant. Roughly 23,600 lines of tracked Python, Kotlin, HTML and PowerShell, in these parts:

| Part | Main files | Size | Role |
|---|---|---|---|
| Agent core | `assistant.py`, `jarvis_core/runtime.py`, `broker.py`, `tooling.py`, `tools_*.py` | ~5,000 | Request → brain choice (local Ollama / optional Claude) → OpenJarvis agent loop → permission broker → about 100 `ToolDef` tools |
| Voice / phone server | `voice_call_server.py`, `voice_call.html`, `static/` | 1,939 + 1,807 | Starlette app on `127.0.0.1:8765`, served tailnet-only by `tailscale serve`. Holds the HUD, voice turns, approvals, live screen, remote input, Claude/Codex relays, phone APIs |
| Speech | `jarvis_core/speech.py`, `wakeword.py`, `voiceprint.py`, `local_speech.py` | ~940 | Whisper (GPU), Kokoro (GPU), MMS Tamil (CPU), optional Gemini TTS, openWakeWord, CAM++ voice lock |
| Desktop UI | `dashboard.py` (pywebview HUD + tray + hotkey), `dashboard_classic.py` (Tk) | 243 + 674 | Two overlapping dashboards |
| Multi-account | `jarvis_core/sessions.py`, `session_agent.py` | 502 | Helper in each Windows account through a long-poll RPC; code copied to `%ProgramData%\JarvisShared` |
| Unlock / sign-in | `unlock_agent.py`, `scripts/setup-unlock.ps1` | 829 + ~110 | SYSTEM task: HMAC-signed unlock/switch requests, DPAPI-stored PIN, optional sign-in at power-on |
| Coding-agent bridge | `claude_code_hook.py`, `jarvis_core/agent_prompts.py`, `claude_retry.py`, `codex_status.py` | ~1,260 | Claude Code / Codex hooks, phone approvals, answering prompts by on-screen typing, auto-retry after API errors |
| Scheduler / memory | `reminders.py`, `notify.py`, `personal_memory.py`, `jarvis_core/conversation.py` | ~550 | SQLite reminders/watches/history, preferences, last-12-turn conversation JSON |
| Android app | `android/app/src/main/java/com/jarvis/local/*.kt`, `cpp/` | ~3,400 | Foreground mic service, on-phone wake word (3 ONNX models), Qwen3-1.7B via llama.cpp JNI, cloud phone brain, accessibility control, overlay card, WebView host |
| Tests | `tests/test_core.py`, `test_skills.py`, `test_development_and_permissions.py`, `e2e_natural_language.py`, `agent_eval.py` | ~3,200 | 158 unit tests, 16+stop E2E cases, 16 live agent tasks |

## 2. Strengths worth keeping

- **Per-action approvals.** [V] The permission broker binds each approval to the exact tool arguments. It covers 4 risk tiers × 3 modes × channels, and approvals are single-use (`broker.py:53-111`, `tooling.py:111`).
- **Tools cannot change Jarvis's own controls.** [V] No tool can change settings, mode or pause (grep: no `save_settings`/`set_mode`/`state.pause` in `tools_*`).
- **Privacy guard for the cloud brain.** [V] Private requests stay local, the cloud gets only cloud-safe tools, and there is no silent rerouting between brains (`runtime.py:63-114`). Covered by 9 tests.
- **Secrets and stored credentials.** [V] Keys live in Windows Credential Manager. Web sessions and device keys are stored as SHA-256 hashes only and compared in constant time.
- **File and zip safety.** [V] File tools refuse UNC paths, alternate data streams, `..`, junctions and symlinks. Zip extraction is guarded against slip and zip bombs.
- **Careful screen automation.** [V] It reads the screen back before and after each key and refuses to act when the PC is paused, locked, or another account is on screen.
- **Hardened unlock path.** [V] Requests are HMAC-signed with a nonce, valid for 30 s, single-use, with a wrong-PIN limit.
- **Test baseline.** [O] 158 unit tests pass and all external effects are mocked.

## 3. Architectural bottlenecks

| # | Finding | Evidence | Label |
|---|---|---|---|
| B1 | **God-file.** `voice_call_server.py` has about 15 responsibilities and 43 routes. All handlers are closures inside `build_app()`, so none can be tested or reused on its own | `voice_call_server.py:623-1775` | V |
| B2 | **Blocking work in async handlers.** `/live` (polled about every 0.5 s by phone and HUD) calls `claude_code_sessions()` synchronously; a cache miss can run `claude agents --json` with a 15 s timeout and stall every client. `authorized()` reads `settings.json` from disk on every request | `voice_call_server.py:629-630,760-798`; `tools_misc.py:48` | V |
| B3 | **Unguarded shared state.** Global mutable state (`LIVE`, `_metrics`, `CODEX`, `_keep_awake`, …) is written from 5 background threads and from handlers, and `LIVE["stage"]`/`["heard"]`/`["timing"]` are written without `_live_lock` | `voice_call_server.py:87-145,581-615,844,879,914` | V |
| B4 | **Cross-process lost updates.** Settings, conversation, the process registry and the hook status file are read-modify-write under a thread lock only. The server, settings CLI, both dashboards, child `assistant.py` processes and the hooks all write them | `state.py:106-109`; `conversation.py:52-55`; `tools_terminal.py:181`; `claude_code_hook.py:95-110` | V |
| B5 | **Global cancel flag.** Turn cancellation is one process-wide `Event`, cleared at the start of each turn. A tool that is already running is not interrupted (`tooling.execute` checks only `paused`), and other processes are never cancelled | `state.py:63-75`; `tooling.py:109-112` | V |
| B6 | **Screen lock covers only part of the on-screen typing.** `SCREEN_LOCK` covers 3 of the code paths that type on screen, but not `claude_app_type`, the desktop `type_text`/`screen_act`, or phone remote input. The 5 s auto-retry loop can therefore type while the agent or the user is typing | `agent_prompts.py:33`; `tools_misc.py:340-388`; `tools_desktop.py:343-559`; `remote_screen.do_input` | V |
| B7 | **Same terminal-typing flow written three times.** "Find the Claude tab → focus → read the terminal → type → Enter" is implemented three times, each with different checks | `tools_misc.py:279-321`; `claude_retry.py:122-180`; `agent_prompts.py:360+` | V |
| B8 | **Two dashboards and three Ollama owners.** Both dashboards register the same hotkey id `0x4A41`, create tray icons and own an Ollama `managed_server()`, and the voice server also restarts Ollama | `dashboard.py:34,230`; `dashboard_classic.py:42,670`; `voice_call_server.py:356-371` | V |
| B9 | **No GPU memory coordination.** On the 8 GB GPU, qwen3.5:9b (about 5.6 GB), Whisper turbo, Tamil Whisper and Kokoro all load lazily. Nothing budgets VRAM; `preload_speech` loads all speech models at start. Whether qwen spills partly to the CPU under that load is not measured | `speech.py:133,143,182,300`; `voice_call_server.py:566` | V/A |
| B10 | **Duplicated constants.** The local model allowlist is in 4 places and the Ollama endpoint in 3. Cloud model ids and aliases appear in 4 places, and the IST time zone in 5 | `runtime.py:15-16,23`; `tools_misc.py:24-25`; `benchmark_ollama.py:19`; `scripts/model.ps1:4`; `settings.py:25,71-84` | V |
| B11 | **Per-request overhead.** Each model turn makes a GET `/api/tags` call, Credential Manager is read several times per request, all tool modules are rebuilt per request, and skills are re-parsed from disk | `runtime.py:73-101,395,501,521` | V |
| B12 | **Phone service is one class.** `JarvisService.kt` (1,272 lines) mixes audio capture, wake decisions, conversation, PC networking, wake training, approvals, playback and lifecycle. Its threads are plain `thread {}` calls with Atomic flags, there is no structured cancellation, and `onDestroy` doesn't release TTS, the overlay or the native model | `JarvisService.kt:65,147-852,603-615` | V |
| B13 | **Hidden legacy wake path on the phone.** With `PHONE_FIRST = true`, the old PC-assisted wake path (`:770-845`, `send`, `checkWake`, `preview`) runs only if the ONNX models fail to load. They are gitignored and no script fetches them, so a fresh clone silently uses the old path | `JarvisService.kt:65,653-656,732`; `.gitignore:17-21` | V code / A runtime |

## 4. Persistence

- **JSON files.** [V] Written atomically (temp file + replace) for settings, conversation, web sessions, devices, voiceprint, prompts, processes, browser state, push subscriptions and retry records. None has a schema version, and renamed keys are lost silently (`state.py:98`).
- **Non-atomic files.** [V] `audit.jsonl` (append, rotated at 1 MB from several processes), `voice-debug/*`, wake training files, `wake-personal.json`, and the Codex `hooks.json` (edited in place).
- **SQLite.** [V] `reminders.sqlite3` (3 tables) and `preferences.sqlite3` (1 table). Migrations are ad-hoc `ALTER TABLE ADD COLUMN` statements, there is no `user_version`, and WAL is not enabled (`reminders.py:34-38`).

## 5. Model management

- **Local model.** [V] A static allowlist of `qwen3.5:9b` and `qwen3.5:4b`. There is no automatic fallback to the 4b model and no hardware detection.
- **Ollama settings.** [V] `NUM_PARALLEL=1`, `MAX_LOADED_MODELS=1`, `KEEP_ALIVE=5m`, flash attention and a q8_0 KV cache (`ollama_runtime.py:19-25`). The eco/balanced/performance profiles set `num_ctx` 4096/4096/8192 per request (`runtime.py:266-267,401`). [A] Changing `num_ctx` reloads the model.
- **Brain choice.** [V] Made per request by regex routing plus the privacy guard. With `cloud_scope: all`, every request goes to Claude [O: this is the user's current setting]. Cloud errors never fall back to the local model.
- **Phone models.** [V] The phone runs Qwen3-1.7B Q4_0 (llama.cpp JNI, grammar-constrained JSON) and three wake-word ONNX models. CMake hard-codes `armv8.6-a+dotprod+i8mm`, so phones without i8mm will crash in the native library [A].

## 6. Dependencies and build

- **No dependency manifest.** [V] There is no `requirements*.txt`, `pyproject.toml` or lockfile. `scripts/setup.ps1:12-16` is the only install list, and it pins only some packages.
- **Imported but not installed by setup.** [V] anthropic, pywebview, pywebpush, py_vapid, cryptography, playwright, sherpa_onnx, openwakeword, onnxruntime-gpu, scipy, sklearn, numpy, httpx, starlette, uvicorn, anyio. [A] Some of these arrive through `openjarvis[server]`.
- **Recorded environment.** [O] The working environment (132 packages) is recorded in the baseline `pip-freeze.txt`.
- **Android manual prerequisites.** [V] llama.cpp v1.0.0 at `~/sdk/llama.cpp-v1.0.0`, NDK 27.2, CMake 3.22.1, JDK 17, and the 4 gitignored wake models.
- **No CI.** [V] There is no CI configuration.
- **Personal values committed.** [V] The tailnet hostname is committed in `android/app/build.gradle.kts:18`, and user-specific absolute paths in `backup/claude-code/settings.jarvis-part.json`.

## 7. Incomplete, dead or orphaned

- **Modules used only by tests.** [V] `development.py`, `permissions.py`, `windows_apps.py` and `workspace_files.py` are imported only by tests.
- **Unused routes and actions.** [V] `/hangup` is a no-op with no authorization and no caller. The `/control` actions `brain_cloud`, `brain_claude` and `brain_local` have no callers.
- **Unreferenced files.** [V] `scripts/capture-screen.ps1` is never referenced, and `config/config.example.toml` (`max_turns = 5`) is unused.
- **`setup-boot-start.ps1`.** [V] Not documented and not installed. [O] It isn't registered on this PC.
- **Shared runtime not provisioned.** [V] `C:\ProgramData\JarvisShared\python` is used but no script in the repo creates it.
- **Two skill systems.** [V] `skills/` holds executable scripts and `jarvis_skills/` holds prompt skills, with different loaders.

## 8. Documentation inconsistencies

| Document says | Code says | Evidence |
|---|---|---|
| Agent runs max 8 turns (ARCHITECTURE, STATUS row 20) | `MAX_TURNS = 12` + up to 2 auto-continuations | `runtime.py:269`, `assistant.py:166` |
| `dashboard.py` is a Tk dashboard with 5 tabs | It is a pywebview HUD; the tabs are in `dashboard_classic.py` | `dashboard.py:73` |
| 81 tools | ~111 `ToolDef(` lines | grep |
| 53 / 98 unit tests (README / STATUS) | 158 | baseline |
| Wake word uses the Windows grammar; alerts are PC toasts only (STATUS 15, 15b) | Phone openWakeWord + LiveKit check; Web Push + app feed | `wakeword.py`, `jarvis_push.py`, `LiveKitWake.kt` |
| "Jarvis cannot type into terminal windows" | It types into the Claude app's terminal tab (retry, answers, messages) | `tools_misc.py:279-317`, `claude_retry.py:122-173` |
| `voice_call_server.py` docstring: "fully local AI" | Relays to Claude, hands out the Google key, can use Gemini TTS | `voice_call_server.py:1,1420,1524`; `speech.py:524` |
| README: the PC checks the wake word; the phone talks only to the PC | The phone decides the wake word, and calls Gemini/Anthropic/HuggingFace directly | `JarvisService.kt:65`; `PhoneBrain.kt:101-111,179` |
| README line 90 path | Corrupted with control characters (`app<BS>uild…<BEL>pk`) | `README.md:90` |
| AGENTS.md: venv has onnxruntime-gpu 1.23.2 | True on this PC [O], but setup.ps1 doesn't install it | `scripts/setup.ps1` |
| STATUS last updated 2026-11-22 | No rows for cloud brain, Android app, unlock, helpers, Codex, auto-retry, live view | `IMPLEMENTATION_STATUS.md` |

## 9. Test gaps

1. **Android.** There are no Kotlin tests at all. Easy pure-logic targets: `PcRouting`, `PersonalWake`, the `LocalModel` JSON parse, `PhoneActions` contact matching and the `91` prefix, and `PhoneBrain.RISKY`.
2. **Wake state machine.** No replay harness feeds recorded PCM to the wake decision, which has hand-tuned thresholds.
3. **Phone-facing routes without tests.** `/turn`, `/turn/preview`, `/turn/audio`, `/wake/*`, `/app/events` and `/control cancel`.
4. **Web pages.** `voice_call.html`, `sw.js` and `offline.html` have no JS tests or lint. The CSP needs `'unsafe-inline'` because the HUD script is inline.
5. **Security regressions.** None for the shared-folder ACLs, the helper session spoofing, the approval-file forgery, or the WebView bridge origin (see SECURITY_AUDIT).
6. **Live suites.** E2E and agent_eval are manual-only. Case 16 conflicts with the approval rule; case 13 depends on an external rate limit.
