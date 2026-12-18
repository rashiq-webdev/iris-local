# Linux desktop integration: tray, autostart, systemd, packages, uninstall

State of 2026-12-17, branch `feat/linux-desktop-integration` (lane S4). Evidence labels: **verified** = run here and
passed; **not verified** = written and reviewed, never run on the real thing.

## What the pieces are

| Piece | Where | Written by |
| --- | --- | --- |
| Server service (systemd USER unit) | `~/.config/systemd/user/iris-server.service` | `install.sh`, text from `scripts/linux/unit_gen.py` |
| Ollama listener (only with `--install-ollama`) | `~/.config/systemd/user/iris-ollama.service` | same |
| "Start with my computer" entry | `~/.config/autostart/iris-desktop.desktop` | the Settings switch, or `scripts/linux/autostart.sh enable`, or `install.sh --with-autostart` |
| Server files | `$IRIS_DATA_DIR`, else `${XDG_DATA_HOME:-~/.local/share}/iris-local`: `app`, `venv`, `tools`, `install.json` (+ `app.prev`, `updates`) | `install.sh` |
| Desktop app | `/usr/bin/iris-desktop` (the `.deb`) or an AppImage | `.deb` / your own copy |

`unit_gen.py` is the single source of the unit and `.desktop` text (the old `templates/*.in` files are gone). The
installer calls its command line and `tests/test_linux_desktop_integration.py` imports the same functions, so they cannot
disagree.

## Tray

The Tauri app builds its tray in `desktop/src-tauri/src/main.rs` (Cargo feature `tray-icon`; there is no `trayIcon` block in
`tauri.conf.json` because the menu is built in code). On Linux the tray needs `libayatana-appindicator3-1` at run time
(a `depends` entry of the `.deb`; AppImage bundles it when present at build). Stock GNOME shows no tray icon unless the
AppIndicator extension is on: the `.deb` *recommends* `gnome-shell-extension-appindicator`. KDE, XFCE, Cinnamon and MATE
show it directly. Closing the window hides to the tray, so without a visible tray use the app launcher to bring it back.

## Start with my computer (opt-in, reversible)

Never on by default. Nothing enables it during install, update or first run.

- In the app: Settings, PC, "Open at sign-in". The switch calls the autostart plugin, which on Linux writes
  `iris-desktop.desktop` (the plugin is registered with the name `iris-desktop` on Linux only; Windows/macOS keep their
  existing registration). The entry runs `iris-desktop --minimized`, so it starts in the tray.
- From a shell: `scripts/linux/autostart.sh enable [--exec PATH]`, `disable`, `status` (`--dry-run` prints without writing).
- At install: `install.sh --with-autostart [--autostart-exec PATH]`.
- From an AppImage the entry points at the AppImage file; moving the file breaks it (run `disable`, then enable again).
- `uninstall.sh` removes the entry (and the older names `Iris.desktop`, `jarvis-desktop.desktop`). It never touches other
  apps' entries.

## The systemd user service

```
NoNewPrivileges=true   PrivateTmp=true   ProtectSystem=strict   ReadWritePaths="<Iris data dir>"
ProtectKernelTunables/Modules/ControlGroups=true   RestrictSUIDSGID=true   LockPersonality=true
```

- Loopback only: the launcher binds `127.0.0.1:8765` itself (checked by tests); the unit adds no listener and no `0.0.0.0`.
- `ProtectSystem=strict` makes the whole file system read-only for the server except the data folder. **Trade-off:** a
  server feature that writes elsewhere (for example the agent saving into `~/Documents`) will fail with "read-only file
  system". Add folders on purpose: `unit_gen.py server ... --extra-rw "$HOME/Documents/Iris"` (regenerate the unit and
  `systemctl --user daemon-reload`). Not yet exercised against every server feature: treat a "read-only file system" error as
  a reason to widen `ReadWritePaths`, not as a bug elsewhere.
- The Ollama unit is only `NoNewPrivileges` + `PrivateTmp`: Ollama writes its model store in the home folder.
- Starting at boot before you log in is still the separate, optional `loginctl enable-linger`.

## Packages (.deb and AppImage)

`desktop/src-tauri/tauri.linux.conf.json` (merged over `tauri.conf.json` only when building on Linux) sets targets
`deb` and `appimage`, category `Utility`, identifier `local.jarvis.desktop` (from the base config), the PNG icon set
(32, 128, 128@2x, 512) and deb `depends`: `libwebkit2gtk-4.1-0`, `libgtk-3-0`, `libayatana-appindicator3-1`; `recommends`
`gnome-shell-extension-appindicator`.

```
scripts/linux/build_packages.sh --check      # what is missing, and the apt line for you to run
scripts/linux/build_packages.sh --dry-run    # the commands, nothing run
scripts/linux/build_packages.sh              # npm ci, tauri build --bundles deb,appimage, copy to dist-linux/, SHA256SUMS
```

It never signs (signing variables are unset) and never publishes; output stays in `dist-linux/`.
Build dependencies (Ubuntu 22.04+): `sudo apt install libwebkit2gtk-4.1-dev libgtk-3-dev libayatana-appindicator3-dev
librsvg2-dev patchelf build-essential curl pkg-config`, plus Node 22 and Rust (rustup).

## Uninstall completeness

`unit_gen.installed_paths()` lists every path the installer, the autostart entry and the units can create. The tests fill
a temporary HOME with all of them (default folders, and custom `IRIS_DATA_DIR` / `XDG_CONFIG_HOME`), run `uninstall.sh --yes`
and check: all removed, chats/settings kept, other apps' autostart and unit files untouched; with `--purge-data` the data
folder goes too; `--dry-run` removes nothing. Not removed on purpose: the data folder (unless purged) and Secret Service
entries. The desktop app package itself is removed with `sudo apt remove iris`.

## Verified and not verified

Verified (2026-12-17): Python/config/string tests on Windows and the same plus bash behaviour in WSL Ubuntu with temp HOMEs;
`systemd-analyze --user verify` on the generated units (WSL, systemd 259, temp HOME, dummy executables); `cargo check
--offline` of the desktop crate on Windows.

Not verified: the Linux-only `app_name("iris-desktop")` branch was not compiled (Windows build skips it); no `.deb` or
AppImage was built in this lane (WSL lacks node, cargo, pkg-config, patchelf, a C compiler and the `-dev` libraries; needs
`sudo apt install build-essential patchelf pkg-config libwebkit2gtk-4.1-dev libgtk-3-dev libayatana-appindicator3-dev
librsvg2-dev` plus Node 22 and rustup); the hardened unit was not started under a real `systemd --user` against a live
server; the tray was not seen on a real desktop; autostart was not tested through a real login.
