"""Start the Iris server on macOS (what the LaunchAgent runs). Not tried on a real Mac yet: docs/macos/MACOS_SUPPORT.md.

The same server start as on Linux (scripts/linux/iris_server.py: one copy per data folder, 127.0.0.1 only, reminders inside the
server), with macOS notifications and files only this account can read.
"""
import importlib.util
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main():
    os.umask(0o077)
    spec = importlib.util.spec_from_file_location("iris_posix_server", HERE.parent / "linux" / "iris_server.py")
    shared = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shared)  # also puts the app folder on sys.path
    from jarvis_core import macos_system

    return shared.main(mode="macos", toast=macos_system.notify)


if __name__ == "__main__":
    sys.exit(main())
