"""Privacy Mode (Jarvis Connect C4): while the owner controls the PC from the phone, the PC's own screens show
nothing, because they are detached, with only the signed virtual monitor active (display_topology). Never a black
overlay, never "monitor off" presented as privacy.

- Supported only when the virtual monitor of the signed Virtual Display Driver is present; otherwise status() says
  unsupported and why, and turning it on is refused.
- On: the layout change is temporary (never saved). It is checked afterwards and undone if a physical screen is still
  on. A recovery journal records it, and a separate watchdog process (privacy_watchdog) is started.
- Off: the saved layout comes back, then Windows locks (as OPPO's mode does after disconnecting), so whoever is at
  the PC sees only the sign-in screen.
- The watchdog ends it (restore + lock) when the viewer's heartbeat stops (HEARTBEAT_SECONDS), when the Jarvis server
  dies, or as soon as a physical screen comes back by any other way (Win+P, a monitor plugged in, Windows reverting
  after sleep). Win+P and the PC's own sign-in keep working: local emergency control is never taken away.
- At server start, an open journal means Jarvis stopped while private: restore and lock.
"""
import json
import subprocess
import time

from . import state

FOLDER = state.ROOT / "connect"
JOURNAL = FOLDER / "privacy.json"
HEARTBEAT = FOLDER / "privacy-heartbeat"
HEARTBEAT_SECONDS = 30  # a viewer that disappears longer than this ends Privacy Mode (reconnects fit inside)


def _journal():
    try:
        data = json.loads(JOURNAL.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(data):
    FOLDER.mkdir(parents=True, exist_ok=True)
    state.atomic_write(JOURNAL, json.dumps(data))


def heartbeat():
    """A viewer is still connected (the live view calls this while it runs)."""
    if _journal().get("on"):
        FOLDER.mkdir(parents=True, exist_ok=True)
        HEARTBEAT.write_text(str(time.time()), encoding="utf-8")


def heartbeat_age(now=None):
    try:
        return (now or time.time()) - float(HEARTBEAT.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return float("inf")


def support():
    """(supported, why): only with the signed virtual monitor present."""
    from . import display_topology

    try:
        current = display_topology.summary()
    except OSError as error:
        return False, f"The display layout can't be read: {error}"
    if not current["virtual"]:
        return False, ("Privacy Mode needs the virtual monitor of the signed Virtual Display Driver, and it isn't "
                       "active on this PC.")
    return True, ""


def status():
    data = _journal()
    supported, why = support()
    return {"supported": supported, "why": why, "on": bool(data.get("on")), "since": data.get("since", ""),
            "device": data.get("device", ""), "ended": data.get("ended", ""), "end_reason": data.get("end_reason", "")}


def lock_pc():
    """Lock Windows (the owner's own sign-in brings it back)."""
    import ctypes

    try:
        return bool(ctypes.windll.user32.LockWorkStation())
    except (AttributeError, OSError):
        return False


def start_watchdog(parent_pid):
    from .video_stream import console_python
    from pathlib import Path

    return subprocess.Popen([console_python(), "-m", "jarvis_core.privacy_watchdog", str(int(parent_pid))],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            cwd=str(Path(__file__).resolve().parents[1]),
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def turn_on(device="", channel="", parent_pid=None):
    """Hide the PC's screens. Returns status(); raises RuntimeError with the reason when it can't be done."""
    import os

    from . import display_topology

    if _journal().get("on"):
        return status()
    supported, why = support()
    if not supported:
        raise RuntimeError(why)
    display_topology.apply_only_virtual()  # checks itself and undoes the change if a physical screen stays on
    _write({"on": True, "since": time.strftime("%Y-%m-%dT%H:%M:%S"), "device": device, "channel": channel})
    FOLDER.mkdir(parents=True, exist_ok=True)
    HEARTBEAT.write_text(str(time.time()), encoding="utf-8")
    start_watchdog(parent_pid or os.getpid())
    state.audit("privacy_mode", "on", {"device": device, "channel": channel})
    return status()


def turn_off(reason="turned off", lock=True):
    """Bring the PC's screens back, then lock Windows. Safe to call when it is already off."""
    from . import display_topology

    data = _journal()
    if not data.get("on") or data.get("ending"):
        return status()
    # Say "ending" before the screens come back, so the watchdog doesn't take the returning screen for someone at
    # the PC and end it a second time with the wrong reason (seen on hardware, 2026-11-28).
    _write({**data, "ending": True})
    code = display_topology.restore()
    time.sleep(0.5)
    try:
        back = display_topology.summary()["physical"]
    except OSError:
        back = []
    if not back:  # the saved layout didn't bring a screen back: extend as a last resort
        subprocess.run(["DisplaySwitch.exe", "/extend"], check=False,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    locked = lock_pc() if lock else False
    _write({"on": False, "ended": time.strftime("%Y-%m-%dT%H:%M:%S"), "end_reason": reason})
    state.audit("privacy_mode", "off", {"reason": reason, "restore_code": code, "locked": locked,
                                        "screens_back": bool(back)})
    return status()


def recover():
    """At server start: if Jarvis stopped while private, bring the screens back and lock."""
    data = _journal()
    if data.get("on"):
        _write({**data, "ending": False})  # also when Jarvis stopped half-way through ending it
        turn_off("Jarvis restarted while Privacy Mode was on", lock=True)
        return True
    return False
