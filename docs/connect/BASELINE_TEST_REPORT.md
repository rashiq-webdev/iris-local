# Jarvis Connect: baseline test report (Phase 0)

Run on 2026-11-27 on this PC (Windows 11 Home build 26200, i9 + RTX 4070 Laptop, 32 GB RAM), on branch
`jarvis-connect-v1` at `cb02ec3`, before any Connect change. Every number below is from an actual run.

| Suite | Command | Result |
|---|---|---|
| Python unit + integration | `python -m unittest discover -s tests` (Jarvis venv) | **284 passed**, 0 failed, 82 s |
| Security checks | `python scripts/security_check.py` | secrets ok, code rules ok, security test suite ok |
| Desktop app unit tests | `npx vitest run` in `desktop/` | **17 passed** (5 files) |
| Desktop app types | `npx tsc --noEmit` | ok |
| Android JVM tests | `gradlew testDebugUnitTest --rerun-tasks` | **33 passed**, 0 failed, 23 s |
| Desktop build | `npx tauri build` | ok; per-user NSIS installer, unsigned (17:26) |
| Android build | `gradlew assembleDebug` | ok, debug APK (15:53); **no release build or signing yet** |
| Live agent check | `scripts/verify.ps1` | ok earlier today: a real tool call through the cloud brain (15:27) |

**Not run (not automated today):**
- Android instrumentation tests: none exist.
- Desktop end-to-end: UI Automation checks were done by hand during Phase 6, with no script in CI.
- GitHub Actions: the runs fail at startup on the GitHub side (`startup_failure`, 0 s). This needs the account owner to look; see v2 8.1.

**Regression rule for Connect:** after every milestone, all four suites must stay green, alongside the new tests.
