# Jarvis 2.0.0-beta.1: steps before publishing

Nothing here has been done. The release candidate files are local only. Tick a row only when it is really done, and
write who did it and when.

## Owner approvals (nobody else can give these)

| Done | Step | Why it needs the owner |
|---|---|---|
| [ ] | Approve publishing a GitHub release (tag, release page, attached files) | Publishing is public and cannot be fully undone |
| [ ] | Decide on Windows code signing, or accept shipping unsigned | A certificate is paid (D7). Unsigned means SmartScreen shows "Windows protected your PC" and an unknown publisher |
| [ ] | Write the SmartScreen note into the release page and download page ("More info", "Run anyway", compare SHA-256) | Users must be told before they download |
| [ ] | Sign the APK and AAB with the release key (password in Windows Credential Manager) and confirm the certificate fingerprint matches the one in the test report | Losing or swapping the key means existing users never get updates |
| [ ] | Decide the LiveKit Model License question (keep Jarvis Live a user install, which is the current design) | Open item in OPEN_SOURCE_READINESS.md |
| [ ] | Confirm who made the icons, and the FFmpeg x264/x265 position | Open licence items |
| [ ] | Approve the repository announcement and its wording | Public statement |
| [ ] | Clear the GitHub billing lock so Actions can run, or accept a release without CI | No CI has ever run |

## Before the release is built for real

| Done | Step |
|---|---|
| [ ] | Rebuild from a clean checkout of the tag (not this branch), with `scripts/build-release.ps1`, using the release key |
| [ ] | Sign and verify: `apksigner verify --print-certs` on the APK, `jarsigner -verify` on the AAB, `scripts/check-signature.ps1` if the installer is signed |
| [ ] | Run `scripts/prepare_release.py` and `scripts/acceptance_check.py` (see docs/product/RELEASE_CANDIDATE.md) and keep the report |
| [ ] | Run `scripts/make_release_manifest.py <folder>`; it must report SHA256SUMS.txt verified |
| [ ] | Run `scripts/check_release_privacy.py` on the installer, APK, AAB and the unpacked payload: zero findings |
| [ ] | Run `scripts/third_party_notices.py --check`; LICENSE, NOTICE and THIRD_PARTY_NOTICES.md present |
| [ ] | Run the NOT TESTED rows in `TEST_REPORT_2.0.0-beta.1.md` on a clean PC or VM and a real phone; fix or document every failure |
| [ ] | Update `VERSION`, tauri.conf.json, package.json and the Android version if the final version differs; `tests/test_version.py` must pass |
| [ ] | Re-export the public repository with `scripts/export_public_repo.py` (fresh history rules) and check the privacy result |

## Publishing (only after approvals)

| Done | Step |
|---|---|
| [ ] | Create the tag and the GitHub release (draft first), attach installer, APK, AAB and SHA256SUMS.txt |
| [ ] | Publish the release, then run `scripts/release_metadata.py TAG` to write `website/data/releases.json` from the published release (never by hand) |
| [ ] | Deploy the website; check the download page shows the real files and the SmartScreen note |
| [ ] | Turn on private vulnerability reporting if not already on |
| [ ] | Post the announcement |

## After publishing

| Done | Step |
|---|---|
| [ ] | Install the published installer and APK from the public links on a clean machine and check the checksums |
| [ ] | Check "Check for updates" in the installed app finds the release as current |
| [ ] | Watch issues and the support address for the first reports |
