"""Temporarily extend the Windows desktop onto the installed VDD monitor."""
import ctypes
import json
import time
from uuid import uuid4

from . import privacy_mode, state

JOURNAL = state.ROOT / "connect" / "extended-display.json"
VIEWER_TIMEOUT = 45
_last_view = (None, 0.0)


def _api():
    from . import display_topology

    return display_topology


def _read():
    try:
        data = json.loads(JOURNAL.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if not isinstance(data, dict) or data.get("version") != 1 or data.get("phase") not in ("starting", "on", "restoring"):
        raise RuntimeError("The extended display recovery journal is unreadable.")
    return data


def check_privacy_start():
    """Call with privacy.lock held, before Privacy Mode writes its starting journal."""
    if JOURNAL.exists():
        raise RuntimeError("Stop Extended display and finish restoring the screens first.")


def _key(endpoint):
    return endpoint.adapterId.HighPart, endpoint.adapterId.LowPart, endpoint.id


def _name(t, path):
    device = t._target_name(path.targetInfo)[1]
    if not device:
        raise RuntimeError("Windows could not identify a display. The layout cannot be saved safely.")
    return device.casefold()


def _source_mode(t, path, modes):
    i = path.sourceInfo.modeInfoIdx
    if i >= len(modes) or modes[i].infoType != t.DISPLAYCONFIG_MODE_INFO_TYPE_SOURCE:
        raise RuntimeError("Windows did not report the desktop position of an active screen.")
    return modes[i].mode.sourceMode


def _source_name(t, source):
    class SourceName(ctypes.Structure):
        _fields_ = [("header", t.DEVICE_INFO_HEADER), ("device", ctypes.c_wchar * 32)]

    info = SourceName()
    info.header.type = 1  # DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME
    info.header.size = ctypes.sizeof(info)
    info.header.adapterId = source.adapterId
    info.header.id = source.id
    error = t._user32.DisplayConfigGetDeviceInfo(ctypes.byref(info))
    if error or not info.device:
        raise RuntimeError("Windows could not identify a display source.")
    return info.device


def capture_path(device, screen):
    """Join an opened output's GDI device name to exactly one active CCD target."""
    if not device:
        return None
    t = _api()
    paths, modes = t.query()
    matches = [p for p in paths if _source_name(t, p.sourceInfo).casefold() == device.casefold()]
    if len(matches) != 1:  # a disconnected source or a clone
        return None
    path, = matches
    source = _source_mode(t, path, modes)
    if (source.position.x, source.position.y, source.width, source.height) != (
            screen["x"], screen["y"], screen["w"], screen["h"]):
        return None
    return _name(t, path)


def _layout(t, paths, modes):
    """Compare display identities and effective modes independently of CCD array indices."""
    result = {}
    for p in paths:
        name = _name(t, p)
        if name in result:
            raise RuntimeError("Windows reported an ambiguous display identity.")
        s = _source_mode(t, p, modes)
        target = p.targetInfo
        i = target.modeInfoIdx
        signal = bytes(modes[i].mode.raw).hex() if i < len(modes) else None
        result[name] = [list(_key(p.sourceInfo)), list(_key(target)), s.position.x, s.position.y,
                        s.width, s.height, s.pixelFormat, target.rotation, target.scaling,
                        target.refreshRate.Numerator, target.refreshRate.Denominator, target.scanLineOrdering, signal]
    return result


def _encode(rows):
    return [bytes(row).hex() for row in rows]


def _decode(kind, rows):
    result = []
    for value in rows:
        raw = bytes.fromhex(value)
        if len(raw) != ctypes.sizeof(kind):
            raise RuntimeError("The saved display configuration has an incompatible record size.")
        result.append(kind.from_buffer_copy(raw))
    return result


def _set(t, paths, modes, action):
    error = t._set(paths, modes, t.SDC_USE_SUPPLIED_DISPLAY_CONFIG | action)
    if error:
        raise OSError(error, f"Windows refused the supplied display layout (error {error}).")


def _preferred(t, target):
    class Preferred(ctypes.Structure):
        _fields_ = [("header", t.DEVICE_INFO_HEADER), ("width", ctypes.c_uint32),
                    ("height", ctypes.c_uint32), ("targetMode", ctypes.c_uint64 * 6)]
    info = Preferred()
    info.header.type = 3  # DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_PREFERRED_MODE
    info.header.size = ctypes.sizeof(info)
    info.header.adapterId = target.adapterId
    info.header.id = target.id
    error = t._user32.DisplayConfigGetDeviceInfo(ctypes.byref(info))
    if error or not info.width or not info.height:
        raise RuntimeError("Windows could not read the virtual monitor's preferred resolution.")
    return info.width, info.height


def _plan(t, active, modes, layout):
    """Keep each physical path and mode verbatim. Validate a separate source for the VDD."""
    physical = [p for p in active if not t.is_virtual(_name(t, p))]
    if not physical:
        raise RuntimeError("Turn on a physical screen before starting Extended display.")
    virtual = [p for p in active if t.is_virtual(_name(t, p))]
    if len(virtual) > 1:
        raise RuntimeError("Extended display needs one identifiable virtual monitor.")
    all_paths, _ = t.query(t.QDC_ALL_PATHS)
    available = [p for p in all_paths if p.targetInfo.targetAvailable and t.is_virtual(t._target_name(p.targetInfo)[1])]
    targets = {_name(t, p) for p in available}
    if len(targets) != 1 or (virtual and _name(t, virtual[0]) not in targets):
        raise RuntimeError("Extended display needs one available monitor from the installed Virtual Display Driver.")
    name = targets.pop()
    used = {_key(p.sourceInfo) for p in physical}
    if virtual and _key(virtual[0].sourceInfo) not in used:
        return name, None
    right = max(row[2] + row[4] for device, row in layout.items() if device != name)
    width, height = _preferred(t, available[0].targetInfo)
    for p in available:
        if _key(p.sourceInfo) in used:
            continue
        mode = t.MODE_INFO()
        mode.infoType = t.DISPLAYCONFIG_MODE_INFO_TYPE_SOURCE
        mode.adapterId = p.sourceInfo.adapterId
        mode.id = p.sourceInfo.id
        source = mode.mode.sourceMode
        source.width, source.height = width, height
        source.position.x, source.position.y = right, 0
        source.pixelFormat = 4  # DISPLAYCONFIG_PIXELFORMAT_32BPP
        extended_modes = [*modes, mode]
        p.sourceInfo.modeInfoIdx = len(modes)
        p.targetInfo.modeInfoIdx = 0xffffffff  # Windows supplies the target timing
        p.flags = t.DISPLAYCONFIG_PATH_ACTIVE
        extended_paths = [*physical, p]
        try:
            _set(t, extended_paths, extended_modes, t.SDC_VALIDATE)
        except OSError:
            continue
        return name, (extended_paths, extended_modes)
    raise RuntimeError("Windows could not extend onto the virtual monitor while keeping every physical screen.")


def _verified(t, data):
    paths, modes = t.query()
    layout = _layout(t, paths, modes)
    name = data["target"]
    physical = {k: v for k, v in data["layout"].items() if k != name}
    if name not in layout or {k: v for k, v in layout.items() if k != name} != physical:
        raise RuntimeError("The physical display layout changed.")
    src, _, x, y, w, h, *_ = layout[name]
    for row in physical.values():
        if row[0] == src:
            raise RuntimeError("The virtual monitor is duplicating a physical screen.")
        px, py, pw, ph = row[2:6]
        if x < px + pw and px < x + w and y < py + ph and py < y + h:
            raise RuntimeError("The virtual monitor overlaps a physical screen.")
    from . import video_stream

    screens = video_stream.monitors()
    matches = [i for i, screen in enumerate(screens)
               if (screen["x"], screen["y"], screen["w"], screen["h"]) == (x, y, w, h)]
    if len(matches) != 1 or screens[matches[0]]["index"] != matches[0]:
        raise RuntimeError("The video pipeline could not identify the virtual monitor.")
    return {"monitor": matches[0], "x": x, "y": y, "w": w, "h": h}


def _restore(t, data):
    paths = _decode(t.PATH_INFO, data["paths"])
    modes = _decode(t.MODE_INFO, data["modes"])
    old = data["layout"]
    current = _layout(t, *t.query())
    if current != old:
        available, _ = t.query(t.QDC_ALL_PATHS)
        identities = {(_key(p.targetInfo), t._target_name(p.targetInfo)[1].casefold()) for p in available if p.targetInfo.targetAvailable}
        if any((tuple(row[1]), name) not in identities for name, row in old.items()):
            raise RuntimeError("Reconnect the original screens to finish restoring the layout.")
        if any(name not in old and not t.is_virtual(name) for name in current):
            raise RuntimeError("A new physical screen is active. Restore will retry when the original screens are connected.")
        _set(t, paths, modes, t.SDC_VALIDATE)
        _set(t, paths, modes, t.SDC_APPLY)
        if _layout(t, *t.query()) != old:
            raise RuntimeError("Windows has not restored the original display layout yet.")
    JOURNAL.unlink()


def _write(data):
    JOURNAL.parent.mkdir(parents=True, exist_ok=True)
    state.atomic_write(JOURNAL, json.dumps(data))


def _end(t, data):
    if data["phase"] != "restoring":
        _write({**data, "phase": "restoring"})
    try:
        _restore(t, data)
    except (OSError, RuntimeError):
        paths, modes = t.query()
        name = data["target"]
        if name not in data["layout"]:
            keep = [p for p in paths if _name(t, p) != name]
            if len(keep) < len(paths) and any(not t.is_virtual(_name(t, p)) for p in keep):
                _set(t, keep, modes, t.SDC_VALIDATE)
                _set(t, keep, modes, t.SDC_APPLY)
        raise
    state.audit("extended_display", "off", {"device": data["device"]})


def _public(data):
    return {"preview": True, "on": bool(data and data["phase"] == "on"), "pending_restore": bool(data and data["phase"] != "on"),
            "device": data["device"] if data else "", "session": data["session"] if data else ""}


def status():
    with privacy_mode._operation_lock():
        data = _read()
        result = _public(data)
        if data:
            return result
        t = _api()
        try:
            paths, modes = t.query()
            _plan(t, paths, modes, _layout(t, paths, modes))
        except (OSError, RuntimeError) as error:
            return {**result, "supported": False, "why": str(error)}
        return {**result, "supported": True, "why": ""}


def turn_on(device):
    global _last_view
    from . import app_devices

    with privacy_mode._operation_lock():
        if privacy_mode._journal().get("on"):
            raise RuntimeError("Turn off Privacy Mode first.")
        item = app_devices.info(device)
        if not item or item["type"] not in ("phone", "tablet"):
            raise PermissionError("Choose a paired Android phone or tablet.")
        if not {"extended_display", "screen.view"}.issubset(item["grants"]):
            raise PermissionError("Allow Extended display and screen viewing for this device first.")
        data = _read()
        t = _api()
        if data:
            if data["phase"] != "on" or data["device"] != device:
                raise RuntimeError("Stop the current extended display first.")
            return {**_public(data), **_verified(t, data)}
        paths, modes = t.query()
        old = _layout(t, paths, modes)
        name, plan = _plan(t, paths, modes, old)
        data = {"version": 1, "phase": "starting", "session": uuid4().hex, "device": device,
                "target": name, "layout": old, "paths": _encode(paths), "modes": _encode(modes)}
        if _layout(t, *t.query()) != old:
            raise RuntimeError("The display layout changed during setup. Try again.")
        _write(data)
        try:
            if plan:
                _set(t, *plan, t.SDC_APPLY)
            monitor = _verified(t, data)
            data["phase"] = "on"
            _write(data)
        except Exception:
            _end(t, data)
            raise
        _last_view = (data["session"], time.monotonic())
        state.audit("extended_display", "on", {"device": device})
        return {**_public(data), **monitor}


def turn_off():
    with privacy_mode._operation_lock():
        data = _read()
        if data:
            _end(_api(), data)
        return _public(None)


def recover():
    """Startup and orderly shutdown both finish any outstanding restoration."""
    return turn_off()


def binding(device, session=None, *, watching=False, capture_target=None):
    global _last_view
    from . import app_devices

    with privacy_mode._operation_lock():
        data = _read()
        if not device or not data or data["phase"] != "on" or device != data["device"]:
            raise PermissionError("No extended display is available to this device.")
        if session is not None and session != data["session"]:
            raise RuntimeError("This extended display session has ended.")
        if not all(app_devices.allowed(device, grant) for grant in ("extended_display", "screen.view")):
            raise PermissionError("Extended display access was removed.")
        if capture_target is not None and capture_target != data["target"]:
            raise RuntimeError("The captured frame came from a different monitor.")
        monitor = _verified(_api(), data)
        if watching:
            _last_view = (data["session"], time.monotonic())
        return {**_public(data), **monitor}


def expire():
    from . import app_devices

    with privacy_mode._operation_lock():
        data = _read()
        if not data:
            return
        session, seen = _last_view
        if (data["phase"] != "on" or session != data["session"] or time.monotonic() - seen >= VIEWER_TIMEOUT
                or state.paused() or not all(app_devices.allowed(data["device"], g) for g in ("extended_display", "screen.view"))):
            _end(_api(), data)
