"""Which Linux display server is running: X11, Wayland or none. Pure environment reading, no system calls.

Wayland is detected so the X11 backends never pretend to work there: XWayland shows only X11 windows (the rest of the
screen comes back empty), and synthetic input is not delivered to native Wayland windows. The honest answer is the
portal path (docs/linux/WAYLAND_DESIGN.md), behind the flag linux_wayland (wayland.py, portal.py)."""
import os

from .base import NotAvailableHere

WAYLAND_MESSAGE = ("This is a Wayland session. Screen capture and input on Wayland need the xdg-desktop-portal "
                   "ScreenCast / RemoteDesktop permission, which is not implemented yet (docs/linux/WAYLAND_DESIGN.md). "
                   "Log in with an X11 session (\"Ubuntu on Xorg\") to use Iris's screen and input features, or turn on the "
                   "experimental flag linux_wayland to try the portal backends.")


def detect_session(env=None):
    """{"type": "x11" | "wayland" | "none", "display": str, "wayland_display": str, "xdg_session_type": str}"""
    env = os.environ if env is None else env
    declared = (env.get("XDG_SESSION_TYPE") or "").strip().lower()
    wayland_display = (env.get("WAYLAND_DISPLAY") or "").strip()
    display = (env.get("DISPLAY") or "").strip()
    if declared == "wayland" or (wayland_display and declared != "x11"):
        kind = "wayland"
    elif display:
        kind = "x11"  # includes an explicit XDG_SESSION_TYPE=x11, a private Xvfb, and an unset type with DISPLAY
    else:
        kind = "none"
    return {"type": kind, "display": display, "wayland_display": wayland_display, "xdg_session_type": declared}


def require_x11(env=None):
    """The X11 display name to connect to, or NotAvailableHere saying why not (Wayland / no display)."""
    session = detect_session(env)
    if session["type"] == "wayland":
        raise NotAvailableHere(WAYLAND_MESSAGE)
    if session["type"] == "none":
        raise NotAvailableHere("No display: DISPLAY is not set, so there is no X11 screen to use")
    return session["display"]
