"""Platform abstraction for desktop automation (docs/linux/PLATFORM_LAYER.md).

    from jarvis_core import desktop_platform as desktop   # jarvis_core.desktop_platform, not the standard-library `platform`
    image = desktop.get_platform().capture.grab()

get_platform() picks the adapter from sys.platform: Windows wraps the existing code, Linux is fail-closed stubs behind the
experimental flags linux_capture / linux_input / linux_a11y, anything else refuses everything.
"""
import sys

from .base import (Capture, Clipboard, Elements, Input, NotAvailableHere, Platform, SystemControls)

__all__ = ["get_platform", "NotAvailableHere", "Platform", "Capture", "Elements", "Input", "Clipboard", "SystemControls"]

LINUX_FLAGS = ("linux_capture", "linux_input", "linux_a11y", "linux_wayland")


def _flags():
    try:
        from .. import state
        settings = state.load_settings()
        return {name: bool(settings.get(name)) for name in LINUX_FLAGS}
    except Exception:  # noqa: BLE001 - settings unreadable: every flag stays off
        return {name: False for name in LINUX_FLAGS}


def get_platform(platform=None, flags=None, env=None, server_factory=None):
    """The adapter for `platform` (default sys.platform). `flags` (default: the saved settings), `env` (default: os.environ)
    and `server_factory` (tests) only matter on Linux."""
    platform = sys.platform if platform is None else platform
    if platform == "win32":
        from . import windows
        return windows.build()
    if platform.startswith("linux"):
        from . import linux
        return linux.build(_flags() if flags is None else flags, env, server_factory)
    from . import unsupported
    return unsupported.build()
