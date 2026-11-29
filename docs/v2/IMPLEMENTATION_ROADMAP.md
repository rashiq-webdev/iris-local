# Jarvis 2.0 — implementation roadmap

Branch: `jarvis-v2`. Every milestone is a series of small commits, and each commit keeps the
[baseline](BASELINE_TEST_REPORT.md) green:

- 158 unit tests or more pass
- the live tool call works
- the Android build succeeds
- E2E passes at least 15 of 17, with cases 13 and 16 explained

A milestone is **Done** only when its acceptance checks pass and the evidence (a test name, command output or measurement) is recorded in [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md).

Rules carried from the brief:
- preserve features and user data;
- never weaken approvals or the emergency stop;
- never silently enable cloud;
- remove old code only after its replacement is verified;
- report blockers and anything untested.

## Phase 1 — Audit and baseline ✅
| ID | Milestone | Acceptance |
|---|---|---|
| 1.1 | Baseline test report | `docs/v2/BASELINE_TEST_REPORT.md` with raw logs ✔ |
| 1.2 | Repository, security and architecture audits | The five `docs/v2` files, every finding labelled V/O/A ✔ |

## Phase 2 — Security and reliability (Jarvis Core, part 1)
Order follows the security audit's priority list.

| ID | Milestone | Acceptance criteria |
|---|---|---|
| 2.1 | **Shared-folder lockdown (H1, H3)** | `JarvisShared` and its `app`/`python` folders are writable only by Admins/SYSTEM; approvals live in a per-account folder with a per-account ACL; decision files are HMAC-signed; unlock setup copies its runtime only after checking hashes. Tests: an unsigned or forged decision is ignored; ACL check script. Needs the owner's UAC once. |
| 2.2 | **Helper authentication (H2)** | Per-account helper secret; the server checks that the polling process's Windows session matches the claimed session; helper risk answers are never below `consequential` (or assessment moves to the server). Tests: spoofed session refused; a helper's `read` risk answer cannot skip approval. |
| 2.3 | **Privacy-label fix (M19)** | A stored conversation turn carries the brain that produced its reply; mixed runs are labelled `local`. Test: cloud outer run + local retry is never in `context(cloud=True)`. |
| 2.4 | **Debug audio off by default (M12)** | `voice_debug` default `False`; rejected clips never saved; files older than 7 days removed. The owner's current setting is left as is and reported. Test. |
| 2.5 | **Audit redaction (M2, L11)** | Per-tool redaction map; `run_shell`, `type_text`, `write_file` and message tools are audited as hash plus length. Test: known secrets never appear in `audit.jsonl`. |
| 2.6 | **Pause and stop gate (M1, M8)** | Pause is checked before every privileged `/control` action, the relay and key routes; stop kills every Jarvis-started process tree; resuming after a PC-side stop needs the PC or an approved phone. Tests per route. |
| 2.7 | **Exact prompt binding (H5)** | The phone answer is checked against a hash of the full dialog text; 120 s expiry; any mismatch is refused. Tests with `--force` / changed-plan screens. |
| 2.8 | **Device registry (M3, M6, M20)** | Named devices with scopes, last-seen and per-device revoke; changing the PIN revokes all; device cap; login allowlist recommended at setup; Android stores the key in the Keystore and the WebView bridge is bound to the PC origin. Tests. |
| 2.9 | **Request-scoped cancellation (M9)** | Cancel tokens per request, checked by the broker and inside long tools; a stop interrupts a running shell command. Test. |
| 2.10 | **Untrusted-content handling (H4, M16)** | Tool output from untrusted sources is delimited and tainted; outbound URLs after tainted reads need approval unless the user gave them. Injection regression suite (≥10 pages). |
| 2.11 | **Cloud consent record (M10, M11)** | Per-provider consent with timestamp and scope; history sent only from consent onwards; TTS follows the privacy guard. Tests. |
| 2.12 | **Remaining medium/low items** | M4, M5, M13–M18, L1–L12, each with a test or a documented won't-fix. |
| 2.13 | **Standard-product sign-in (H6)** | Sign-in at power-on stays as an advanced opt-in with a warning in Settings; investigate a no-sign-in background service. The owner's current opt-in is kept. |

## Phase 3 — Modular foundation (Jarvis Core, part 2)
| ID | Milestone | Acceptance |
|---|---|---|
| 3.1 | `pyproject.toml` + lock (uv or pip-tools) reproducing the baseline venv | Fresh venv from the lock passes the baseline |
| 3.2 | `jarvis/storage`: one SQLite database with versioned migrations; settings and conversation moved there with a JSON fallback import | Cross-process write test (two processes, no lost update) |
| 3.3 | `jarvis/permissions`: one `authorize()` used by the broker *and* all direct HUD/phone routes (M7) | Every privileged route has a test proving it goes through `authorize()` |
| 3.4 | `jarvis/api/v1` (FastAPI, mounted in the existing app) + `/api/v1/events` WebSocket | `/live` clients keep working; new event stream test; `/live` no longer blocks the event loop (B2) |
| 3.5 | `jarvis/platform/windows/terminal_typing.py`: a single implementation and a single screen lock covering all typing paths (B6, B7) | The three callers use it; existing tests pass |
| 3.6 | `jarvis/models`: provider interface, Ollama adapter, the single Ollama owner (B8) | Both dashboards and the server use the Core-owned Ollama |
| 3.7 | Split `voice_call_server.py` route groups into modules (no behaviour change) | Same route table; all tests pass |
| 3.8 | Android: split `JarvisService` (per the audit) behind one coroutine scope; first Kotlin unit tests | APK builds; unit tests for routing, wake model, contact matching |

## Phase 4 — Task engine
| ID | Milestone | Acceptance |
|---|---|---|
| 4.1 | Tasks, steps and events schema; task runner with states, timeouts, retries and cancel tokens | Unit tests per state transition |
| 4.2 | Checkpoints and crash recovery (kill -9 the server mid-task) | Task resumes or is marked failed with a reason; never re-runs a non-idempotent step |
| 4.3 | Approval gates as task states; events to the HUD/phone | Phone approval resumes a waiting task |
| 4.4 | Hardware-aware resource scheduler (VRAM budget) | LLM and Whisper never load together beyond budget; measured VRAM log |
| 4.5 | Port auto-continue, Claude auto-retry and reminders to tasks | The old loops are removed after parity tests |

## Phase 5 — Model management
5.1 hardware probe + profiles · 5.2 deterministic router (clock, timers, apps, volume, status) with ≥30 test phrases · 5.3 optional llama.cpp provider · 5.4 cloud providers behind the consent record.
Acceptance: 9B stays 100% on the GPU with the voice models loaded (measured), and there are no OOM errors in a 1-hour soak test.

## Phase 6 — Jarvis Desktop (Tauri + React + TS)
6.1 app shell + onboarding against API v1 · 6.2 chat + voice · 6.3 live task center · 6.4 developer command center · 6.5 devices, models, memory, security dashboard, metrics, settings · 6.6 parity checklist with the HUD, then retire Tk.
Acceptance: keyboard-accessible, works at 360 px wide and up, GPU-light animations (no continuous WebGL when hidden).

## Phase 7 — Extensibility
7.1 versioned skill manifest (permissions, compatibility, install consent, uninstall) · 7.2 MCP client with per-server permissions · 7.3 local semantic memory and document retrieval with user deletion.

## Phase 8 — Production engineering
8.1 GitHub Actions: lint, unit tests, Android build (Windows runner) · 8.2 integration/E2E/agent-eval suites on demand · 8.3 security tests in CI · 8.4 structured logs + local diagnostics bundle (redacted) · 8.5 software/model license audit (Qwen, Whisper, Kokoro, LiveKit, openWakeWord, llama.cpp …) · 8.6 signed installer, updates with rollback, backup/restore, clean uninstall.

## Known blockers and decisions for the owner
- **UAC.** 2.1 and 2.2 need the owner to approve one UAC prompt at the PC; ACL changes on ProgramData require admin.
- **Sign-in at power-on (H6).** The brief says to drop PIN-based automatic sign-in from the standard product. It is the owner's chosen feature, so it stays as an advanced opt-in unless the owner decides otherwise.
- **Phone data.** The phone's cloud brain sends screen text to Gemini or Anthropic. A local-only phone mode with the on-phone Qwen model is already available; making it the default is the owner's call.
- **Tauri tooling.** The Desktop phase needs Rust and Node toolchains on the PC (Node is present; Rust is not yet checked).
