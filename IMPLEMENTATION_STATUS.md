# Implementation status

> **Current status (2026-11-28):** [docs/product/IMPLEMENTATION_STATUS.md](docs/product/IMPLEMENTATION_STATUS.md) (public-launch statuses, from the audit and the real-device session). Where this file disagrees, that one is right.
>
> **Superseded (2026-11-26):** current work and status are in [docs/v2/IMPLEMENTATION_STATUS.md](docs/v2/IMPLEMENTATION_STATUS.md)
> (Jarvis 2.0: audits, security milestones, roadmap). This file is the 1.x history and is no longer updated; several
> rows below are out of date (see docs/v2/REPOSITORY_AUDIT.md, section 8).

Last updated 2026-11-22. States: Pending · In Progress · Implemented · Tested · Blocked · Completed.
Resume work from the first non-Completed row. Run `.\scripts\verify.ps1 -EndToEnd` before and after changes.

| # | Phase | State | Notes / next step |
|---|---|---|---|
| 1 | Discovery and install | Completed | i9-14900HX, 31.7 GB RAM, RTX 4070 Laptop 8 GB (driver 616.56), Python 3.11 venv, OpenJarvis 1.0.4, Ollama, ADB, Git, Node. Missing: uv, scrcpy, FFmpeg, Tesseract, Tailscale (optional) |
| 2 | Local brain + GPU | Completed | qwen3.5:9b Q4_K_M, 100% GPU, 5.6 GB VRAM, ~41 tok/s; local-only engine; cold-load retry; JSON fallback for Ollama tool-parser 500s |
| 3 | Permissions + emergency stop | Tested | Broker + 3 modes + channels + grants + audit; stop via dashboard/tray/hotkey/CLI/voice/call |
| 4 | Skill/tool architecture | Implemented | Structured `ToolDef` tools through the OpenJarvis adapter; keyword routing (≤18 tools per request); `jarvis_skills/*/SKILL.md` instruction skills with triggers, tools and an exclusive flag |
| 5–6 | Claude status + monitor | Completed | Running; login start via task `OpenJarvis-BackgroundMonitor` (current user, Limited, logon trigger). Old elevated task `OpenJarvis-ClaudeStatusMonitor` remains, locked to Administrator; harmless (single-instance lock) |
| 7 | Android caller | Tested | Dry runs pass; samples blocked; phone not connected this session |
| 8 | Android device control | Implemented | Needs a connected phone to test live |
| 9 | Desktop control | Tested | Open/type/read/save/minimize/restore/close verified in Notepad |
| 10 | Screen vision | Implemented | Single-shot local analysis; no multi-step observe→act loop beyond what the agent chains |
| 11 | System management | Tested | Measured metrics PASS; media keys / lock not exercised |
| 12 | Files and documents | Tested | Unit tests for policy, zip safety, overwrite backup; live search |
| 13 | Browser and web | Implemented | Search, read, open; Playwright control of Jarvis's own Chrome profile (read, click, type, tabs, screenshots) with approval for risky clicks |
| 14 | Terminal | Tested (unit) | Policy and redaction tests; managed processes |
| 15 | Voice | Implemented | `jarvis_core/speech.py`: Whisper large-v3-turbo on the GPU (~0.5 s; CPU fallback), auto language limited to English/Tamil, hotwords; Kokoro bf_emma (English) and Meta MMS (Tamil, numbers spelled in Tamil, English words transliterated) voices; markdown/links stripped before speaking; old SAPI/eSpeak as fallback. Phone capture at native 16 kHz with pre-roll. Voice lock (CAM++ speaker embedding, enrolled from the call page; other voices ignored before transcription), noise/other-language filter, short spoken replies, instant clock answers, Gemini daily-quota memory with a second model. Voice-lock acceptance of the user's real voice is unverified until they enrol. Live mic quality is your acceptance check. Wake word still uses the Windows grammar |
| 15b | Internet calls + talk-to-Jarvis by phone | Tested | Tailscale 1.104.7 installed; `https://<your-pc>.<your-tailnet>.ts.net/` served tailnet-only (HTTPS cert valid, page 200, unauthenticated /turn 401). Voice-call server starts at login via task `OpenJarvis-VoiceCallServer` (current user, verified by launching through the task); phone-side call not yet confirmed by the user. Open question: should Jarvis also *start* calls or push spoken alerts to you? Today alerts are PC toasts only |
| 16 | Memory | Tested | Preferences only; no semantic/embedding memory |
| 17 | Scheduler | Tested | Repeating reminders, watches, toasts, history. No download/folder watches yet |
| 18 | Developer assistant | Implemented | Via dev tools + files; complex fixes limited by 9B model |
| 19 | Communication | Implemented | Drafts only, user sends |
| 20 | Autonomous execution | Implemented | OrchestratorAgent ≤8 turns, evidence line, denial reasons; no resumable task checkpoints |
| 21 | Dashboard | Tested | Tk dashboard with 5 tabs (smoke test PASS). React/Vite UI not built |
| 22 | Tray + startup | Tested | Startup task script unchanged (`startup.ps1`) |
| 23 | Skill manager | Implemented | 7 skills (coding, prompts, research, writing, skill-teacher, daily-briefing, email-summary); daily-briefing (2026-11-22) is exclusive, read-tier only, always local brain (date, PC health, today's reminders, Claude Code approvals + `jarvis_status`), unit-tested and run live; email-summary (2026-11-22) is exclusive, read-only Gmail inbox summary in Jarvis's browser (browser_open/read/click/navigate only; opens an email only when asked; sign-in left to the user; email text untrusted), always local brain, unit-tested (not yet run live against Gmail); `list_skills`; `learn_skill` asks Claude Code to write and test a new skill after approval |
| 24 | Scripts | Implemented | setup, verify, dashboard, jarvis, jarvis-settings, monitor, remote-call, model, startup. No separate start/stop/restart/uninstall scripts (README documents the manual steps) |
| 25 | Performance profiles | Implemented | eco/balanced/performance change context and answer length; not benchmarked per profile |
| 26 | Testing | In Progress | 98 unit tests, 17/17 e2e, dashboard smoke, approved overwrite/recycle/screen via agent, voice self-tests. Not run: browser automation tests, live mic accuracy, live phone, tailnet path |
| 27–28 | Docs + report | Completed | README, ARCHITECTURE, SECURITY, CAPABILITIES, IMPLEMENTATION_REPORT |

## Current configuration

- 2026-11-22: permission mode set to **advanced** at the user's request ("give Jarvis advanced access so it does
  the work itself"). Shell commands and opening Claude Code windows still need a tap on Approve showing the exact
  command; voice cannot approve (1.x; since 2026-11-28 a Jarvis Desktop Live call can answer an approval by voice, see docs/product); Jarvis cannot type into terminal windows or answer Claude Code's trust prompt.
  Switch back with `.\scripts\jarvis-settings.ps1 mode assistant` or Settings → Security.

## Known issues

- Fixed 2026-11-22: console tools started from windowless processes (call server, dashboard) opened flashing
  Windows Terminal windows (nvidia-smi every 4 s). Every subprocess now uses CREATE_NO_WINDOW, Claude Code hooks
  use `pyw`, and screen capture runs in-process with Pillow (no helper window). Confirmed by the user from the
  phone. Keep CREATE_NO_WINDOW on any new subprocess call.

- Keyless web search (ddgs: DuckDuckGo/Bing/Brave) is rate-limited after a burst of queries: measured 2 of 4
  back-to-back searches returning nothing from every backend. The tool caches results for 10 minutes, backs
  off between backends, and reports rate limiting instead of inventing results. E2e case 13 can fail for this
  reason when the suite is run repeatedly.
- The 9B model's tool choice varies run to run: on one full e2e rerun 15/17 passed (dry-run call and search);
  the dry-run tool description was clarified and the case then passed 2/2.

- Ollama 0.x's built-in qwen3.5 tool-call parser returns HTTP 500 when two tools fit equally (reproduced at
  temperature 0). Handled by a JSON tool-call fallback; recorded in the audit log as `json_fallback`.
- In one of two multi-step Notepad runs the save was not on disk when checked 0.5 s later, although every tool
  reported success. Re-run passed with content verified.
