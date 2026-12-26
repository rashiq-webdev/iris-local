"""Where Iris keeps its data on this machine (standard library only, so any script may import it).

Windows (unchanged): %LOCALAPPDATA%\\OpenJarvisLocal, read from the environment when this module is imported.
Linux: $XDG_DATA_HOME/iris-local, normally ~/.local/share/iris-local.
macOS: ~/Library/Application Support/iris-local (XDG_DATA_HOME is not used there).

IRIS_DATA_DIR overrides all of them (tests and side-by-side runs). When LOCALAPPDATA is set on any system, it is honoured the
same way as on Windows, because the test lab points it at a temporary folder (testing/lab/mock_pc.py).
The Linux and macOS folder names are permanent once anyone installs, so do not rename them. The desktop app
(desktop/src-tauri/src/main.rs, data_folder) and the installers use the same rules: change them together.
"""
import os
import sys
from pathlib import Path

WINDOWS_DIR_NAME = "OpenJarvisLocal"  # compatibility name, see jarvis_core/branding.py
LINUX_DIR_NAME = "iris-local"
MACOS_DIR_NAME = "iris-local"


def data_root():
    override = os.environ.get("IRIS_DATA_DIR")
    if override:
        return Path(override)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        return Path(local) / WINDOWS_DIR_NAME
    if sys.platform == "win32":
        raise KeyError("LOCALAPPDATA")  # same failure as before on a broken Windows profile
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / MACOS_DIR_NAME
    base = os.environ.get("XDG_DATA_HOME")
    return (Path(base) if base else Path.home() / ".local" / "share") / LINUX_DIR_NAME
