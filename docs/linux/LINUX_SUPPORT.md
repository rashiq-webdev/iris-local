# Linux support (Ubuntu): status

State of 2026-12-15. Work in progress on branch `feat/linux-support`; nothing here is released. Target: Ubuntu LTS,
the PC server first, then the desktop app.

## What works now (tested in WSL Ubuntu, no GPU, no microphone, no desktop)

- The server and most of its test suite load and run on Linux with Python 3.11.
- Verified in WSL: `install.sh` with systemd and Ollama, the desktop `.deb`/AppImage launching, and a first chat (see `DESKTOP_UBUNTU.md`).
- Data lives in `~/.local/share/iris-local` (`$XDG_DATA_HOME/iris-local`); `IRIS_DATA_DIR` overrides it.
  Windows keeps `%LOCALAPPDATA%\OpenJarvisLocal`. The Linux folder name is permanent once anyone installs.
- Secrets (API keys, the key that seals trust records) use the Secret Service (GNOME Keyring) through `keyring`.
  They are never stored in a plain file. With no keyring (a headless server, WSL), saving a secret fails and features
  that need one stay off.
- The "stop" button ends a running command and everything it started (process group).
- File tools use the XDG folders (Documents, Downloads ...). Delete moves to the Trash with `gio trash`; if `gio` is
  missing nothing is deleted.

## Reminders and watches (2026-12-22, unit tests on Windows only, not yet run on Linux)

- Until now a reminder set on Linux was saved and never fired: only the Windows scheduled monitor delivered them.
  `jarvis_core/linux_reminders.py` now runs inside the server (started by `scripts/linux/iris_server.py`): due reminders
  every 5 seconds, watches (battery, disk, local URL, managed process, Claude status) every minute, nothing while paused.
- The phone push and the app's list are the delivery. A desktop pop-up also appears when `notify-send` is installed
  (Ubuntu: `sudo apt install libnotify-bin`; `install.sh` lists it as optional). Whether its text shows on a locked
  screen is the desktop's own notification setting.
- Reminders fire only while the server runs; one missed while it was off fires at the next start.
- The Claude status page is asked (at most every 5 minutes) only while a "tell me when Claude recovers" watch is on.
  The Windows monitor's general "Claude status changed" alerts are not on Linux.
- Phone-notification and phone-battery pop-ups stay off on Linux: they must not show on a locked screen, and lock
  detection is missing there.
- Still to check on a real machine: a pop-up from the systemd service, a real battery, a finished background process, and
  a push to a real phone. Tests: `tests/test_linux_reminders.py`.

## Off on purpose on Linux (fail closed)

- The desktop approval box answers No. Approve from the phone or a terminal.
- The PowerShell / cmd shell tool.
- Sharing PC files with a phone: its private-folder lists describe Windows and Linux has none yet.
- Privacy mode, lock-screen unlock, remote input and screen control, clipboard sync, native video: Windows-only.
  Their tests are skipped on Linux (counted as skips, not passes).

## Not done yet

- Installer (`install.sh`), systemd user service, Ollama listener setup (phase 2).
- Linux versions of common tools: open an app, volume, screenshots (phase 3).
- Desktop app: Tauri `.deb` and AppImage, tray, autostart (phase 4).
- Open Linux test failures (about 46 of 2,260 in the last WSL run): tests of Windows internals still waiting for a skip
  marker or a Linux code path, and a few optional packages. See the commit history for the current list.
- Nothing has been run on a real Ubuntu desktop, with a microphone or with a GPU.

Installer guide (phase 2): [INSTALL_UBUNTU.md](INSTALL_UBUNTU.md).
