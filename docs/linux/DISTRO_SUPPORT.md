# Linux distribution support

State of 2026-12-17, branch `feat/linux-distros`. Nothing here is released. The only thing ever run is Ubuntu under
WSL (server, installer, tests; no microphone, no desktop session, no GPU). Every other row is **untested**.

The code: [`jarvis_core/linux_distro.py`](../../jarvis_core/linux_distro.py) (pure: reads `/etc/os-release`, maps to a
family, holds the package table) and [`scripts/linux/install.sh`](../../scripts/linux/install.sh). Neither installs a
package. The installer **prints** the command for your package manager and you run it with your own `sudo`.

## What the installer does per machine

| Situation | Result |
|---|---|
| Ubuntu 22.04 / 24.04 / 26.04, x86_64, glibc | proceeds (the tested target) |
| Any other Ubuntu release | refuses; `--allow-untested` to go on |
| Debian, Fedora, Arch, openSUSE families and derivatives (Mint, Pop!_OS, Rocky, Manjaro ...) | refuses with a message; `--allow-untested` to go on, marked UNTESTED |
| Alpine or any musl libc | always refuses: Iris's Python wheels and the Ollama release are built for glibc |
| aarch64 / arm64, 32-bit, anything not x86_64 | always refuses; says only x86_64 is supported (uv and Ollama downloads and some wheels are chosen for x86_64) |
| NixOS | always refuses: declarative, no package command can be printed |
| Unknown ID | always refuses |
| WSL | allowed, adds a note (no microphone or desktop; systemd only if enabled) |

`--yes` behaves as before (skips the "Continue?" question). Python: Iris pins exactly 3.11 (`pyproject.toml`). System
`python3.10`, `3.12` and `3.13` are detected and reported but **not used**; without a working `python3.11` the installer
fetches a managed 3.11 with uv, as before.

## Support matrix

| Distro | Status | Evidence |
|---|---|---|
| Ubuntu 22.04, 24.04 | **target**; server + installer run in WSL | WSL Ubuntu only. Not on a real desktop |
| Ubuntu 26.04 | allowed by the installer, **untested** | none |
| Debian 12 | untested | os-release parsing unit-tested only |
| Linux Mint, Pop!_OS, other Ubuntu derivatives | untested | parsed as the debian family (unit-tested); Pop!_OS and Mint desktop sessions never run |
| Fedora 40 | untested | parsing only; names from memory |
| Arch / Manjaro | untested | parsing only |
| openSUSE Tumbleweed / Leap | untested | parsing only; several names uncertain |
| NixOS | not supported | refused by design |
| Alpine (musl) | not supported | refused by design |
| aarch64 (any distro) | not supported | refused by design |
| WSL (Ubuntu) | server only | the one real run |

"Parsing only" means the unit tests feed a `/etc/os-release` written from memory and check the family and the
printed command. No real machine of that distro was available.

## Package table (what Iris would want, by family)

Source of truth: `PACKAGES` in `linux_distro.py`. Sure = a well known, stable name. **Memory** = written from memory,
confirm on a real machine before relying on it. None were checked against a repository.

| Need | Debian / Ubuntu | Fedora | Arch | openSUSE |
|---|---|---|---|---|
| curl, tar, coreutils (sha256sum), zstd | same names | same | same | same (all sure) |
| Python venv | python3-venv (sure; 3.11 on 22.04 is `python3.11-venv`) | python3 (sure) | python (sure) | python3-base (**memory**) |
| pip | python3-pip | python3-pip | python-pip | python3-pip (**memory**) |
| libX11 / libXtst / libXrandr | libx11-6 / libxtst6 / libxrandr2 (sure) | libX11 / libXtst / libXrandr (sure) | libx11 / libxtst / libxrandr (sure) | libX11-6 / libXtst6 / libXrandr2 (**memory**) |
| clipboard | xclip, wl-clipboard (sure) | same (sure) | same (sure) | same (xclip, wl-clipboard sure) |
| volume, PipeWire (`wpctl`) | wireplumber (sure) | wireplumber (sure) | wireplumber (sure) | wireplumber (**memory**) |
| volume, PulseAudio (`pactl`) | pulseaudio-utils | pulseaudio-utils | libpulse | pulseaudio-utils (sure) |
| playerctl | playerctl | playerctl | playerctl | playerctl (**memory**) |
| xdotool | **not needed** | | | |
| AT-SPI accessibility | at-spi2-core (sure on all four) | | | |
| Secret Service | gnome-keyring (sure on all four) | | | |
| WebKitGTK 4.1 (desktop app) | libwebkit2gtk-4.1-0 (sure; needs Ubuntu 22.04+/Debian 12+) | webkit2gtk4.1 | webkit2gtk-4.1 | libwebkit2gtk-4_1-0 (**memory**) |
| Tray indicator | libayatana-appindicator3-1 | libayatana-appindicator-gtk3 (**memory**) | libayatana-appindicator | libayatana-appindicator3-1 (**memory**) |
| ffmpeg | ffmpeg | ffmpeg-free (full ffmpeg is in RPM Fusion, third party) | ffmpeg | ffmpeg (**memory**; full codecs from Packman; versioned name such as ffmpeg-7 likely) |
| espeak | espeak-ng | espeak-ng | espeak-ng | espeak-ng (sure) |
| desktop pop-ups (`notify-send`) | libnotify-bin (sure) | libnotify (sure) | libnotify (sure) | libnotify-tools (**memory**) |
| portaudio | libportaudio2 | portaudio | portaudio | libportaudio2 (**memory**) |

Install commands printed: `sudo apt install ...`, `sudo dnf install ...`, `sudo pacman -S --needed ...`,
`sudo zypper install ...`. The managers' flags are standard, but none were run.

## Checklist for a real machine (owner or contributor)

Run as a normal user, never root. Use a throwaway VM or spare account, with a temp `IRIS_DATA_DIR`. Record the distro,
version, desktop, session type (X11 or Wayland) and the result of each step.

1. `cat /etc/os-release; uname -m; ldd --version | head -1` (x86_64 and glibc expected).
2. `python3 jarvis_core/linux_distro.py` prints the family and status. Does the family match reality?
3. `python3 jarvis_core/linux_distro.py missing` prints a command. Is every package name in it **real** in your
   repository (`apt-cache policy`, `dnf info`, `pacman -Si`, `zypper info`)? Note each wrong or renamed name.
4. `scripts/linux/install.sh --dry-run --allow-untested`: reads sensibly, changes nothing (`ls ~/.local/share` before and after).
5. Run the printed package command yourself, then `scripts/linux/install.sh --allow-untested --yes`.
6. `curl http://127.0.0.1:8765/api/v1/health` answers 200; `systemctl --user status iris-server`.
7. Pair a phone or open the chat; send one message.
8. On an X11 session: screenshot, clipboard, volume, media key tools. On Wayland: confirm Iris says screen and input are unavailable.
9. `scripts/linux/uninstall.sh --dry-run`, then for real; confirm data is kept unless you chose otherwise.
10. Send results (this file's table rows, with corrections) so a row can move from untested to tested.

A row becomes "tested" only after steps 1 to 9 pass on a real machine, with the release number recorded.

## Free CI plan (a document only; nothing is configured)

GitHub Actions is billing-locked, so nothing runs there. Candidates for free runners, not yet signed up for or set up:
AppVeyor (has Linux and Ubuntu images, free for open source), Cirrus CI (container-based, free for public repos),
Codeberg/Woodpecker or SourceHut builds (public projects). Their current free limits must be checked before relying on
any of them.

What a pipeline would run, in order of value:

1. Pure unit tests: `tests.test_linux_distro`, `tests.test_linux_installer`, `tests.test_linux_update`, `tests.test_linux_system` on Python 3.11.
2. `bash -n` and `install.sh --dry-run --allow-untested` inside one container per family (ubuntu:22.04, ubuntu:24.04,
   debian:12, fedora:40, archlinux, opensuse/tumbleweed, alpine to confirm the musl refusal), with the container's real
   `/etc/os-release`. This replaces the from-memory fixtures with real ones.
3. In each container, verify the printed package names exist: `apt-cache show`, `dnf info`, `pacman -Si`, `zypper info`
   (read-only queries, no install). This is the check that turns "memory" names into "sure".
4. Optionally, a real non-dry install in a container with `--no-systemd` and a health check (needs network for uv and PyPI).

Not covered by any CI: desktop sessions, Wayland, microphone, GPU, tray, Secret Service. Those need a real machine.

## Not done

- No distro other than Ubuntu (in WSL) was run. No package name was verified.
- `install.sh` still installs only the server; the optional tools are suggested, never installed.
- Wayland support, aarch64 and musl are not planned here.
