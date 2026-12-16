"""Privacy Mode (Jarvis Connect C4): while the owner controls the PC from the phone, the PC's own screens show
nothing, because they are detached, with only the signed virtual monitor active (display_topology). Never a black
overlay, never "monitor off" presented as privacy.

- Supported only when the virtual monitor of the signed Virtual Display Driver is present; otherwise status() says
  unsupported and why, and turning it on is refused.
- On: the layout change is temporary (never saved). It is checked afterwards and undone if a physical screen is still
  on. A recovery journal records it, and a separate watchdog process (privacy_watchdog) is started.
- Off: request the Windows lock once, then restore the saved layout. If the physical screens stay dark, the
  watchdog retries the display restore.
- The watchdog ends it (restore + lock) when the viewer's heartbeat stops (HEARTBEAT_SECONDS), when the Jarvis server
  dies, or as soon as a physical screen comes back by any other way (Win+P, a monitor plugged in, Windows reverting
  after sleep). Win+P and the PC's own sign-in keep working: local emergency control is never taken away.
- At server start, an open journal means Jarvis stopped while private: restore and lock.
"""
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from contextlib import ExitStack, contextmanager
from ctypes import wintypes
from uuid import UUID, uuid4

from . import state
from .branding import ASSISTANT_NAME

FOLDER = state.ROOT / "connect"
JOURNAL = FOLDER / "privacy.json"
HEARTBEAT = FOLDER / "privacy-heartbeat"
HEARTBEAT_SECONDS = 30  # a viewer that disappears longer than this ends Privacy Mode (reconnects fit inside)
START_SECONDS = 20
AUDIO_RETRY_SECONDS = 60
_audio_thread = None


@contextmanager
def _operation_lock(filename="privacy.lock", *, wait=True):
    FOLDER.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":  # Linux: a plain advisory file lock (Privacy Mode itself is Windows-only)
        import fcntl

        with (FOLDER / filename).open("a+b") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                yield
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        return
    import msvcrt

    with (FOLDER / filename).open("a+b") as lock_file:
        lock_file.seek(0)
        msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK, 1)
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
    if not hasattr(ctypes, "windll"):
        raise OSError("Audio muting for Privacy Mode is Windows-only.")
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


def _restore_audio(entries, *, retry=False):
    pending = []
    for entry in entries:
        if entry.get("retry_after", 0) > time.time():
            pending.append(entry)
            continue
        try:
            _endpoint_mute(entry["endpoint"], entry["muted"])
        except OSError:
            # The initial failure leaves one immediate retry available to startup recovery.
            retry_after = time.time() + AUDIO_RETRY_SECONDS if retry or "retry_after" in entry else 0
            pending.append({**entry, "retry_after": retry_after})
    return pending


def _journal():
    try:
        data = json.loads(JOURNAL.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except ValueError as error:
        raise OSError("The privacy journal could not be decoded.") from error
    if not isinstance(data, dict) or type(data.get("on")) is not bool:
        raise OSError("The privacy journal has no confirmed state.")
    return data


def _write(data):
    FOLDER.mkdir(parents=True, exist_ok=True)
    state.atomic_write(JOURNAL, json.dumps(data))


def heartbeat():
    """A viewer is still connected (the live view calls this while it runs)."""
    if _journal().get("on"):
        FOLDER.mkdir(parents=True, exist_ok=True)
        temporary = HEARTBEAT.with_name(f"{HEARTBEAT.name}.{uuid4().hex}.tmp")
        try:
            temporary.write_text(str(time.time()), encoding="utf-8")
            os.replace(temporary, HEARTBEAT)
        finally:
            temporary.unlink(missing_ok=True)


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
    on = bool(data.get("on"))
    audio_muted = on and not data.get("ending") and bool(data.get("audio_muted"))
    pending_restore = bool(data.get("pending_restore") if on else data.get("audio"))
    return {"supported": supported, "why": why, "on": on, "since": data.get("since", ""),
            "device": data.get("device", ""), "ended": data.get("ended", ""), "end_reason": data.get("end_reason", ""),
            "audio_muted": audio_muted, "pending_restore": pending_restore}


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


def _check_start(data):
    current = _journal()
    if (current.get("session") != data["session"] or not current.get("starting")
            or time.monotonic() >= data["start_deadline"]):
        raise RuntimeError("Privacy Mode activation ended.")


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
        pending_audio = _restore_audio(previous.get("audio", []), retry=True)
        audio = pending_audio.copy()
        try:
            endpoint, muted = _endpoint_mute()
        except OSError:
            endpoint = None
        if endpoint is not None and all(entry["endpoint"] != endpoint for entry in audio):
            audio.append({"endpoint": endpoint, "muted": muted})
        data = {"on": True, "starting": True, "session": uuid4().hex, "audio": audio,
                "start_deadline": time.monotonic() + START_SECONDS, "active_endpoint": endpoint,
                "pending_restore": bool(pending_audio),
                "since": time.strftime("%Y-%m-%dT%H:%M:%S"), "device": device, "channel": channel}
        _write(data)
        try:
            heartbeat()
            start_watchdog(parent_pid or os.getpid())
        except (OSError, RuntimeError):
            _write({"on": False, "audio": pending_audio})
            raise

    # Recovery can acquire privacy.lock even while Windows is inside a native activation call.
    try:
        with _operation_lock("privacy-start.lock"):
            _check_start(data)
            if endpoint is not None:
                _endpoint_mute(endpoint, True)
                _check_start(data)
            display_topology.apply_only_virtual()
            with _operation_lock():
                _check_start(data)
                _write({**data, "starting": False, "audio_muted": endpoint is not None})
    except (OSError, RuntimeError):
        turn_off("Privacy Mode could not start", lock=time.monotonic() >= data["start_deadline"],
                 session=data["session"])
        raise
    state.audit("privacy_mode", "on", {"device": device, "channel": channel})
    return status()


def turn_off(reason="turned off", lock=True, *, session=None):
    """Request the lock before restoring the screens. Safe to call when it is already off."""
    with _operation_lock():
        data = _journal()
        if not data.get("on") or (session is not None and data.get("session") != session):
            return status()
        return _turn_off(data, reason, lock)


def _physical_back():
    from . import display_topology

    try:
        return any(path.get("device", path.get("name")) for path in display_topology.summary()["physical"])
    except OSError:
        return False


def _restore_screens():
    from . import display_topology

    try:
        code = display_topology.restore()
    except OSError:
        code = None
    if _physical_back():
        return code, True
    try:
        subprocess.run(["DisplaySwitch.exe", "/extend"], check=True, timeout=5,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        pass
    deadline = time.monotonic() + 3
    back = _physical_back()
    for _ in range(12):
        remaining = deadline - time.monotonic()
        if back or remaining <= 0:
            break
        time.sleep(min(0.25, remaining))
        back = _physical_back()
    return code, back


def _activation_idle():
    try:
        with _operation_lock("privacy-start.lock", wait=False):
            return True
    except OSError:
        return False


def _turn_off(data, reason, lock):
    reason = data.get("end_reason") or reason
    request_lock = lock and "lock_requested" not in data
    ending = {**data, "starting": False, "ending": True, "end_reason": reason,
              "lock_requested": data.get("lock_requested", lock)}
    _write(ending)  # Commit the decision before Windows can accept the request.
    if request_lock:
        try:
            ending["lock_accepted"] = lock_pc()
        except OSError:
            ending["lock_accepted"] = False

    idle = _activation_idle()
    code, back = _restore_screens()
    entries = data.get("audio", [])
    audio = _restore_audio(entries)
    if not idle:
        # A mute still in flight can undo this restore. Keep its original endpoint state.
        held = data.get("active_endpoint")
        if not any(entry["endpoint"] == held for entry in audio):
            audio.extend({**entry, "retry_after": time.time() + AUDIO_RETRY_SECONDS}
                         for entry in entries if entry["endpoint"] == held)
    if not (back and idle):
        _write({**ending, "audio": audio, "pending_restore": bool(audio)})
        return status()
    _write({"on": False, "ended": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "end_reason": reason, "audio": audio, "lock_requested": ending["lock_requested"]})
    state.audit("privacy_mode", "off", {"reason": reason, "restore_code": code, "screens_back": True,
                                        "lock_requested": ending["lock_requested"], "lock_accepted": ending.get("lock_accepted")})
    return status()


def _audio_tick():
    with _operation_lock():
        data = _journal()
        if data.get("starting") or data.get("ending"):
            return
        if data.get("on") and "active_endpoint" not in data:
            return  # Older active journals have no way to identify the intentionally muted endpoint.
        held = data.get("active_endpoint") if data.get("on") else None
        entries = data.get("audio", [])
        retry = [entry for entry in entries if entry["endpoint"] != held]
        if not retry:
            return
        pending = _restore_audio(retry, retry=True)
        if pending != retry:
            retained = [entry for entry in entries if entry["endpoint"] == held]
            _write({**data, "audio": retained + pending, "pending_restore": bool(pending)})


def _audio_loop(journal):
    timer = threading.Event()
    while not timer.wait(AUDIO_RETRY_SECONDS):
        if JOURNAL != journal:
            return
        try:
            _audio_tick()
        except OSError:
            continue


def recover():
    """At server start: if Jarvis stopped while private, bring the screens back and lock."""
    global _audio_thread
    with _operation_lock():
        if _audio_thread is None or not _audio_thread.is_alive():
            _audio_thread = threading.Thread(target=_audio_loop, args=(JOURNAL,), name="privacy-audio", daemon=True)
            _audio_thread.start()
        data = _journal()
        if data.get("on"):
            if not data.get("session"):
                data = {**data, "session": uuid4().hex}
            if _turn_off(data, f"{ASSISTANT_NAME} restarted while Privacy Mode was on", lock=True)["on"]:
                start_watchdog(os.getpid())
            return True
        if data.get("audio"):
            _write({**data, "audio": _restore_audio(data["audio"], retry=True)})
        return False
