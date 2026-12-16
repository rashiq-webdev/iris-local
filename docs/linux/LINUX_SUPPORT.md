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
