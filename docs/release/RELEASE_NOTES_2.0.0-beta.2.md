# Iris 2.0.0-beta.2: release notes (pre-release)

Beta 2 is a pre-release. The app version inside the files is still `2.0.0`; the Android app reports `2.0.0-beta.2`
(version code 2000002, above Beta 1, so the phone app updates in place with the same signing key as Beta 1).

## What is in these files

| File | What it is |
|---|---|
| `Iris_2.0.0_x64-setup.exe` | Windows installer. **Not code-signed**: Windows SmartScreen shows "unknown publisher". Choose More info, then Run anyway, after comparing the SHA-256 below. |
| `app-release.apk` | Android app, signed with the project release key (same certificate as Beta 1). |
| `app-release.aab` | Android App Bundle (for a store listing later; not for sideloading). |
| `SHA256SUMS.txt` | Checksums of the three files. |

## Honest status

- Beta 1 had four install defects (missing model catalogs, slow Ollama download, uninstall leaving a start-up task,
  unreliable server update). They are fixed in the code of this build. A full clean-PC install test of THIS build has not
  been done yet.
- Autonomous task mode and the other Intelligence 2.x switches are **off by default**. Measured results so far are
  partial: a held-out run on a 2B model showed no statistically significant improvement, and the 2.1 re-runs were stopped
  by memory safety limits. Do not read any of it as a quality guarantee.
- The public Android app carries no "Hey Iris" wake word.
- No automatic updates. Check the website for new files.
- See `KNOWN_LIMITATIONS.md` for the full list.

## Verify your download

Compare the SHA-256 of each file with `SHA256SUMS.txt` before running it.
