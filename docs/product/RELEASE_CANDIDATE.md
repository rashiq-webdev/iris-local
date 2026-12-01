# First public beta release candidate

Record the candidate version, commit, Windows build and Android device and OS with the results.
Use a clean Windows PC or VM and a real Android phone. Record Pass, Fail or Untested and link evidence for each row.

Build with `.\scripts\build-release.ps1` using the release key, then prepare the metadata in a new local folder.

```powershell
python scripts/prepare_release.py <installer.exe> <app-release.apk> <app-release.aab> <release-folder> --aapt <path-to-aapt.exe>
```

Use the Android SDK build-tools copy of `aapt.exe`. Keep the three original build files with the generated metadata when checking the candidate.

## Automated checks

Run from the repository root with the Jarvis Python environment, Desktop dependencies available, and `JAVA_HOME` and `ANDROID_HOME` set.

```powershell
python scripts/acceptance_check.py --report <report.md> <installer.exe> <app-release.apk> <app-release.aab> <release-folder> <unpacked-desktop-payload>
```

Use `--list <private-list>` to override the privacy scanner's default list. The command exits with status 1 if any check fails or is skipped. Keep the report with the manual results below.

## Manual checks

| Check | Acceptance criteria | Result |
|---|---|---|
| Desktop install | Install the NSIS candidate on clean Windows. Launch from Start and confirm the Desktop app opens and connects after setup. Record prompts and any prerequisites. | |
| Desktop uninstall | Uninstall through Windows Settings. Verify that the installed app and shortcuts are removed. Record any remaining services, startup entries and user data. Reinstall and launch. | |
| Android install and signing | Verify the APK with `apksigner verify --print-certs` and the AAB with `jarsigner -verify -verbose -certs`. Check both against the expected Android release certificate. Install the APK on a phone and launch it. | |
| Onboarding | Complete first-run setup with a fresh profile. Confirm the phone asks for the user's PC address, permission prompts explain their purpose, and setup can finish without entering cloud keys. | |
| Pairing | Pair the phone with the PC, run an allowed action, then revoke the device and verify that access is denied. | |
| Voice | Speak a short request on the PC and phone. Verify transcription, reply and playback. Deny microphone permission once and verify that the app explains how to recover. | |
| Wake word | Try “Hey Jarvis” in quiet and in ordinary conversation on the PC and the signed phone build. Record missed and false wakes. Check requests spoken after a pause and in the same breath. | |
| Update check | Check from the installed candidate using the configured beta feed. Record the current-version outcome and test discovery of a newer beta when available. | |
| Version, checksums and privacy | Confirm all versions match `VERSION`. Compare every candidate file against `SHA256SUMS.txt`. Run `scripts/check_release_privacy.py` on the candidate, generated metadata and unpacked Desktop payload. Require zero findings. | |
| Licences | Confirm `LICENSE`, `NOTICE` and applicable third-party notices are present. Review what actually ships against [Open-source readiness](OPEN_SOURCE_READINESS.md), including model and binary redistribution terms. | 2026-11-30: LICENSE, NOTICE, THIRD_PARTY_NOTICES.md present and regenerated (`--check` up to date); Jarvis Live components reviewed in Open-source readiness. Open: livekit-local-inference's proprietary model licence (owner decision before bundling the voice environment), FFmpeg x264/x265, icons, no lawyer review |
| Untested coverage | Record any unrun OS or device combinations, previous-version upgrades, Google Play delivery from the AAB and untested update-feed paths. Mark any gaps that block approval. | |

## Signed Android acceptance build (2026-11-30, commit 86b9786, not published)

`scripts/build-release.ps1 -SkipDesktop`: release APK and AAB built without a PC address, signed with the Jarvis
release key, signature verified with apksigner (Signer #1: CN=Jarvis, O=Jarvis open-source project), privacy scan
0 findings (11 private values). Local build only - checksums of these files (a release would be rebuilt from its tag):

| File | Size (bytes) | SHA-256 |
|---|---|---|
| app-release.apk | 49240050 | 78a77f667ff33180eb500b7df269cae840008217d40139609ff9fab9fc640bc6 |
| app-release.aab | 42248266 | 8da36b6c112b51827efaafabf9a12de76d10a8e301258a28a5d9c138b18b496e |

Not yet done for a release: install of the signed APK on a phone without the debug build (signature change requires
uninstalling the debug app first: owner's choice), Windows Sandbox clean install (Sandbox must be enabled by the owner).
