# IRIS automated testing lab

Status: started 2026-12-10. This lab produces **automated** evidence. It does not replace human testers, a Tamil-speaking reviewer or
consenting voice contributors; see REMAINING_HUMAN_VALIDATION.md. Build under test: the commit named in each report.

## Tool audit (read-only review before any install)

| Tool | Licence | Last push | Decision |
|---|---|---|---|
| microsoft/playwright-mcp | Apache-2.0 | 2026-12-10 | **Installed**, project-scoped, pinned 0.0.86 (published 2026-11-18) in testing/lab; system Edge, headless, isolated profile. Smoke test passed: 25 tools listed, live page opened. |
| mobile-dev-inc/Maestro | Apache-2.0 | 2026-12-09 | Already present (~/sdk/maestro). Reused. |
| ilivinskyi/mobile-tester | MIT | 2026-11-03 | **Not installed.** 0 stars, young. Its adb and uiautomator approach duplicates testing/lab/android_ui.py, which we own and which passed its smoke test on the emulator. |
| miguelclavel/ux-research-skills | MIT | 2026-10-16 | Skills only (markdown, no scripts or hooks). Reviewed, not installed yet; persona and report templates are covered by iris-usability-lab. Candidate for later. |
| PabloManzoni/user-simulation | MIT | 2026-10-24 | Skills only (markdown). Targets live web apps; the website journeys use Playwright MCP directly. Reviewed, not installed. |
| gotalab/uxaudit | Apache-2.0 (repo), MIT (plugin.json): inconsistent | 2026-10-22 | **Not installed.** It registers a SessionStart hook that runs `npm ci` and downloads Chromium at every session start. For web and webview UIs only, so it overlaps Playwright. Revisit if the website needs its WCAG checks. |
| AI4Bharat/IndicTrans2 | MIT | 2025-10-03 | Not yet used. Code licence only: check each model's licence before use. |
| AI4Bharat/IndicF5 | **No licence on the repository** | 2025-09-24 | Do not use until the model card's licence is read. Not usable for anything distributed until then. |
| AI4Bharat/IndicConformerASR | MIT | 2025-06-20 | Candidate for ASR comparison; weights licence to be verified. |
| dscripka/openWakeWord | Apache-2.0 | 2025-12-30 | Candidate. Its pretrained models and the training data have their own terms (to review). |
| OHF-Voice/piper1-gpl | **GPL-3.0** | 2026-12-10 | Candidate for synthetic speech. GPL applies to the code; voice-model licences differ per voice. Review before any distribution of weights trained on its output. |
| dscripka/piper-sample-generator | MIT | 2023-09-11 | Old; check compatibility with current Piper. |

Tauri WebDriver (official) for the Windows desktop app: set up 2026-12-11 in `%LOCALAPPDATA%\OpenJarvisLocal\lab-tools` (`tauri-driver` 2.2.0 built from crates.io with `cargo install --locked --root`, `msedgedriver` 158.0.4370.61 matching the installed Edge; nothing is on PATH). `testing/lab/windows_ui_smoke.py` only navigates (main items and Help), saves screenshots and records the visible text. The app is single-instance, so a running Iris desktop window must be closed first (`--allow-close`); the script does not restart it. Not yet run against the app.

## What exists now
- `.mcp.json`: the Playwright MCP server (pinned).
- `testing/lab/android_ui.py`: black-box Android UI driver (visible elements, tap by label, screenshots, JSONL log). Smoke-tested on the emulator at the current build.
- `testing/lab/personas/`: the five personas.
- `testing/lab/mock_pc.py` + `testing/lab/pair_mock.sh`: a throwaway PC so the emulator can be tested **paired** (Home online,
  Devices, Help, Privacy, offline behaviour by stopping it). It runs the real server and pairing code (real certificate pin,
  device keys and signatures) in a process whose `%LOCALAPPDATA%` is a separate folder (`%LOCALAPPDATA%\IrisMockPc`), on
  loopback only (`https://127.0.0.1:18766`, reached via `adb reverse`). It refuses to use the real data folder. Only the
  home-network guard's private-address and Windows-profile checks are relaxed, inside that process. Do not send chat or
  control actions to it while online: the server code is real and would call the machine's local model and tools.
  Evidence label: "AI-simulated, emulator, mock PC (real server code, isolated data)". Run `python mock_pc.py`, then
  `sh pair_mock.sh`; stop the mock to test the paired-but-unreachable state.
- Skills: `.claude/skills/iris-android-tester`, `.claude/skills/iris-usability-lab`, `.claude/skills/iris-windows-tester` (AppVeyor clean-machine runs, see WINDOWS_SANDBOX_REPORT.md), `.claude/skills/iris-voice-benchmark` (`testing/lab/asr_benchmark.py`).

## Not built yet (so no skill exists for them)
Tamil reviewer, wake-word dataset and trainer, the orchestrator. Skills are added only together with a script that works.
