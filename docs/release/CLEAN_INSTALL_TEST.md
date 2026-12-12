# Clean-install test (Windows installer, 2.0.0 beta 1)

Status: **partly run** (2026-12-11). Beta 1 on a hosted Windows VM: install, Python and server set-up, hardware detection, restart and recovery pass; model download and first answer blocked by two Beta 1 defects, uninstall left the start-up task (all fixed in the Beta 2 candidate, not yet re-run on a clean machine). Unattended install, launch, restart, uninstall and reinstall of Beta 1 passed on a clean AppVeyor Windows Server 2019 VM (see docs/testing/WINDOWS_SANDBOX_REPORT.md); the setup wizard, Python and Ollama set-up, model download and first answer are not tested. Earlier note: **blocked** on this PC (Windows 11 Home has no Sandbox); a local VirtualBox VM is still installing Windows. This PC is Windows 11 Home, which has no Windows Sandbox, and no other Windows VM tool is installed. See docs/testing/WINDOWS_SANDBOX_REPORT.md. Done so far: the published Beta 1 installer was downloaded and its SHA-256 matches the manifest; automation scripts are in scripts/testing/ and have never been run in a guest. Beta 2 candidate and Beta 1 to Beta 2 update: not tested.

Original note: not run yet. The installer was built and checked for contents and privacy (payload 226 files, no private files), but it has
never been run on a machine without Iris. Run this on a spare Windows 11 PC, a VM, or Windows Sandbox. Do not run it on a PC that
already has Jarvis or Iris: the installer replaces that install.

1. Download `Iris_2.0.0_x64-setup.exe` and `SHA256SUMS.txt` from the release page. In PowerShell:
   `Get-FileHash .\Iris_2.0.0_x64-setup.exe -Algorithm SHA256` must equal the value in SHA256SUMS.txt.
2. Run the installer. Expect Windows SmartScreen ("unknown publisher"): More info, Run anyway
   (docs/release/INSTALL_UNSIGNED_WINDOWS.md). It installs per user, with no admin prompt.
3. Start Iris. The setup wizard should open. Choose the server set-up when offered; it needs the internet for the signed Python
   download from nuget.org (about 3 minutes) and then builds its Python environment.
4. Pass: the app shows "Connected to Iris", Home loads, Ask Iris answers after a model or cloud key is set, and
   `http://127.0.0.1:8765/api/v1/health` (plain HTTP on this PC; found on a clean install 2026-12-11) or the app's Status answers from the installed server.
5. Pair an Android phone with the signed APK from the same release (QR code plus comparison code).
6. Uninstall from Windows Settings, Apps. Pass: the app, its scheduled task and its start-up entry are gone; the data folder is kept
   unless you chose to delete it.

Record: Windows version, how long set-up took, anything that failed, and a screenshot of each failure. File findings in
docs/release/TEST_REPORT_2.0.0-beta.1.md.

## Beta 2 candidate (2026-12-12, hosted-CI-VM, AppVeyor Windows Server 2019, CPU only)

Installer, set-up script, server health (HTTP 8765), sign-in, hardware recommendation (lite / qwen3.5:4b / eco), error recovery (server killed, restored in 7 s),
app restart, uninstall (app, task and server processes removed; data kept), reinstall, Beta 1 → Beta 2 update (server BUILD updated, catalogs present, data kept),
Ollama install (276 s), recommended-model download (85 s) and a first local answer ("ready", 335 s on CPU) all **passed** in the final run. Two Beta 2 defects found
by earlier runs were fixed first (see WINDOWS_SANDBOX_REPORT.md). Still untested: on-screen wizard, offline Help Center rendering, GPU, real hardware.
