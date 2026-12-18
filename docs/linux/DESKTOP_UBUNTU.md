# Iris desktop on Ubuntu (Phase 4)

State of 2026-12-15, branch `linux/desktop`. The packages have **not been built or run**: see "Unverified".

## What is built

The same Tauri app as on Windows (window, tray, quick-ask window, emergency-stop hotkey, "open at sign-in"), packaged as
a `.deb` and an AppImage. The Windows `nsis` target and its config are unchanged; Linux settings live in
`desktop/src-tauri/tauri.linux.conf.json`, which Tauri merges over `tauri.conf.json` only when building on Linux
(targets `deb` and `appimage`, no Windows payload, deb dependencies `libwebkit2gtk-4.1-0`, `libgtk-3-0`,
`libayatana-appindicator3-1`).

How it differs from Windows:

- **Data folder**: `$IRIS_DATA_DIR`, else `$XDG_DATA_HOME/iris-local`, else `~/.local/share/iris-local` (same rule as
  `jarvis_core/data_root.py`). The pause/microphone flag files, the emergency-hotkey report and the local sign-in token are
  read and written there.
- **Server**: the app does not ship it. `install.sh` (separate stream) installs the server into the data folder
  (`venv/`, `server/`). When Iris is installed but not answering on `127.0.0.1:8765`, the app runs
  `systemctl --user start iris-server`; if that fails it starts `venv/bin/python server/voice_call_server.py`
  directly, detached (its own process group, so closing the app does not stop it). Same port and API as Windows.
- **Set up**: on Linux the "Set up Iris on this PC" screen (which runs PowerShell on Windows) shows the `bash install.sh`
  instructions instead. `run_setup` and `update_server` refuse on Linux. The state reports `platform: "linux"`.
- **Tray**: the Tauri tray icon needs `libayatana-appindicator3` (a dependency of the .deb). GNOME needs the
  "AppIndicator" extension to show it.
- **Open at sign-in**: the existing autostart plugin writes an XDG autostart `.desktop` file
  (`~/.config/autostart`) with `--minimized`. From an AppImage it points at the AppImage file, so moving it breaks it.
- **Hotkeys**: Ctrl+Alt+Shift+J (emergency stop) and Ctrl+Alt+J (quick ask) are global shortcuts that work on X11 only.
  On Wayland registration fails and the app logs it and carries on; use the tray's Pause instead.
- **Microphone**: only the app's own page is allowed, as on Windows (camera and location refused).

## Build it on Ubuntu 22.04 or newer

```
sudo apt install libwebkit2gtk-4.1-dev libgtk-3-dev libayatana-appindicator3-dev librsvg2-dev patchelf build-essential curl
# Node 22 and Rust (rustup) installed
cd desktop
npm ci
npx tauri build          # picks up tauri.linux.conf.json: deb + appimage
```

Output: `desktop/src-tauri/target/release/bundle/deb/*.deb` and `.../appimage/*.AppImage`.
Install with `sudo apt install ./Iris_*.deb`, then set up the server with `install.sh`.

## CI

There is no GitHub Actions workflow any more. AppVeyor (`appveyor.yml`) is the only CI. Packages are built with
`scripts/linux/build_packages.sh` (see `docs/linux/DESKTOP_INTEGRATION.md`); nothing builds or publishes them in CI yet.

## Verified on Linux (WSL Ubuntu 26.04 with WSLg, AppVeyor Ubuntu 22.04)

- AppVeyor built the `.deb` and AppImage (Tauri, vitest 44 files / 309 tests). Checksums of the downloaded files matched `SHA256SUMS`.
- Both launch under WSLg (use `GDK_BACKEND=x11 DISPLAY=:0`): window "Iris" 1240x820 and a tray icon. The installed `.deb`
  provides `/usr/bin/iris-desktop`, `Iris.desktop` and icons. Removing the package with `apt remove iris` works.
- With no server installed the app shows the Linux "Set up Iris on this PC" screen (run `install.sh`). With the server
  installed it opens the setup wizard at step 1 of 10. Steps 2 to 10 were not walked through.
- `install.sh --yes --install-ollama`: Ollama checksum verified, `iris-ollama` and `iris-server` active, health 200.
- First chat worked end to end (reply "ready"): 102 s cold model load, 1 s warm. It was answered by `qwen3.5:4b`.
  Selecting `qwen3.5:0.8b` is refused with "Choose an approved local model" (not on the approved list).
- "Open at sign-in" is a Settings toggle (same as Windows), so no autostart file exists until it is switched on. The toggle was not tested on Linux.

## Known Linux findings

- User services stop when the last login session ends (no linger). Run `loginctl enable-linger $USER` for a server that stays up.
- One GTK warning about the tray (`gtk_widget_get_scale_factor`) appears under WSLg; not investigated.
- Not tested: real microphone, GPU, hotkeys, tray menu actions, voice calls on a physical Ubuntu desktop.

## Verified (Windows machine)

- `cargo check` and `cargo test` in `desktop/src-tauri` for the default Windows target: pass, no warnings.
- Frontend: `vitest run` (44 files, 309 tests, including a new Linux onboarding test) and `tsc --noEmit` pass.

## Unverified

- The Linux target was not compiled (no `x86_64-unknown-linux-gnu` target here, and WSL has no webkit2gtk without sudo).
  The `cfg(not(windows))` Rust code (data folder, `start_server`, `spawn_direct`, Linux setup state) was only read, not built.
- (Superseded by the section above: the .deb and AppImage were built, installed and launched.) Still untested: hotkeys, microphone permission and
  the systemd/direct server start were never run on a real Ubuntu desktop.
- `tauri.linux.conf.json` merging (including `"resources": null` removing the Windows payload) is expected Tauri v2
  behaviour but untested.
- The `iris-server` unit name and the `venv/bin/python` + `server/voice_call_server.py` layout mirror the Windows layout
  and the plan; they must match what `install.sh` actually creates.
- The Windows installer's `Iris-Server` task, `install.ps1` and NSIS hooks were not touched or re-tested.

## Release tarball

`python scripts/linux/make_tarball.py --out dist-linux` builds `iris-<version>-linux.tar.gz` and a `SHA256SUMS` file from the
committed files (the phone app, website, desktop sources and agent notes are left out). The build is reproducible: the same
commit gives the same bytes. Check the download with `sha256sum -c SHA256SUMS`, unpack it, then run
`iris-<version>/scripts/linux/install.sh`.
