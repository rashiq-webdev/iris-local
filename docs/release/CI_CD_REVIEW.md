# CI/CD review (2026-12-12)

> **Note (2026-12-17):** the GitHub Actions workflows were removed. AppVeyor (`appveyor.yml`) is the only CI. This review describes the workflows as they were; it is kept as history.

Read-only review of `.github/workflows/` plus one edit (the Android job below). Nothing was pushed, so none of this has run on GitHub from this branch.

## What runs today
| Workflow | Trigger | Covers |
|---|---|---|
| tests.yml `python` | push to main/jarvis-v2, every pull request | compileall, all Python unit tests, `scripts/security_check.py` (Windows runner, no GPU packages) |
| tests.yml `desktop` | same | `tsc --noEmit`, vitest |
| install.yml | manual, or push to main touching the install files | stages the payload, runs `install.ps1 -NoTask -NoStart -Speech`, `check_install.py`, runs the installer a second time |
| release-windows.yml | `v*` tag or manual | unsigned NSIS build, optional SignPath signing, draft release only. Comments say it has never run on GitHub |

## Gaps found
1. **No Android job.** 704 Android unit tests run only on this PC. Added an `android` job to tests.yml (JDK 17, Gradle 8.14.2 wrapper). Unverified: it may need an NDK/CMake adjustment on the first run.
2. **No vulnerability scanning in CI.** npm audit, cargo audit, pip-audit and an OSV check of the Gradle tree were run by hand on 2026-12-11/12 (BETA2_ACCEPTANCE_REPORT.md). A weekly scheduled audit workflow would keep them current. Not added: it needs the advisory database and API access, so it should be written and tested on a branch the owner pushes.
3. **No Rust tests in CI.** Run locally 2026-12-12: `cargo test --offline` in native/ (default members) passes, 52 tests, 0 failed (one test takes 30 s). The `--workspace` form fails on this PC because `jarvis-audio` needs CMake for `libopus_sys`; it is not a default member, so CI should run the default members. `cargo test --offline` in desktop/src-tauri passes (1 test, 0 failed).
4. **install.yml would not have caught the Beta 1 defects.** It skips the start-up task and the server (`-NoTask -NoStart`), never runs `-Ollama`, and never uninstalls or updates over a real older build. The hosted-VM scripts in `scripts/testing/` (AppVeyor) do. A regression test now checks that the catalogs are in the payload (`tests/test_stage_payload.py`).
5. **Action pinning is inconsistent.** release-windows.yml pins every action to a commit SHA; tests.yml and install.yml use floating `@v4`/`@v5` tags. Pin them the same way when the workflows are next touched.
6. **tests.yml does not run on feature branches** until a pull request is opened (push trigger is main and jarvis-v2 only). Fine, but note it for the merge.

## Integration check (read-only)
`feat/aurora-android-ui` is 165 commits ahead of `origin/main` and 0 behind, so merging is a fast-forward with no conflicts. No merge, push or tag was done; that needs the owner's approval, and the release workflow should be run (unsigned, manual) before any tag.
