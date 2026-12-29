# Iris Connect on Linux: audit

State of 2026-12-16, branch `feat/connect-linux-audit`. Evidence labels: **unit-test** (`tests/test_connect_linux.py`, runs on
Windows and in WSL Ubuntu, Python 3.11), **WSL** (probe run in WSL Ubuntu, no desktop, no phone, no GPU, no mic),
**code-read** (read, not executed on Linux), **not verified** (needs a real phone or a real Ubuntu desktop).
Nothing here was run against a real phone. Nothing was paired. No service was started.

Status words: works / off on purpose / fail-closed (refuses with a message) / untested.

| Feature | Files | Windows | Linux today | Evidence | What must change | Needs real hardware |
|---|---|---|---|---|---|---|
| Pairing (C1, signed identity, EC P-256) | connect_pairing, connect_identity | Works | Works (pure Python + `cryptography`; trust key sealed via Secret Service, no keyring = stays off) | WSL: imports, 22 pairing tests pass | none for code | Real phone pairing over Tailscale |
| Tailscale transport | remote_access, livekit_server | `tailscale.exe` in Program Files or PATH | `remote_access._tailscale()` finds `tailscale` on PATH (works). `livekit_server.node_ip()` only looks in `C:\Program Files`: falls back to 127.0.0.1 (wrong). Setup hints point at `.ps1` scripts | code-read | `node_ip` should use `shutil.which("tailscale")`; STEPS text per OS (not my files, reported) | Real tailnet, Ubuntu `tailscaled` |
| Home network listener (connect_lan) | connect_lan | TLS + private-address check; "Private" network category via PowerShell | **Bug fixed**: in WSL `powershell.exe` ran through interop and returned the Windows host's networks. Now returns no home addresses on Linux, so the listener has nothing to bind: fail-closed | unit-test, WSL (before: leaked 192.168.x host address) | Linux home-network check (NetworkManager `nmcli -t -f DEVICE,CONNECTION`, or treat only an owner-listed interface/subnet as home) | Real LAN, real NetworkManager |
| WireGuard VPN listener (C-VPN) | connect_vpn, remote_alt | Listener answers on the tunnel address; `remote_alt` manages the `WireGuardTunnel$` service via `sc.exe` | The listener itself is portable (socket probe, certs, ASGI checks): 45 tests pass in WSL (1 skip). Tunnel management reports `missing` (no crash). Tunnel is owner-managed with `wg-quick`/NetworkManager | WSL tests | Optional: `wg-quick@iris-phone` systemd status check in `remote_alt` | Real WireGuard tunnel + phone |
| File sharing (C5) | connect_files, server/files.py | Works (Windows private-folder fence, Recycle Bin) | **On since 2026-12-24 for folders inside the home folder** (tests run in WSL, no real phone). Before that `check_share_root` refused. Hardening added: `shares()` now returns `[]` on Linux, so a share record copied from a Windows settings file is never served (previously `resolve()` would have served it behind a Windows-only fence). `delete()` raised AttributeError (`ctypes.windll`): now PermissionError | unit-test | Design below. Not enabled | Real Ubuntu home with dotfiles, mounts |
| Clipboard sync (C7) | connect_clipboard, api_v1 | pywin32, history/cloud opt-out formats, sequence number | **Fail-closed.** `read_pc`/`write_pc`/`sequence` raised `ModuleNotFoundError` (a 500 on the read route); now `OSError("Clipboard sync is not available on Linux yet.")` (routes answer 409). Watcher never starts | unit-test, WSL | See design below (needs a tool: `wl-clipboard` or `xclip`, no sensitive-flag equivalent) | Real X11 and Wayland session |
| Open link on PC / media keys (C9) | connect_continuity | `os.startfile`, `keybd_event` | Links: `xdg-open` (argv list, after `check_url`; without it a clear refusal). Media keys: fail-closed with OSError and message, routes answer 409 | unit-test only (links not yet tried on a real Linux desktop) | `playerctl` or MPRIS D-Bus for the media keys | Real desktop |
| Send PC file to phone (outbox) | connect_continuity.outbox_add | Path rules, no links | Path logic is portable; uses `PureWindowsPath`/drive anchors in places; not exercised on Linux | code-read | Review `outbox_add` for Linux roots | Real phone |
| Notifications, calls and replies (C6, C9) | connect_notifications, connect_calls | Memory-only feeds; optional Windows toast (`notify.py` uses `winsound`, PowerShell) | Feeds and call state work (tests pass in WSL). Toast: `import notify` fails on `winsound`, caught inside the thread, so no toast, no crash. Toast is off by default | WSL tests | `notify.py` Linux branch: `notify-send` (libnotify) | Real desktop, real phone |
| Phone battery toast | connect_continuity | Windows toast | Same as above: silently none | code-read | same | same |
| Phone camera/mic to PC, PC mic/camera to phone | server/mic.py, camera.py, cam_stream, audio_stream | WASAPI/DirectShow, native `jarvis-audio.exe` | Refused: lock detection returns "unknown" on Linux, the route needs a definite "not locked". Message said "Windows session"; now says Linux lock detection is missing. Camera listing uses DirectShow, returns none | unit-test (message), code-read | Lock state via `loginctl show-session -p LockedHint`; V4L2 and PipeWire/PulseAudio capture | Real mic, real camera |
| Input sharing (C11) | connect_input, server/input_share.py, input_capture_win | Windows hooks, emergency hotkey | Protocol layer (`connect_input`, frames) is portable: 13 tests pass in WSL. Capture helper exits on non-Windows. **Fixed**: `start` now answers 409 "not available on Linux" right away instead of opening a session and sending "start" to the phone first | unit-test, WSL | X11: XInput2/XTest; Wayland: no global capture without portal (libei/RemoteDesktop portal, user consent). New helper, feature-flagged | Real X11 and Wayland |
| Extended display (C12) and Privacy Mode (C4) | extended_display, display_topology, privacy_mode | Virtual display driver, DisplayConfig, COM audio mute | Fail-closed: `support()` and `status()` return `supported: false` with a reason (WSL probe). `turn_on` raises RuntimeError. `_endpoint_mute` raised AttributeError, now OSError. File lock uses `fcntl` on Linux (already) | unit-test, WSL | No Linux equivalent planned: Wayland cannot hide the physical screen safely. Keep Windows-only and say so in the app | n/a |
| Remote screen view and control | remote_screen, screen routes, video_stream | GDI/DXGI capture, `jarvis-video.exe` | Not audited in depth: `video_stream` uses `ctypes.windll` and `.exe` workers. Treat as off | code-read | X11: capture via `mss`/XShm; Wayland: PipeWire portal. Owned by the capture lane | Real desktop |
| Phone screen on PC (mirror, C8) | connect_mirror | Pure relay | Portable (asyncio), its test file is skipped on Linux by a blanket marker, not because it fails | code-read | Remove the skip marker after a WSL run (not done: outside this lane's tests) | Real phone |
| Input watch / emergency stop (E-stop for remote input) | input_watch | Low-level hooks | `Watcher.start()` returns False on Linux (no hooks) | WSL | Any Linux input feature must ship with its own kill switch first | Real desktop |

## What changed (all fail-closed, none enables a feature)

- `connect_clipboard`: `OSError` with a clear message on Linux; no watcher thread.
- `connect_files`: `delete()` refuses on Linux (sharing itself is on, see the design below).
- `connect_lan`: never runs `powershell.exe` on Linux or in WSL.
- `privacy_mode._endpoint_mute`: `OSError` instead of `AttributeError`.
- `input_share.start`: immediate 409 on Linux.
- `mic._environment`: Linux-specific message.

## Design: file sharing on Linux (enabled 2026-12-24 for folders in the home folder; rules 1-4 and 6 done, delete still off)

Today's check is an allow-by-default fence of Windows private folders. Linux needs the opposite: an allow-list.

1. The owner picks a folder; it must be under `$HOME` or an owner-confirmed mount, canonical (`realpath`), no symlink on the path, not a mount point of another user, same filesystem device as the root for every file (`st_dev`), checked on every access.
2. Deny anywhere in `$HOME`: any dot-component (`.ssh`, `.gnupg`, `.config`, `.local/share/keyrings`, `.mozilla`, browser profiles), `~/.local/share/iris-local` and the Iris config dirs (`state.ROOT`), snap/flatpak app data (`~/snap`, `~/.var`), `Trash`.
3. Deny outside `$HOME`: `/etc /proc /sys /dev /run /boot /root /var /usr /bin /sbin /lib*`, `/mnt/c` (WSL Windows drives) and other users' homes.
4. Open with `O_NOFOLLOW` and fstat after open (no check-then-use race); uploads never set the executable bit, never create files starting with a dot.
5. Delete uses `gio trash` (as the file tools already do); no trash tool means no delete.
6. Tests: a path-matrix test (dotfiles, symlink escape, bind mount, `/proc/self/root`, `..`) run in WSL before the gate in `check_share_root` and `shares()` is lifted.

## Design: clipboard on Linux (not enabled)

Needs a command-line tool (`wl-paste`/`wl-copy` for Wayland, `xclip` for X11): a new dependency, so it stays off. Gaps even with it: no sequence number (poll and hash), no standard "password manager marked private" flag (KeePassXC sets `x-kde-passwordManagerHint` on Wayland and X11), so sensitive detection is text heuristics plus that hint. Wayland also blocks background clipboard reads for non-focused clients on some compositors. Ship only behind a feature flag after a real-session test.

## Not verified anywhere

Pairing against a real phone, Tailscale/WireGuard on real Ubuntu, LAN listener on a real LAN, any hardware path. WSL has no desktop session, so X11/Wayland behaviour is unknown.

## Open items for other lanes

`livekit_server.node_ip` Windows-only Tailscale path; `notify.py` imports `winsound` at top level; `remote_access` setup text points at PowerShell scripts; blanket Windows-only skip in `tests/test_connect_mirror.py`, `test_connect_files.py`, `test_connect_clipboard.py`, `test_privacy_mode.py`.
