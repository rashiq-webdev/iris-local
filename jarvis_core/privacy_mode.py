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
import ctypes
import json
import os
import subprocess
import time
from contextlib import ExitStack, contextmanager
from ctypes import wintypes
from uuid import UUID, uuid4

from . import state

FOLDER = state.ROOT / "connect"
JOURNAL = FOLDER / "privacy.json"
HEARTBEAT = FOLDER / "privacy-heartbeat"
HEARTBEAT_SECONDS = 30  # a viewer that disappears longer than this ends Privacy Mode (reconnects fit inside)


@contextmanager
def _operation_lock():
    import msvcrt

    FOLDER.mkdir(parents=True, exist_ok=True)
    with (FOLDER / "privacy.lock").open("a+b") as lock_file:
        lock_file.seek(0)
        msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
        try:
            yield
        finally:
            msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)


def _com_method(interface, slot, result, *parameters):
    vtable = ctypes.cast(interface, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(result, ctypes.c_void_p, *parameters)(vtable[slot])


def _check_hresult(result):
    if result < 0:
        raise OSError(f"Windows audio returned HRESULT 0x{result & 0xffffffff:08x}.")


def _endpoint_mute(endpoint=None, muted=None):
    """Read the default playback endpoint's ID and mute state, or set mute on a recorded endpoint."""
    ole = ctypes.windll.ole32
    with ExitStack() as cleanup:
        result = ole.CoInitializeEx(None, 0)
        if result != -2147417850:  # RPC_E_CHANGED_MODE: use the thread's existing COM apartment
            _check_hresult(result)
            cleanup.callback(ole.CoUninitialize)

        enumerator = ctypes.c_void_p()
        clsid = (ctypes.c_byte * 16).from_buffer_copy(UUID("bcde0395-e52f-467c-8e3d-c4579291692e").bytes_le)
        iid = (ctypes.c_byte * 16).from_buffer_copy(UUID("a95664d2-9614-4f35-a746-de8db63617e6").bytes_le)
        _check_hresult(ole.CoCreateInstance(ctypes.byref(clsid), None, 1, ctypes.byref(iid),
                                            ctypes.byref(enumerator)))
        cleanup.callback(_com_method(enumerator, 2, wintypes.ULONG), enumerator)  # IUnknown::Release

        device = ctypes.c_void_p()
        if endpoint is None:
            get_default = _com_method(enumerator, 4, ctypes.c_long, ctypes.c_int, ctypes.c_int, ctypes.c_void_p)
            _check_hresult(get_default(enumerator, 0, 1, ctypes.byref(device)))  # eRender, eMultimedia
        else:
            get_device = _com_method(enumerator, 5, ctypes.c_long, wintypes.LPCWSTR, ctypes.c_void_p)
            _check_hresult(get_device(enumerator, endpoint, ctypes.byref(device)))
        cleanup.callback(_com_method(device, 2, wintypes.ULONG), device)

        volume = ctypes.c_void_p()
        volume_iid = (ctypes.c_byte * 16).from_buffer_copy(UUID("5cdf2c82-841e-4546-9722-0cf74078229a").bytes_le)
        activate = _com_method(device, 3, ctypes.c_long, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p)
        _check_hresult(activate(device, ctypes.byref(volume_iid), 23, None, ctypes.byref(volume)))
        cleanup.callback(_com_method(volume, 2, wintypes.ULONG), volume)
        if muted is not None:
            set_mute = _com_method(volume, 14, ctypes.c_long, wintypes.BOOL, ctypes.c_void_p)
            _check_hresult(set_mute(volume, muted, None))
            return

        identifier = ctypes.c_void_p()
        get_id = _com_method(device, 5, ctypes.c_long, ctypes.c_void_p)
        _check_hresult(get_id(device, ctypes.byref(identifier)))
        cleanup.callback(ole.CoTaskMemFree, identifier)
        current = wintypes.BOOL()
        get_mute = _com_method(volume, 15, ctypes.c_long, ctypes.c_void_p)
        _check_hresult(get_mute(volume, ctypes.byref(current)))
        return ctypes.wstring_at(identifier.value), bool(current.value)


def _restore_audio(entries):
    pending = []
    for entry in entries:
        try:
            _endpoint_mute(entry["endpoint"], entry["muted"])
        except OSError:
            pending.append(entry)
    return pending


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

    args = [console_python(), "-m", "jarvis_core.privacy_watchdog", str(int(parent_pid)), _journal()["session"]]
    return subprocess.Popen(args,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            cwd=str(Path(__file__).resolve().parents[1]),
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def turn_on(device="", channel="", parent_pid=None):
    """Hide the PC's screens. Returns status(); raises RuntimeError with the reason when it can't be done."""
    from . import display_topology

    with _operation_lock():
        previous = _journal()
        if previous.get("on"):
            return status()
        supported, why = support()
        if not supported:
            raise RuntimeError(why)
        audio = _restore_audio(previous.get("audio", []))
        try:
            endpoint, muted = _endpoint_mute()
        except OSError:
            endpoint = None
        if endpoint is not None and all(entry["endpoint"] != endpoint for entry in audio):
            audio.append({"endpoint": endpoint, "muted": muted})
        data = {"on": True, "starting": True, "session": uuid4().hex, "audio": audio,
                "since": time.strftime("%Y-%m-%dT%H:%M:%S"), "device": device, "channel": channel}
        _write(data)
        try:
            heartbeat()
            start_watchdog(parent_pid or os.getpid())
        except (OSError, RuntimeError):
            _write({"on": False, "audio": audio})
            raise
        try:
            if endpoint is not None:
                _endpoint_mute(endpoint, True)
            display_topology.apply_only_virtual()
            _write({**data, "starting": False})
        except (OSError, RuntimeError):
            _turn_off(data, "Privacy Mode could not start", lock=False)
            raise
        state.audit("privacy_mode", "on", {"device": device, "channel": channel})
        return status()


def turn_off(reason="turned off", lock=True, *, session=None):
    """Bring the PC's screens back, then lock Windows. Safe to call when it is already off."""
    with _operation_lock():
        data = _journal()
        if not data.get("on") or (session is not None and data.get("session") != session):
            return status()
        return _turn_off(data, reason, lock)


def _turn_off(data, reason, lock):
    from . import display_topology

    _write({**data, "starting": False, "ending": True, "end_reason": reason})
    try:
        code = display_topology.restore()
        time.sleep(0.5)
        try:
            back = display_topology.summary()["physical"]
        except OSError:
            back = []
        if not back:
            subprocess.run(["DisplaySwitch.exe", "/extend"], check=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                back = display_topology.summary()["physical"]
            except OSError:
                back = []
    finally:
        locked = lock_pc() if lock else False
        audio = _restore_audio(data.get("audio", []))
    _write({"on": False, "ended": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "end_reason": reason, "audio": audio})
    state.audit("privacy_mode", "off", {"reason": reason, "restore_code": code, "locked": locked,
                                        "screens_back": bool(back)})
    return status()


def recover():
    """At server start: if Jarvis stopped while private, bring the screens back and lock."""
    with _operation_lock():
        data = _journal()
        if data.get("on"):
            _turn_off(data, "Jarvis restarted while Privacy Mode was on", lock=True)
            return True
        if data.get("audio"):
            _write({**data, "audio": _restore_audio(data["audio"])})
        return False
