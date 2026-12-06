# Jarvis 2.0.0-beta.1: test report (release candidate, NOT PUBLISHED)

Run on 2026-12-04 on the development PC (Windows 11, one machine, a developer environment, not a clean PC). Everything
below was run and the results copied from the real output. Anything not run says NOT TESTED.

## Candidate

| Item | Value |
|---|---|
| Version | 2.0.0 (`VERSION`); tag to be `v2.0.0-beta.1` |
| Source commit built | `b55b50ee52a2ad6bfde91944b0880c68b4ad43d4` (main). The only differences in the build tree were the new, untracked release documents and `scripts/make_release_manifest.py`, so the manifest records `build_tree_dirty: true`. |
| Build time (UTC) | 2026-12-04, about 12:00 (manifest written 12:11:53) |
| Tools | Python 3.11.9, Node v26.13.0, rustc 1.100.0, cargo 1.100.0, OpenJDK 17.0.21, Tauri CLI 2.12.6, Gradle 8.14.2 |
| Build method | Installer: `npx tauri build` under PowerShell with `RUSTFLAGS` path remapping as in `scripts/build-release.ps1` (exit 0). Android: `assembleRelease bundleRelease -PjarvisUrl=` with the release key read by `scripts/android_signing.py` (Gradle exit 0, BUILD SUCCESSFUL in 4m 22s). The Android build ran with `LOCALAPPDATA` redirected to a scratch folder so the owner's `OpenJarvisLocal\android-build` was not touched. |
| Candidate folder | `%LOCALAPPDATA%\Temp\jarvis-rc\` (not in the repository, not committed) |

## Artifacts, checksums and signing

| File | Size (bytes) | SHA-256 | Signing status |
|---|---|---|---|
| `Jarvis_2.0.0_x64-setup.exe` (NSIS, per-user) | 3,395,390 | `289abd8feb1223526975912dfb6e443343fda722894a7eb8c988db08ce48202d` | **Not signed.** `Get-AuthenticodeSignature`: `NotSigned`; `scripts/check-signature.ps1` exits 1 ("Not validly signed (NotSigned)"). The inner `jarvis-desktop.exe` is also `NotSigned`. Expect the SmartScreen warning. |
| `Jarvis-2.0.0-release.apk` | 54,230,182 | `4ac2e29dbcfdceda7bc472ed24c791c09542948308021755780595a7844d6ce6` | **Signed with the Jarvis release key.** `apksigner verify` (build-tools 35.0.0): Verifies, v2 scheme true (v1, v3, v4 false). Signer #1 DN: `CN=Jarvis, O=Jarvis open-source project`. Certificate SHA-256: `a66322d1baeaf84d68724757090286208dc4d6165c428e6ad3510bfbbe9f45a1`. |
| `Jarvis-2.0.0-release.aab` | 47,247,011 | `f5ab4cbe971bb1cfbd3ecf8d10c7fe31849a26792c51fa0c8d7791328e27e45a` | **Signed with the same key.** `jarsigner -verify`: "jar verified"; signer `CN=Jarvis, O=Jarvis open-source project`. Not compared against a Google Play upload key (nothing was submitted). |

`SHA256SUMS.txt` and `manifest.json` (written by `scripts/make_release_manifest.py`, which reported "3 files,
SHA256SUMS.txt verified") are in the candidate folder. The password of the signing key was never printed or stored; the
build script read it from Windows Credential Manager. The APK was built without a PC address (setup asks for it). The
APK and AAB were not installed anywhere and the installer was not run.

Note: the earlier signed acceptance build in `docs/product/RELEASE_CANDIDATE.md` (commit 86b9786) has a different
APK and AAB hash, as expected for a different commit. Whether this certificate fingerprint is the one that build
reported was not compared (that table gives the DN only).

## Automated checks (run, with real results)

| Check | Command | Result | Exit |
|---|---|---|---|
| Python full suite | `python -m unittest discover -s tests` (worktree, 6 of the tests are the new manifest tests) | **Ran 1360 tests in 274 s, OK, 0 skipped, 0 failures, 0 errors** | 0 |
| Manifest unit tests | `python -m unittest tests.test_release_manifest` | 6 tests OK | 0 |
| Desktop type check | `tsc --noEmit` (desktop) | no errors | 0 |
| Desktop tests | `vitest run` | **33 files, 187 tests passed** | 0 |
| Android unit tests | `gradlew --offline testDebugUnitTest` | **172 tests in 38 suites, 0 failures, 0 errors, 0 skipped** (BUILD SUCCESSFUL, 2m 17s) | 0 |
| Rust workspace tests | none: there is no `native/` folder on this branch | not applicable | - |
| Website type check | `tsc --noEmit` (website, after `npm ci --offline`) | no errors | 0 |
| Website build | `next build` | 17 static pages generated | 0 |
| Site claims | `python scripts/check_site_claims.py` | "site claims ok (17 features)" | 0 |
| Website recommender parity | `python scripts/website_catalog.py` (regenerates the fixture), then `node scripts/check_website_recommend.mjs` | OK: catalog 2026.12.02, 26 models; 456 simulated PCs, 4594 picks and 11856 fit classes match `recommend.py`; 14 rows of HARDWARE_RECOMMENDATIONS.md match; 18 experimental models checked. (Before regenerating the fixture the script failed with a missing `recommend_fixture.json`, a generated file that is not tracked.) | 0 |
| Release privacy scan of the artifacts | `check_release_privacy.py` on the installer, APK, AAB and `jarvis-desktop.exe` | **0 findings in 4 paths, 11 values checked** | 0 |
| Public-export privacy scan and tests | `export_public_repo.py <temp folder> --test python` (a NEW local repository in a temp folder; the real public repository was not touched and `--update` was not used) | Exported 754 files in 1 commit; **privacy: 0 findings, 11 values checked**. Tests inside the export: **Ran 1354, FAILED (errors=1, skipped=10)**: `test_pc_mic.MicTests.test_disconnect_closes_worker` raised TimeoutError. Re-run alone in the export: `test_pc_mic` 16 tests OK, `test_live_relay` 8 tests OK. So the timing flake appeared once under load and did not reproduce alone. | 1 (export run), 0 (re-runs) |
| Checksums and manifest | `make_release_manifest.py` | verified, 3 files | 0 |

Notes on honesty:

- The privacy scan of the NSIS installer proves little: its payload is compressed (see OPEN_SOURCE_READINESS.md). The
  staged payload or a silent install to a temporary folder has not been scanned for this candidate.
- The export run does not use the 6 new manifest tests (the export exports committed files, taken before this commit).
- The full-suite run in the worktree passed without a flaky failure; the export run had one flaky error. Both are
  recorded; nothing was hidden.
- `scripts/acceptance_check.py` (the one-table check from RELEASE_CANDIDATE.md) was not run.
- No CI result exists: GitHub Actions has never started for the project.

## NOT TESTED: manual and hardware checks (the owner ticks these)

| Done | Test | Who must do it | Result |
|---|---|---|---|
| [ ] | Clean install of the NSIS installer on a clean Windows PC or VM (record prompts and prerequisites) | Owner, on a clean PC, VM or Windows Sandbox | NOT TESTED |
| [ ] | Uninstall through Windows Settings; check shortcuts, startup entries, services, user data; reinstall | Owner, clean PC | NOT TESTED |
| [ ] | Upgrade from a previous Jarvis version | Owner (no previous public version exists; test an older build) | NOT TESTED |
| [ ] | Fresh-phone pairing of the release-signed APK (a phone that never had the debug build; installing over the debug build needs an uninstall first) | Owner, with a real phone | NOT TESTED |
| [ ] | Setup screen on a PC that never had Jarvis (Python download, optional voice, GPU voice, Ollama) | Owner, clean PC | NOT TESTED |
| [ ] | Privacy Mode recovery: server killed, emergency stop, Win+P local exit, crash, two monitors | Owner at the PC with the phone | NOT TESTED (single-monitor runs only are in the status document) |
| [ ] | Extended display (needs the Virtual Display Driver) | Owner, with a phone or tablet | NOT TESTED |
| [ ] | Clipboard sync both ways (arrival on the phone, phone to PC) | Owner, with the phone | NOT TESTED |
| [ ] | Remote desktop performance on a second PC and a second phone | Owner, with another PC | NOT TESTED |
| [ ] | Wake word "Hey Jarvis" on the release-signed phone build, quiet and in conversation | Owner, with the phone | NOT TESTED |
| [ ] | Tamil speech recognition with real spoken Tamil | A Tamil speaker | NOT TESTED |
| [ ] | Android on versions other than 16 (and other phone makers), including battery-saver behaviour | Owner or a tester with other phones | NOT TESTED |
| [ ] | Windows 10 22H2 | A tester with such a PC | NOT TESTED |
| [ ] | Update check from the installed candidate against a real beta feed | Owner, after a release exists | NOT TESTED |
| [ ] | AAB delivery through Google Play (internal testing track) | Owner | NOT TESTED |
| [ ] | Brain profiles, strict local-only mode, optional Jarvis Live setup in the installed app on a clean PC | Owner | NOT TESTED |
| [ ] | `scripts/acceptance_check.py` with the installer, APK, AAB, release folder and unpacked payload | Owner or an agent with the release folder | NOT RUN |
| [ ] | Privacy scan of the unpacked installer payload (not just the compressed installer) | Owner or an agent | NOT RUN |

## Verdict

The candidate files were built, checksummed and (for Android) release-signed and verified, and the automated suites
pass on the one development PC. The Windows installer is unsigned. No clean-machine or second-device test has been
done. This candidate is **not ready to publish** until the rows above are ticked and the approvals in
`RELEASE_CHECKLIST.md` are given.
