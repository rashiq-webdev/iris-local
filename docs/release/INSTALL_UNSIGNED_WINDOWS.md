# Installing the unsigned beta on Windows

Owner decision (2026-12-07): the beta ships with an unsigned Windows installer. Code signing is planned for later
(see `SIGNING_RUNBOOK.md` once it exists). Windows SmartScreen may therefore show "Windows protected your PC" with an
"unknown publisher" notice. This is expected for any unsigned app and does not mean a problem was found.

## For users

1. Download the installer from the project's Releases page, and the `SHA256SUMS.txt` next to it.
2. Check the file in PowerShell and compare the result with the checksum listed for that file:
   `Get-FileHash .\<installer>.exe -Algorithm SHA256`
   If they differ, delete the file and do not run it.
3. Open the installer. In the blue "Windows protected your PC" window, click **More info**, then **Run anyway**.
4. If there is no "Run anyway" button: close the window, right-click the installer, **Properties**, tick **Unblock**
   (General tab, bottom), **OK**, and open it again.
5. If you are unsure, do not run it.

The Android APK is signed with the project's own key, not a store key. Android asks you to allow installs from the
browser or file manager you used; turn that permission off again afterwards.

## Wording rules (website, README, release notes)

- Say plainly that the installer is not code-signed and that Windows may warn about an unknown publisher.
- Do not say the warning is "a false alarm" or that the file is "verified by Microsoft". Say: check the SHA-256, then
  decide.
- Do not claim signing, a store listing, or a publisher name until they exist.

## Release checklist additions

- [ ] `SHA256SUMS.txt` is attached to every release and matches the uploaded files.
- [ ] The download page lists the SHA-256 for each file.
- [ ] Release notes link to this guidance.
