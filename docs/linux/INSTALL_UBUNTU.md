# Install the Iris server on Ubuntu

State of 2026-12-15: phase 2 of Linux support, on branch `linux/installer`. Server only: no speech, no GPU libraries,
no desktop app. Read [LINUX_SUPPORT.md](LINUX_SUPPORT.md) for what works and what is off on Linux.

## Requirements

- Ubuntu 22.04, 24.04 or 26.04 on x86_64, a normal user account (the installer refuses to run as root).
- `curl`, `tar`, `sha256sum` (and `zstd` with `--install-ollama`). If one is missing the installer prints the exact
  `sudo apt install ...` line and stops. It never runs `sudo` itself.
- Python 3.11: the system `python3.11` (with `venv`) is used when present. Otherwise the installer downloads `uv`,
  checks its SHA-256 against the `.sha256` file published with the release, and lets uv install a managed Python 3.11
  into the Iris tools folder. Nothing is installed system-wide.

## Install from a checkout

    git clone <the Iris repository> && cd <it>
    scripts/linux/install.sh --dry-run      # prints every action, changes nothing
    scripts/linux/install.sh                # asks once, then installs
    scripts/linux/install.sh --yes --with-cloud --install-ollama

| Flag | Meaning |
| --- | --- |
| `--dry-run` | Print every action and change nothing. |
| `--yes` | Do not ask for confirmation (required when not run in a terminal). |
| `--with-cloud` | Also install the optional `cloud` extra (the `anthropic` package). |
| `--install-ollama` | Download the official Ollama release tarball from github.com/ollama/ollama, verify its SHA-256, unpack it into the tools folder and run a dedicated listener on `127.0.0.1:11436` (the port the code expects). |
| `--source PATH` | Install from another source folder or a release `.tar.gz` instead of this checkout. |
| `--no-systemd` | Write the unit files but do not enable or start anything. |
| `--no-start` | Enable the service but do not start it now. |

Re-running the installer updates an existing install (it stops the server, replaces the app, reinstalls packages and
starts it again). Your data is not touched.

## Where things go

| What | Where |
| --- | --- |
| Data (chats, settings, pairing) | `~/.local/share/iris-local` (`$XDG_DATA_HOME/iris-local`; `IRIS_DATA_DIR` overrides) |
| Server source | `<data>/app` |
| Python environment | `<data>/venv` |
| uv, managed Python, Ollama | `<data>/tools` |
| Services | `~/.config/systemd/user/iris-server.service`, and `iris-ollama.service` with `--install-ollama` |

The server listens on `127.0.0.1:8765` only, exactly like on Windows. `iris-server.service` runs
`scripts/linux/iris_server.py`, a small Linux launcher: `voice_call_server.main()` still has Windows-only parts, so the
launcher runs the same app with the Linux subset of its start-up. Reach it from a phone through Tailscale (see
`docs/connect/NETWORK_ROUTES.md`).

## Check, pair, logs

    systemctl --user status iris-server
    curl http://127.0.0.1:8765/api/v1/health            # {"ok": true, "api": 1}
    journalctl --user -u iris-server -f
    <data>/venv/bin/python <data>/app/voice_call_server.py --show-pin     # the pairing PIN

Pairing a phone follows `docs/onboarding/ANDROID_FLOW.md`. To start the server at boot instead of at your first
login, run `loginctl enable-linger "$USER"` yourself (the installer only prints this).

Without systemd (WSL without systemd, containers) use `--no-systemd` and start the server by hand with
`<data>/venv/bin/python <data>/app/scripts/linux/iris_server.py`. `IRIS_PORT=18765` moves it to another port.

## Uninstall

    <data>/app/scripts/linux/uninstall.sh [--dry-run] [--yes] [--purge-data]

It stops and disables the units, removes them, and removes the app, venv and tools. It asks before deleting your data;
the default is to keep it (`--yes` keeps it too; only `--purge-data` or answering yes deletes it). Secrets stored in the
keyring are not touched.

## Known limits

- x86_64 only; no speech, GPU or desktop app yet; no `.deb`.
- The checksums come from the same GitHub release as the download: they catch damage and a swapped file, not a
  compromised release. uv also verifies the Python builds it downloads.
- Python packages come from PyPI at the versions allowed by `pyproject.toml` (not the exact `requirements.lock`, which
  is a Windows lock).
- Secrets need a Secret Service (GNOME Keyring). A headless server has none, so API-key features stay off.
- Not tested on a real Ubuntu desktop or with a systemd user session of a real login; see the verification notes in the
  commit history.
