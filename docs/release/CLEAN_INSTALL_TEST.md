# Clean-install test (Windows installer, 2.0.0 beta 1)

Status: **not run yet**. The installer was built and checked for contents and privacy (payload 226 files, no private files), but it has
never been run on a machine without Iris. Run this on a spare Windows 11 PC, a VM, or Windows Sandbox. Do not run it on a PC that
already has Jarvis or Iris: the installer replaces that install.

1. Download `Iris_2.0.0_x64-setup.exe` and `SHA256SUMS.txt` from the release page. In PowerShell:
   `Get-FileHash .\Iris_2.0.0_x64-setup.exe -Algorithm SHA256` must equal the value in SHA256SUMS.txt.
2. Run the installer. Expect Windows SmartScreen ("unknown publisher"): More info, Run anyway
   (docs/release/INSTALL_UNSIGNED_WINDOWS.md). It installs per user, with no admin prompt.
3. Start Iris. The setup wizard should open. Choose the server set-up when offered; it needs the internet for the signed Python
   download from nuget.org (about 3 minutes) and then builds its Python environment.
4. Pass: the app shows "Connected to Iris", Home loads, Ask Iris answers after a model or cloud key is set, and
   `https://127.0.0.1:8765` (or the app's Status) answers from the installed server.
5. Pair an Android phone with the signed APK from the same release (QR code plus comparison code).
6. Uninstall from Windows Settings, Apps. Pass: the app, its scheduled task and its start-up entry are gone; the data folder is kept
   unless you chose to delete it.

Record: Windows version, how long set-up took, anything that failed, and a screenshot of each failure. File findings in
docs/release/TEST_REPORT_2.0.0-beta.1.md.
