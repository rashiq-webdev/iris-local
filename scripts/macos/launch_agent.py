"""The one place that writes Iris's LaunchAgent, the file that starts the server when you sign in to the Mac (standard library
only). install.sh calls it; tests/test_macos_installer.py checks the same function.

  launch_agent.py write --app DIR --venv DIR --tools DIR --data DIR --out FILE [--data-env]
"""
import argparse
import os
from pathlib import Path
import plistlib
import tempfile

LABEL = "local.iris.server"
FILE = f"{LABEL}.plist"


def agent(app, venv, tools, data, *, data_env=False):
    """The launchd job, as a dict. The server binds 127.0.0.1 by itself; nothing here opens a port.

    KeepAlive/SuccessfulExit=false: started again after a crash, not after a clean stop. launchd waits 10 seconds between starts.
    PATH: launchd gives a job almost none, and Iris looks for Ollama, git and Tailscale. TAILSCALE_BE_CLI: see macos_system."""
    for value in (app, venv, tools, data):
        if not os.path.isabs(value) or any(ord(char) < 32 for char in value):
            raise ValueError(f"Not a full, plain path: {value!r}")
        if ":" in value:
            raise ValueError(f"The path must not contain ':' (it separates the parts of PATH): {value!r}")
    environment = {
        "PATH": f"{tools}/ollama:{venv}/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        "PYTHONUNBUFFERED": "1",
        "PYTHONUTF8": "1",
        "TAILSCALE_BE_CLI": "1",
    }
    if data_env:
        environment["IRIS_DATA_DIR"] = data
    return {
        "Label": LABEL,
        "ProgramArguments": [f"{venv}/bin/python", f"{app}/scripts/macos/iris_server.py"],
        "WorkingDirectory": app,
        "EnvironmentVariables": environment,
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "Umask": 0o077,
        "StandardOutPath": f"{data}/logs/server.log",
        "StandardErrorPath": f"{data}/logs/server.log",
    }


def write(target, job):
    """Whole file or nothing, readable by this account only (launchd refuses a file others can write)."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    handle, staged = tempfile.mkstemp(dir=target.parent, prefix=f".{LABEL}.")
    try:
        with os.fdopen(handle, "wb") as stream:
            plistlib.dump(job, stream)
        os.chmod(staged, 0o600)
        os.replace(staged, target)
    finally:
        Path(staged).unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="what", required=True)
    writer = sub.add_parser("write")
    for name in ("app", "venv", "tools", "data", "out"):
        writer.add_argument(f"--{name}", required=True)
    writer.add_argument("--data-env", action="store_true")
    args = parser.parse_args(argv)
    write(args.out, agent(args.app, args.venv, args.tools, args.data, data_env=args.data_env))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
