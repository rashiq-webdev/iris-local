# Release-candidate checklist: supply chain, privacy, signing (public beta)

Status of the supply-chain half of release-candidate preparation. It sits beside `RELEASE_CHECKLIST.md` (owner approvals and
publishing steps, which this file does not replace). Nothing here was committed, pushed, uploaded, signed or published.
"Verified" means a command was run and its result is quoted; "not done" means exactly that.

> **Status 2026-12-06 (update):** privacy findings 1 and 2 of section 3 (Tailscale address, personal path) were fixed in 2b15e02
> and the old values no longer appear in tracked files (`git grep`); the scanner was not re-run on a fresh export after that
> fix, so "0 findings" is not claimed. Finding 3 (public contact e-mail) still needs the owner's confirmation. Section 3 keeps
> the original wording as a record; delete it before exporting if you do not want the pointers in the public repo.
> `scripts/build-release.ps1` now runs the privacy scan and writes the checksums (section 5); that wiring was only
> parse-checked and read, never run (no build, no signing).

## 1. Tools added

| Tool | Purpose | Tests |
|---|---|---|
| `scripts/supply_chain.py` | Shared collectors (Python, Rust x2, npm, Gradle direct and transitive, assets, model catalogs) and licence classifier (SPDX `OR` = most permissive, `AND` = most restrictive; a bracketed note can only tighten; LGPL is not GPL; empty, long or "see the package" values are unknown) | `tests/test_supply_chain.py` (22) |
| `scripts/license_audit.py` | Writes `docs/release/LICENSE_AUDIT.md` | `tests/test_license_audit.py` (3) |
| `scripts/make_sbom.py` | CycloneDX 1.5 JSON, no network, no timestamp, byte-identical from any working directory | `tests/test_make_sbom.py` (8) |
| `scripts/make_checksums.py` | `create` and `verify` for `SHA256SUMS.txt` (the name `make_release_manifest.py` already reads); output round-trips through that script | `tests/test_make_checksums.py` (12) |
| `scripts/release_privacy_scan.py` | Generic secret and personal-data scan of a folder, export or archive; masked output; allowlist with mandatory reasons (`scripts/release_privacy_allowlist.toml`) | `tests/test_release_privacy_scan.py` (19) |

Existing tools were left alone: `third_party_notices.py`, `check_release_privacy.py`, `make_release_manifest.py`,
`export_public_repo.py`. `check_release_privacy.py` looks for the owner's exact private values; the new scanner looks for
generic patterns. Run both.

Commands (use the Iris venv's Python so package metadata is readable):

```
$py = "$env:LOCALAPPDATA\OpenJarvisLocal\venv\Scripts\python.exe"
cd android; .\gradlew.bat --offline --console=plain -q ":app:dependencies" --configuration releaseRuntimeClasspath > ..\gradle-tree.txt; cd ..
& $py scripts\license_audit.py --python $py --gradle-deps gradle-tree.txt --out docs\release\LICENSE_AUDIT.md
& $py scripts\make_sbom.py     --python $py --gradle-deps gradle-tree.txt --out release\jarvis.cdx.json
python scripts\make_checksums.py create release                        # then: verify release
python scripts\release_privacy_scan.py <export dir or release files>   # exit 1 = findings
```

## 2. Verified in this run

- **Tests, on the venv's Python 3.11.9:** the five new modules (64 tests) plus the neighbours `test_release_privacy`,
  `test_export_public_repo`, `test_release_manifest` (18): OK. The full suite (`unittest discover -s tests`, venv Python): 1,790 tests, OK
  (8 skipped), run after the last code change. `scripts/third_party_notices.py --check` passes with the venv's Python (with another interpreter it reports "out of
  date" because it reads installed-package metadata).
- **Licence audit:** 1,026 components, 71 flagged, in `LICENSE_AUDIT.md`. Rust `native/` and `desktop/src-tauri/` were both read
  with `cargo metadata --offline --locked`; Gradle transitive dependencies (111) came from `gradlew --offline` with licences read
  from cached POMs, and the direct dependencies were overlaid with the resolved version and POM licence; the venv matches
  `requirements.lock` except for `pip` and `setuptools` (tooling). The FFmpeg paragraph is computed from the avcodec DLL, not
  written by hand.
- **SBOM:** 1,026 components, ~740 KiB (65 KB gzipped). **Validated against the official CycloneDX 1.5 JSON schema** (fetched into a
  temporary folder with `jsonschema`, nothing installed in the repo or the venv): 0 errors, after one fix (`Unicode-3.0` is newer than
  the 1.5 licence-id list, so it is written as a licence name). Scoped npm packages use `%40` in their purls. Two runs from different
  directories were byte-identical. **No sample is committed**: it is over the 256 KiB limit I set for a committed sample, and it
  embeds the licences of one machine's venv. Generate it at release time.
- **Checksums:** `create`, `verify` and `make_release_manifest.py` agree on a sample folder; a tampered file makes `verify` fail;
  `create` and `verify` cover the same files (top level; `--recursive` for both).
- **Privacy scan of a fresh export** (`scripts/export_public_repo.py` into a temporary folder, never `--update`; folder deleted
  afterwards; 930 tracked files at that point, which includes the other sessions' work merged into this branch):
  - `check_release_privacy.py` (owner's private list, 11 values): 0 findings.
  - `release_privacy_scan.py`: **12 findings remain** after 161 were allowlisted (section 3).
  - The export's single commit carries the git identity of this worktree: the name matched nothing in the private list and no
    rule; the e-mail is a `users.noreply.github.com` address (rule `email`, the GitHub account's no-reply form, not a mailbox).
  - New files of mine (the export only holds tracked files): scanned separately, 0 findings. No other untracked files existed
    in the worktree when this was checked.
  - A 5,000-character-offset secret in a single long line is found (earlier versions silently truncated at 4,000 characters).

## 3. Findings the scan left open (owner decides; nothing was fixed or hidden)

Update: rows 1 and 2 are **fixed** (2b15e02: documentation address and stripped paths). Row 3 is **open** (owner decision).
The table below is the original record.

| Rule | Where | What it is |
|---|---|---|
| tailscale-ip | `docs/connect/NETWORK_ROUTES.md` (lines 13, 34), `scripts/measure_routes.py:3`, `tests/test_client_stats.py` (25, 49, 50, 52) | One Tailscale address (100.67.x.x) that looks like a real device, used as an example and as a test value. A tailnet address is not routable from outside but identifies a device. Replace it with a documentation address |
| user-profile-path | `native/benchmarks/rust_video_gpu_cbr_default_timer.json:113`, `rust_video_gpu_vbr_timer1ms.json:117`, `rust_video_gpu_vbr_timer1ms_forcekey60.json:126` | A Windows profile path `C:/Users/<8 characters>/AppData/Local/Temp/...` whose folder name starts like the owner's account name (probably the 8.3 short form). `check_release_privacy.py` missed it because its private list holds only full values. Strip the path from these files; consider adding the short form to the private list |
| email | `CODE_OF_CONDUCT.md:40`, `SUPPORT.md:7` | A public contact address at a free mail provider. May be intended; the owner should confirm it is the address to publish |

**Allowlist, for the owner to veto** (`scripts/release_privacy_allowlist.toml`; every entry has a reason and is scoped by path and
an end-anchored pattern on the matched text):

- **10.77.0.x (51 hits, the one the brief named as personal): allowlisted on purpose.** I read the sources: `10.77.0.2` and `10.77.0.3`
  are hardcoded shipped defaults of Iris Connect's built-in WireGuard (`jarvis_core/connect_vpn.py:33` `DEFAULT_BIND`, `:35`
  `DEFAULT_PEERS`; echoed in `settings.py:87,105,302,307` and used as a network in `jarvis_core/client_stats.py:44`), the rest are
  docs and tests of those defaults. Delete that entry to have every 10.77.x mention reported.
- The base address of the Tailscale/CGNAT range, used as a range constant, in any file; a short list of made-up Tailscale-range
  addresses (low host numbers, sequential digits, the range's top address) in test paths only, each read where used. The exact
  values are in the allowlist file.
- Placeholder tailnet names (`example`, `your-tailnet`, `tailnet-0000`, `tail1234`) in tests, desktop UI fixtures and the phone app.
- An obviously fake API key in two log-redaction tests; fictional users "alex" and "bob" in permission-screen fixtures; fake
  addresses in URL-parsing unit tests.
- Scanner rules also skip RFC 2606 reserved domains, `user:password@host` in URLs and `Public`/`%USERNAME%`-style placeholders.
  Stale entries are reported by the scanner as "never used".

Not scanned: git history (only the export's single-commit history would be public; `--include-git` scans it) and anything over 64 MB
(name only).

## 4. Licence position for the beta (details in `LICENSE_AUDIT.md`)

- **Shipped in the installer:** Rust crates and the npm production bundle (21 production npm packages), all permissive except MPL-2.0
  Rust crates from Tauri's tree (cssparser family, selectors, dtoa-short, option-ext); vendored three.js, livekit-client and Inter fonts.
  No GPL, no model weights.
- **Obtained on the user's PC by `scripts/install.ps1`:** Python 3.11.9, PyPI packages, speech models. GPL-3.0+ items among them:
  `phonemizer` and `espeakng-loader` (which bundles espeak-ng; the loader's own MIT licence is unverified, its wheel has no licence file);
  LGPL: pystray, python-telegram-bot, zeroconf; MPL: certifi, pywebpush, py-vapid, tqdm; NVIDIA proprietary wheels (optional GPU tier).
- **ffmpeg/x264/x265:** the PyAV wheel bundles `libx264` and `libx265` (GPL upstream). Its FFmpeg build string (read by the audit script)
  says LGPL-3 and lists both libraries without `--enable-gpl`; that combination was **not resolved**. The Rust video worker uses Windows
  Media Foundation and has no x264. Treat the wheel as GPL-affected.
- **Non-commercial or restricted models** (all optional downloads, none bundled): Tamil MMS voice (CC BY-NC 4.0), openWakeWord models
  (CC BY-NC-SA, debug builds only), Qwen2.5 Coder 3B (Qwen Research License), Gemma 3 and Llama community licences, BigCode RAIL.
- **Unknown:** 21 icon and launcher images (artwork origin is still an owner item).

**Owner/legal decisions this raises** (a script cannot answer them): (a) does a setup script pulling GPL packages from PyPI onto the
user's PC count as the project distributing them, and should phonemizer/espeak-ng and the PyAV wheel be swapped or disclosed; (b)
icon provenance; (c) whether catalog models under custom or non-commercial licences stay in the default catalog; (d) the existing
LiveKit Model License item in `LICENSES_AND_NOTICES.md`.

## 5. Signing state (read from the scripts and file names only; no key was opened, created or used)

- **Android APK/AAB:** `scripts/build-release.ps1` signs when `scripts/android_signing.py env` can supply a key, otherwise it
  prints "the APK stays unsigned". A release keystore file exists in the owner's Documents "Jarvis signing" folder (its presence
  only was seen). Its password is meant to be in Windows Credential Manager; that was not queried. **A signed APK/AAB has not been
  produced or verified in this run.** It needs the owner's real release build on a clean checkout of the tag, then
  `apksigner verify --print-certs` and `jarsigner -verify`, with the certificate fingerprint recorded in the test report.
- **Windows installer:** `tauri.conf.json` and `build-release.ps1` contain no Authenticode or signtool step, so the NSIS installer is
  **unsigned** (SmartScreen will warn). This is the owner's open decision in `RELEASE_CHECKLIST.md`; `scripts/check-signature.ps1`
  only checks vendor downloads. No Tauri updater signing key is configured either (no updater section in `tauri.conf.json`).
- **Wired in (2026-12-06, not run):** after `check_release_privacy.py`, `build-release.ps1` runs `release_privacy_scan.py` on the
  same outputs (exit 1 or 2 stops the script), copies the installer, APK and AAB (not the bare `iris-desktop.exe`) into a new
  `%LOCALAPPDATA%\OpenJarvisLocal\release-candidate\<timestamp>` folder (`-OutDir` overrides), then `make_checksums.py create` and
  `verify` on it. Checks: PowerShell parser reports 0 errors; `tests/test_build_release_script.py` (4) reads the script (order,
  exit-code checks, no signing or publishing step). Not verified: a real run; whether the scanner passes on a real installer,
  APK or AAB (the scan was only run on source exports, so binary findings are unknown and may need allowlist entries or fixes).
  Still manual: `make_release_manifest.py` on that folder, and signing.

## 6. Not done

- Signed APK/AAB; installer signing; a release built from a clean tag checkout.
- Clean-install test (plan below) on a VM and a real phone; the NOT TESTED rows in `TEST_REPORT_2.0.0-beta.1.md`.
- No vulnerability (CVE) scan of the SBOM components.
- Legal review of any licence; licence compatibility analysis; model licences were copied from the catalogs, not re-read from model cards.
- Section 3: findings 1 and 2 fixed; finding 3 (public contact e-mail) awaits the owner.
- A real run of the wired-in `build-release.ps1` steps; `make_release_manifest.py` is not part of the script.

## 7. Clean-install test plan

Windows (a fresh Windows 11 VM with a snapshot, no Python, no Ollama, no Tailscale, a new local user):

1. Build the candidate from a clean checkout of the tag; run `make_checksums.py create`, `verify`, `make_release_manifest.py`,
   `release_privacy_scan.py` and `check_release_privacy.py` on the output folder. All must pass.
2. Copy the installer to the VM, compare its SHA-256, run it. Record the SmartScreen prompt and the install location.
3. Check the install tree: no `unlock_agent.py`, `backup/`, tests or `.env`; `LICENSE`, `NOTICE`, `THIRD_PARTY_NOTICES.md` present;
   `release_privacy_scan.py` on the installed folder.
4. First run: setup downloads (Python, packages, speech models) complete with their SHA-256 checks; disconnect the network
   mid-download once and confirm the retry or clear error. Open the dashboard, send a chat message with the local model, a voice round trip.
5. Privacy checks: no files outside `%LOCALAPPDATA%\OpenJarvisLocal`; no outbound traffic except the downloads you confirmed
   (capture with a firewall log); `PRIVACY.md` statements hold.
6. Uninstall with `scripts/uninstall.ps1`; list what is left; reinstall over a previous version for upgrade behaviour.

Phone (a real Android device with no previous Iris or Jarvis build, and one with a debug build for the upgrade path):

1. `apksigner verify --print-certs` on the APK; install with `adb install`; confirm the signer fingerprint equals the recorded one.
2. Install over the older release build to confirm the update works (same key, higher versionCode).
3. Pair with the VM over the intended route (LAN, WireGuard, Tailscale), check the permission prompts, wake word, a call, and that the
   release build holds no PC address (`-PjarvisUrl=` is empty in the release build).
4. `release_privacy_scan.py` on the APK and AAB (archives are read one level deep).

Record dates, device, build and results in a new copy of `TEST_REPORT_TEMPLATE.md`; do not fill rows that were not run.

## 8. Dry run of scripts/build-release.ps1 (2026-12-07, unsigned)

Run on a branch checkout (not a clean tag), without any signing key: `.\scripts\build-release.ps1 -Unsigned -OutDir <temp folder>` with
`JARVIS_ANDROID_BUILD_DIR` pointing at a temp folder. Nothing was signed, uploaded or published.

- It runs end to end: Rust video worker, Tauri NSIS installer, Android `assembleRelease bundleRelease` (empty `jarvisUrl`),
  `check_release_privacy.py` (0 findings, 4 files), `release_privacy_scan.py`, `make_checksums.py create` and `verify`.
- Script fixes found by the run: (1) it looked for the APK only in the default build folder and ignored `JARVIS_ANDROID_BUILD_DIR`;
  (2) new `-Unsigned` switch, which never looks up the release key (a dry run must not touch the owner's key); (3) the scan reported
  6 `tailscale-hostname` findings in the APK and AAB dex: the two placeholder names in the app's address help text
  (example-style names with a made-up tailnet). Not a leak; an allowlist entry for archive members with a narrow match was added
  (`tests/test_release_privacy_scan.py` checks that a real tailnet name in the same place is still reported). Final scan: 0 findings.
- Outputs (installer 3,574,099 bytes, APK unsigned 54,872,083, AAB unsigned 47,884,009) with `SHA256SUMS.txt` verified;
  `make_release_manifest.py` wrote its manifest (3 files, sums verified); `make_sbom.py` wrote a 770,018-byte CycloneDX file.
  `apksigner verify` on the APK reports it does not verify (unsigned), as intended.
- This machine's `npm`/`npx` shims were broken (they point into another profile); a wrapper that runs `node npm-cli.js` /
  `npx-cli.js` with `--preserve-symlinks` was put first on PATH for the run. Not a script bug.
- Still for the owner: signing (APK and AAB with the release key, then `apksigner verify --print-certs`), Authenticode for the
  installer (decision), a build from a clean checkout of the tag, and the clean-install test of section 7. The installer's contents
  (no `unlock_agent.py`, `backup/`, tests or `.env`) were not inspected in this run.
