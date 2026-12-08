# Iris rename: the Windows installer replaces "Jarvis" (2026-12-07)

The owner's rule: no "Jarvis" anywhere a person can see it. The desktop app is now installed as **Iris**.

## What changed in the installer

| Surface | Before | After |
|---|---|---|
| Apps & features name, installer title, Start menu shortcut | Jarvis | Iris |
| Publisher (Apps & features, exe "Company") | jarvis | Iris |
| Exe file name (Task Manager Details) | `jarvis-desktop.exe` | `iris-desktop.exe` (`mainBinaryName`; the Cargo crate stays `jarvis-desktop`) |
| Exe File description / Product name | Jarvis | Iris |
| Install folder | `%LOCALAPPDATA%\Jarvis` | `%LOCALAPPDATA%\Iris` |
| Installer file | `Jarvis_2.0.0_x64-setup.exe` | `Iris_2.0.0_x64-setup.exe` |
| Sign-in autostart value (HKCU Run) | `Jarvis` | `Iris` (same `--minimized` argument) |

Kept on purpose: bundle identifier `local.jarvis.desktop` (WebView data in `%LOCALAPPDATA%\local.jarvis.desktop\EBWebView`,
the onboarding flags and settings carry over), and the data folder `%LOCALAPPDATA%\OpenJarvisLocal` (never touched).

## How the upgrade works (`desktop/src-tauri/installer-hooks.nsh`, `NSIS_HOOK_PREINSTALL`)

Tauri keys the install on `productName`, so the new installer finds no "Iris" install and would leave "Jarvis" beside it.
The hook therefore, before copying files:

1. Finds the old install (`HKCU\Software\jarvis\Jarvis`, else the Apps & features entry's InstallLocation).
2. Remembers: the `Run\Jarvis` autostart value (only if it points at `jarvis-desktop.exe`), and whether `Jarvis.lnk` on the
   desktop / in the Start menu points at the old exe.
3. Runs the old uninstaller silently and waits: `uninstall.exe /S _?=<old dir>`. A silent run never ticks "delete app data".
   A non-zero exit, or the old exe still present afterwards, aborts the install with a message (never two entries).
4. Removes what an in-place uninstaller leaves: `uninstall.exe`, the old `payload` folder, the (now empty) folder, the
   `Uninstall\Jarvis` and `Software\jarvis\Jarvis` keys.
5. Renames stale launchers: `Jarvis HUD.lnk` (and a HUD `Jarvis.lnk`) become `Iris HUD.lnk`, targets unchanged.
6. After the new files are in (`NSIS_HOOK_POSTINSTALL`): recreates `Iris.lnk` where `Jarvis.lnk` was (desktop, Start menu),
   writes `Run\Iris` = `"%LOCALAPPDATA%\Iris\iris-desktop.exe" --minimized` if the old autostart existed.

It does nothing when there is no old install, and never prompts in silent, passive or update mode. If the old app is running,
Tauri's own running-app check (in the old uninstaller) closes it.

## Other renames shipped with it (run when the scripts next run; nothing here was executed on the owner's PC)

* Scheduled tasks: `Jarvis-Server` -> `Iris-Server`, `OpenJarvis-VoiceCallServer` -> `Iris-VoiceCallServer`,
  `OpenJarvis-BackgroundMonitor` -> `Iris-BackgroundMonitor`, `OpenJarvis-LocalDashboard` -> `Iris-LocalDashboard`,
  `...-VoiceCallServer-Boot`, `...-Unlocker`, `...-SecureProbe` likewise. Each script registers the new task first and then
  removes the old one (only if it is ours), so there is never a window with no task, nor two servers.
* Credential Manager: targets move from `local-jarvis/<name>` to `iris/<name>`. Reads fall back to the old name and copy
  the key across (the old entry is kept until the key is deleted, because an older copy of the app may still read it).
* Command line: `iris-settings.ps1` and `iris.ps1`; `jarvis-settings.ps1` / `jarvis.ps1` remain as forwarders.
* Shortcuts the scripts create: `Iris HUD`, `Iris (shared)`, `Iris background monitor`, `Iris helper` (old ones removed).
* Documents folder for saved reports: `Documents\Iris Reports` (old `Jarvis Reports` is left alone, it is the user's files).

## Wake phrase: "Hey Jarvis" no longer works (2026-12-08)

The owner chose "Hey Iris only, remove Jarvis now". After this upgrade:

- **Say "Hey Iris".** "Hey Jarvis" does not wake the phone or the PC. Nothing is deleted: the old personal wake model, wake
  samples and settings stay on disk, unread.
- The phone needs a build that **contains the Iris wake model**. It is not in git or in public builds (the weights come from
  the owner's voice), so build the owner APK with `scripts\build-android-iris.ps1`. A build without the model has no voice wake: Settings
  and the notification say "Hey Iris voice wake needs the Iris wake model; tap Talk instead." and Talk works.
- **Swapping the model** (for example the better v5) is: copy the new file over
  `%LOCALAPPDATA%\OpenJarvisLocal\wake-training\models\hey_iris_current.onnx` (7,406,175 bytes), run the script, install the APK.
  Full steps: `docs/release/HEY_IRIS_WAKE_MODEL_SWAP.md`.
- Measured, so nobody over-reads it: normal room 18 of 20, 95th percentile latency 300 ms, TV or music 8 of 20, false-trigger run
  inconclusive (`docs/branding/HEY_IRIS_STATUS.md`). Expect misses near a TV.
- On the PC the wake mode listens for "Hey Iris" in the transcript only; there is no Hey Iris audio model on the PC.

## Kept on purpose (user-invisible or compatibility-bound)

`OpenJarvisLocal` data folder; bundle identifier `local.jarvis.desktop`; Android `applicationId com.jarvis.local` and signing key;
`jarvis_core` and other module and crate names (`jarvis-desktop` crate, `jarvis-video` ...); settings keys; `JarvisShared`,
`JarvisUnlock`, `JarvisProbe` folders under ProgramData (ACL-locked, SYSTEM tasks read them); the deep-link scheme
`jarvis-connect`; `JARVIS_*` environment variables; `X-Jarvis-*` HTTP headers and `jarvis_*` cookies; Vercel project name. `tests/fixtures/branding_baseline*.json` list what is
left in code strings.

## Upgrade test plan (do not run on the owner's PC until approved)

1. Precondition: installed 2.0.0 "Jarvis" (Apps & features entry "Jarvis", `%LOCALAPPDATA%\Jarvis\jarvis-desktop.exe`,
   `Run\Jarvis`, `Jarvis.lnk` on Desktop and in Start, a `Jarvis HUD.lnk`). Note `%LOCALAPPDATA%\local.jarvis.desktop` and
   `%LOCALAPPDATA%\OpenJarvisLocal` sizes and the Settings/onboarding state.
2. First merge this branch into the live checkout and restart the server (`voice_call_server.py` must know `iris-desktop.exe`
   for the emergency-hotkey check; until then the hotkey probe ignores the new exe).
3. Run `Iris_2.0.0_x64-setup.exe /S` (silent). Expect exit code 0.
4. Expect exactly one Apps & features entry, named **Iris**, publisher Iris; none named Jarvis.
5. `%LOCALAPPDATA%\Jarvis` gone; `%LOCALAPPDATA%\Iris\iris-desktop.exe` present; `Get-Item ... | % VersionInfo` shows
   FileDescription/ProductName Iris.
6. Start menu: `Iris.lnk`, `Iris HUD.lnk`; no `Jarvis*.lnk`. Desktop: `Iris.lnk` if `Jarvis.lnk` was there.
7. `HKCU\...\Run`: `Iris` = `"...\Iris\iris-desktop.exe" --minimized`; no `Jarvis`. Sign out and in: Iris starts in the tray.
8. Launch Iris: same window state, onboarding not repeated, settings and chat history intact (`local.jarvis.desktop` untouched;
   `OpenJarvisLocal` byte-for-byte unchanged apart from normal use).
9. Run the installer a second time (same version): still one entry. Run with `/P` and `/UPDATE`: no prompts.
10. Failure case: start the old app elevated, run the installer, expect a clear abort and the old install intact.
