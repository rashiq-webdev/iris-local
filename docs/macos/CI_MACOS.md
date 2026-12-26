# Building and testing on a hosted Mac

Prepared, **not active and never run**. The file is `scripts/macos/appveyor-macos.yml`. The Linux build (`appveyor.yml`) is not touched.

## What it can prove

AppVeyor's Mac machines have **Intel** processors (their own image scripts say "Intel Mac mini build hosts"). Iris on a Mac is for
Apple silicon. So:

| | AppVeyor (Intel) | A Mac with Apple silicon |
| --- | --- | --- |
| The scripts with a Mac's own bash and tools (Mac parts faked) | yes | yes |
| Clipboard, notification command, app list, Trash for real | yes | yes |
| The desktop app builds for Apple silicon | yes | yes |
| The real packages, the server, `install.sh` for real | **no** | yes |
| The app opens; voice, permissions, sleep, a phone | no | only by hand |

The file checks which Mac it is on and runs the Apple silicon part only there. GitHub's hosted Macs (`macos-15`) are Apple silicon,
but GitHub Actions is locked for this account by a billing issue.

## Start it (the owner's decision; it uses build minutes)

1. Merge the branch and push it.
2. AppVeyor > **New project** > choose the same repository again. A second project keeps the Linux build as it is.
3. In the new project: **Settings > General > Custom configuration .yml file name**: `scripts/macos/appveyor-macos.yml`. Save.
4. Check that the plan has macOS build machines.
5. **New build**. The first lines say which Mac it is (`uname -m`).
6. The result is `Iris_<version>_aarch64.dmg` and `SHA256SUMS` under **Artifacts**. It is not signed by a known developer and not
   notarised: do not publish it. The build publishes nothing by itself and holds no secrets.

Image names, from AppVeyor's documentation on 2026-12-24: `macos-sequoia` (15.8.3, the same as `macos`), `macos-sonoma` (14.8.3),
`macos-ventura` (13.6.4). Rust is not in the list of installed software, so the file installs it from a pinned, checked download.
