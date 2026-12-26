#!/usr/bin/env python3
"""The one place that writes Iris's Linux unit text and autostart entry (standard library only).

install.sh and autostart.sh call this file's command line; tests/test_linux_desktop_integration.py imports the same
functions, so the installer and the tests cannot drift apart.

  unit_gen.py server  --app DIR --venv DIR --tools DIR --data DIR [--data-env] [--extra-rw DIR ...]
  unit_gen.py ollama  --tools DIR
  unit_gen.py desktop --exec PATH [--arg --minimized]
  unit_gen.py paths   --home DIR [--data DIR] [--config DIR]     (every file the installer can create, one per line)
"""
import argparse
import sys
from pathlib import Path

SERVER_PORT = 8765
OLLAMA_PORT = 11436
SERVER_UNIT = "iris-server.service"
OLLAMA_UNIT = "iris-ollama.service"
AUTOSTART_FILE = "iris-desktop.desktop"
# Names earlier builds or the plugin may have written: uninstall removes these too.
LEGACY_AUTOSTART_FILES = ("Iris.desktop", "jarvis-desktop.desktop")

OLLAMA_SETTINGS = {  # mirrors ollama_runtime.SETTINGS (a test keeps them equal)
    "OLLAMA_HOST": f"127.0.0.1:{OLLAMA_PORT}",
    "OLLAMA_NO_CLOUD": "1",
    "OLLAMA_NOPRUNE": "1",
    "OLLAMA_DEBUG_LOG_REQUESTS": "0",
    "OLLAMA_CONTEXT_LENGTH": "4096",
    "OLLAMA_NUM_PARALLEL": "1",
    "OLLAMA_MAX_LOADED_MODELS": "1",
    "OLLAMA_KEEP_ALIVE": "5m",
    "OLLAMA_FLASH_ATTENTION": "1",
    "OLLAMA_KV_CACHE_TYPE": "q8_0",
    "LLAMA_ARG_CACHE_RAM": "512",
}


def _check(value, label):
    value = str(value)
    if not value or any(ch in value for ch in "\n\r%\""):
        raise ValueError(f"{label} must not be empty or contain a line break, a '%' or a double quote: {value!r}")
    return value


def server_unit(app, venv, tools, data, *, data_env=False, extra_rw=()):
    """systemd USER unit for the Iris server. Loopback only (the launcher binds 127.0.0.1 itself), and sandboxed:
    the file system is read-only except the Iris data folder (and any extra folder you list)."""
    app, venv, tools, data = (_check(v, n) for v, n in ((app, "app"), (venv, "venv"), (tools, "tools"), (data, "data")))
    writable = [data, *(_check(p, "extra-rw") for p in extra_rw)]
    lines = [
        "[Unit]",
        "Description=Iris server (private AI agent, listens on 127.0.0.1 only)",
        f"Documentation=file://{app}/docs/linux/DESKTOP_INTEGRATION.md",
        f"After=network.target {OLLAMA_UNIT}",
        "",
        "[Service]",
        "Type=simple",
        f"WorkingDirectory={app}",
        f'ExecStart="{venv}/bin/python" "{app}/scripts/linux/iris_server.py"',
        "Environment=PYTHONUNBUFFERED=1",
        f"Environment=PATH={tools}/ollama/bin:{venv}/bin:/usr/local/bin:/usr/bin:/bin",
    ]
    if data_env:
        lines.append(f'Environment="IRIS_DATA_DIR={data}"')
    lines += [
        "Restart=on-failure",
        "RestartSec=5",
        "# Hardening. The file system is read-only except the paths below; widen ReadWritePaths only on purpose.",
        "NoNewPrivileges=true",
        "PrivateTmp=true",
        "ProtectSystem=strict",
        "ReadWritePaths=" + " ".join(f'"{p}"' for p in writable),
        "ProtectKernelTunables=true",
        "ProtectKernelModules=true",
        "ProtectControlGroups=true",
        "RestrictSUIDSGID=true",
        "LockPersonality=true",
        "",
        "[Install]",
        "WantedBy=default.target",
        "",
    ]
    return "\n".join(lines)


def ollama_unit(tools):
    """The dedicated Ollama listener (127.0.0.1:11436 only). Not sandboxed with ProtectSystem: Ollama writes its model
    store under the home folder, which a strict sandbox would block."""
    tools = _check(tools, "tools")
    lines = [
        "[Unit]",
        f"Description=Iris dedicated Ollama listener (127.0.0.1:{OLLAMA_PORT} only)",
        "After=network.target",
        "",
        "[Service]",
        "Type=simple",
        f'ExecStart="{tools}/ollama/bin/ollama" serve',
        "# The same settings as ollama_runtime.SETTINGS.",
        *(f"Environment={key}={value}" for key, value in OLLAMA_SETTINGS.items()),
        "Restart=on-failure",
        "RestartSec=5",
        "NoNewPrivileges=true",
        "PrivateTmp=true",
        "",
        "[Install]",
        "WantedBy=default.target",
        "",
    ]
    return "\n".join(lines)


def _desktop_exec_quote(text):
    # Desktop Entry spec: quote an argument containing a space or reserved character, escaping " ` $ \ inside it.
    if text and not any(ch in text for ch in ' \t\n"\'\\><~|&;$*?#()`'):
        return text
    escaped = "".join("\\" + ch if ch in '"`$\\' else ch for ch in text).replace("%", "%%")
    return f'"{escaped}"'


def desktop_entry(exec_path, args=("--minimized",)):
    """The XDG autostart entry ('Start with my computer'). Written only when the user opts in."""
    _check(exec_path, "exec")
    command = " ".join(_desktop_exec_quote(part) for part in (exec_path, *args))
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        "Version=1.0",
        "Name=Iris",
        "Comment=Iris in the tray (started because you turned on Start with my computer)",
        f"Exec={command}",
        "Icon=iris-desktop",
        "Terminal=false",
        "StartupNotify=false",
        "X-GNOME-Autostart-enabled=true",
        "",
    ])


def data_dir(home, environ=None):
    env = environ or {}
    if env.get("IRIS_DATA_DIR"):
        return Path(env["IRIS_DATA_DIR"])
    return Path(env.get("XDG_DATA_HOME") or Path(home) / ".local" / "share") / "iris-local"


def installed_paths(home, environ=None):
    """Every path install.sh, autostart.sh and the in-app switch can create (folders and files), most specific first.
    uninstall.sh must remove all of them except the data folder's own content (kept unless purged)."""
    env = environ or {}
    data = data_dir(home, env)
    config = Path(env.get("XDG_CONFIG_HOME") or Path(home) / ".config")
    program = [data / part for part in ("app", "app.new", "app.old", "app.prev", "app.swap", "updates", "venv", "tools", "install.json")]
    units = [config / "systemd" / "user" / name for name in (SERVER_UNIT, OLLAMA_UNIT)]
    autostart = [config / "autostart" / name for name in (AUTOSTART_FILE, *LEGACY_AUTOSTART_FILES)]
    return {"program": program, "units": units, "autostart": autostart, "data": data}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="what", required=True)
    server = sub.add_parser("server")
    for name in ("app", "venv", "tools", "data"):
        server.add_argument(f"--{name}", required=True)
    server.add_argument("--data-env", action="store_true")
    server.add_argument("--extra-rw", action="append", default=[])
    ollama = sub.add_parser("ollama")
    ollama.add_argument("--tools", required=True)
    desktop = sub.add_parser("desktop")
    desktop.add_argument("--exec", required=True, dest="exec_path")
    desktop.add_argument("--arg", action="append", default=None)
    paths = sub.add_parser("paths")
    paths.add_argument("--home", required=True)
    paths.add_argument("--data")
    paths.add_argument("--config")
    args = parser.parse_args(argv)
    try:
        if args.what == "server":
            text = server_unit(args.app, args.venv, args.tools, args.data, data_env=args.data_env, extra_rw=args.extra_rw)
        elif args.what == "ollama":
            text = ollama_unit(args.tools)
        elif args.what == "desktop":
            text = desktop_entry(args.exec_path, tuple(args.arg) if args.arg else ("--minimized",))
        else:
            env = {k: v for k, v in (("IRIS_DATA_DIR", args.data), ("XDG_CONFIG_HOME", args.config)) if v}
            found = installed_paths(args.home, env)
            text = "\n".join(str(p) for key in ("program", "units", "autostart") for p in found[key]) + "\n"
    except ValueError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
