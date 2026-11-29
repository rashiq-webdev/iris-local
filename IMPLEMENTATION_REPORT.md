# Implementation report — 2026-11-22

## System

Windows 11 Home 10.0.26200 · Intel i9-14900HX (32 logical) · 31.7 GB RAM · NVIDIA RTX 4070 Laptop GPU,
8,188 MiB VRAM, driver 616.56 · Python 3.11 venv `%LOCALAPPDATA%\OpenJarvisLocal\venv` · OpenJarvis 1.0.4 (PyPI) ·
Ollama on dedicated listener 127.0.0.1:11436 · model qwen3.5:9b Q4_K_M · ADB server port 5038 ·
OpenJarvis reference config: `config/config.example.toml` (the global `~/.openjarvis/config.toml` is not modified).

## What changed

Created: `jarvis_core/` (state, tooling, broker, runtime, tools_system, tools_desktop, tools_files,
tools_terminal, tools_android, tools_calls, tools_misc), `voice_call_server.py`, `voice_call.html`, `notify.py`,
`settings.py`, `scripts/remote-call.ps1`, `scripts/jarvis-settings.ps1`, `tests/test_core.py`,
`tests/e2e_natural_language.py`, AGENTS.md, ARCHITECTURE.md, SECURITY.md, CAPABILITIES.md,
IMPLEMENTATION_PLAN.md, IMPLEMENTATION_STATUS.md, this report.
Rewritten: `assistant.py`, `dashboard.py`, `reminders.py` (backward compatible schema migration),
`scripts/setup.ps1`, `scripts/verify.ps1`, README.md. Extended: `monitor_claude.py` (toasts, watches, history).
Backup of the previous source: `%LOCALAPPDATA%\OpenJarvisLocal\backups\local-jarvis-20261122-134053`.
Dependencies added to the venv: psutil, pywinauto, pywin32, comtypes, pypdf, python-docx, openpyxl, python-pptx,
XlsxWriter, ddgs.

## Tests (run on this PC)

| Suite | Result |
|---|---|
| Unit tests (`verify.ps1`) | 53 / 53 passed |
| Approved consequential actions through the agent (dashboard channel, recording confirmer) | Overwrite (backup kept), Recycle Bin and screen capture all ran; confirmer saw real paths/sizes |
| Windows speech self-tests (dictation, wake phrase, mic probe) | PASS |
| `remote-call.ps1 Start` / `Stop` under pythonw | PASS |
| Live local tool call (Claude status via orchestrator) | PASS |
| End-to-end natural language (real tool execution required) | Runs: 17/17, 17/17, 15/17 (model skipped the dry-run tool; search rate-limited), then after fixes 17/17 |
| Dashboard + tray smoke | PASS |
| Desktop: open file in Notepad → type → read back → Ctrl+S → content on disk | PASS (1 of 2 runs had not saved when checked) |
| Phone voice turn: synthesized speech → Whisper → Jarvis → WAV reply | PASS, 6.4 s; Tamil TTS PASS |
| Voice-call auth: no session 401, wrong PIN 403, short audio 400, Stop → paused | PASS |
| Windows toast notification | PASS (delivered) |
| Android dry runs (`Mom` sample, `+919876543210`) | PASS, no intent sent; phone not connected |
| Internet call without approval (JSON channel) | Denied as designed |
| Claude live check | 2026-11-22 14:13 IST, All Systems Operational |

GPU benchmark (warm): 40.8 tokens/s generation, 77 tokens/s prompt eval (short prompt), 5.6 GB VRAM,
100% GPU at 4,096 context. Typical request latency: 2–5 s single tool, 10–12 s for a 3–4 step desktop task.

## Fixed after an internal security review

- Jarvis's own program folder, venv and PowerShell profile folders could be renamed or replaced with routine
  file tools; they are now refused for every write-type operation.
- `open_path` could launch `.py` files (associated with Python here); it now opens only document and media types,
  and files can no longer be renamed/copied into executable types.
- Routine dev commands could execute code (`uv run`, test runners after a routine file write, git hooks,
  `--upload-pack`) or expose a server (`python -m http.server`); these now need approval or the `dev_execute`
  grant, or are consequential.
- Watches could re-fire every minute because notification wrote history inside an open transaction; notification
  now happens after commit (regression test added).
- The call PIN was written to the audit log; it is now redacted.
- The voice-call server could crash under `pythonw.exe` and lost its model if the dashboard closed; both fixed.

## Left on this PC by testing

Calculator windows, an example.com browser tab, a PowerShell window opened during the first end-to-end run
(before the shell-app restriction), `workspace\jarvis-typing-test.txt`, `workspace\approval-test.txt` (and its
backup in `file-backups`), a test file in the Recycle Bin, and a generated call PIN in `settings.json`. A
dedicated Ollama listener was started from this build session; it stops when the session ends; the dashboard
starts its own.

## Cost

No paid LLM, voice, vision, memory or embedding APIs; no subscription; no dependency on Codex or Claude Code at
runtime. Network use: the public Claude status API, DuckDuckGo search when you ask for web results, webpages you
request, and Tailscale only if you enable remote calls (free tier; connectivity only, no AI).

## Blocked or not done

- Background monitor: now running and registered for login as `OpenJarvis-BackgroundMonitor` (current user).
  An older elevated task `OpenJarvis-ClaudeStatusMonitor` could not be removed without Administrator rights;
  delete it from an elevated prompt with `schtasks /delete /tn OpenJarvis-ClaudeStatusMonitor /f` if you like.
- Tailscale not installed; remote calls verified locally only, and the `tailscale serve` command in
  `remote-call.ps1` is unverified until it is installed.
- Two-way voice with Jarvis is built (you speak, Jarvis answers aloud). Jarvis *calling you* or speaking alerts
  to your phone is not built; alerts are Windows notifications on the PC.
- Phone disconnected: live Android control and WhatsApp call taps untested on the device.
- Live microphone accuracy (English, Tamil, wake word) still needs your session.
- Not implemented: Playwright browser profile and form filling, skill manager, folder/download watches,
  resumable task checkpoints, React dashboard, openWakeWord/Piper.
- The 9B model sometimes reports success too eagerly; the Evidence line under each answer shows which tools
  actually ran.
