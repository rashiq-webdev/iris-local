"""The PC's display layout through Windows' Connecting and Configuring Displays API (QueryDisplayConfig /
SetDisplayConfig), for Privacy Mode (Jarvis Connect C4).

paths() describes every active display path: which monitor (friendly name, device path), whether it is the virtual
monitor of the signed Virtual Display Driver, its source (desktop position and size) and whether it is a clone.
apply_only(...) makes a chosen set of paths the only active ones, temporarily (never saved to Windows' display
database), and restore() brings back the saved layout (SDC_USE_DATABASE_CURRENT). Nothing here draws an overlay or
turns a monitor's power off: detached displays simply get no picture.
"""
import ctypes
from ctypes import wintypes

QDC_ALL_PATHS = 0x1
QDC_ONLY_ACTIVE_PATHS = 0x2
SDC_TOPOLOGY_EXTEND = 0x4
SDC_APPLY = 0x80
SDC_USE_SUPPLIED_DISPLAY_CONFIG = 0x20
SDC_USE_DATABASE_CURRENT = 0xF
SDC_ALLOW_CHANGES = 0x400
SDC_VALIDATE = 0x40
DISPLAYCONFIG_PATH_ACTIVE = 0x1
DISPLAYCONFIG_MODE_INFO_TYPE_SOURCE = 1
DISPLAYCONFIG_MODE_INFO_TYPE_TARGET = 2
DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME = 2
DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME = 1
VIRTUAL_IDS = ("MTT1337",)  # the EDID manufacturer/product of the Virtual Display Driver's monitor


class LUID(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class PATH_SOURCE(ctypes.Structure):
    _fields_ = [("adapterId", LUID), ("id", wintypes.UINT), ("modeInfoIdx", wintypes.UINT),
                ("statusFlags", wintypes.UINT)]


class RATIONAL(ctypes.Structure):
    _fields_ = [("Numerator", wintypes.UINT), ("Denominator", wintypes.UINT)]


class PATH_TARGET(ctypes.Structure):
    _fields_ = [("adapterId", LUID), ("id", wintypes.UINT), ("modeInfoIdx", wintypes.UINT),
                ("outputTechnology", wintypes.UINT), ("rotation", wintypes.UINT), ("scaling", wintypes.UINT),
                ("refreshRate", RATIONAL), ("scanLineOrdering", wintypes.UINT), ("targetAvailable", wintypes.BOOL),
                ("statusFlags", wintypes.UINT)]


class PATH_INFO(ctypes.Structure):
    _fields_ = [("sourceInfo", PATH_SOURCE), ("targetInfo", PATH_TARGET), ("flags", wintypes.UINT)]


class POINTL(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class SOURCE_MODE(ctypes.Structure):
    _fields_ = [("width", wintypes.UINT), ("height", wintypes.UINT), ("pixelFormat", wintypes.UINT),
                ("position", POINTL)]


class MODE_UNION(ctypes.Union):
    # the target mode is the largest member (a video signal description): 48 bytes
    _fields_ = [("sourceMode", SOURCE_MODE), ("raw", ctypes.c_byte * 48)]


class MODE_INFO(ctypes.Structure):
    _fields_ = [("infoType", wintypes.UINT), ("id", wintypes.UINT), ("adapterId", LUID), ("mode", MODE_UNION)]


class DEVICE_INFO_HEADER(ctypes.Structure):
    _fields_ = [("type", wintypes.UINT), ("size", wintypes.UINT), ("adapterId", LUID), ("id", wintypes.UINT)]


class TARGET_NAME(ctypes.Structure):
    _fields_ = [("header", DEVICE_INFO_HEADER), ("flags", wintypes.UINT), ("outputTechnology", wintypes.UINT),
                ("edidManufactureId", wintypes.USHORT), ("edidProductCodeId", wintypes.USHORT),
                ("connectorInstance", wintypes.UINT), ("monitorFriendlyDeviceName", wintypes.WCHAR * 64),
                ("monitorDevicePath", wintypes.WCHAR * 128)]


class SOURCE_NAME(ctypes.Structure):
    _fields_ = [("header", DEVICE_INFO_HEADER), ("viewGdiDeviceName", wintypes.WCHAR * 32)]


_user32 = ctypes.WinDLL("user32", use_last_error=True)


def query(flags=QDC_ONLY_ACTIVE_PATHS):
    """(paths array, modes array) from QueryDisplayConfig."""
    count_paths, count_modes = wintypes.UINT(), wintypes.UINT()
    for _ in range(5):  # the layout can change between the two calls
        error = _user32.GetDisplayConfigBufferSizes(flags, ctypes.byref(count_paths), ctypes.byref(count_modes))
        if error:
            raise OSError(error, "GetDisplayConfigBufferSizes failed")
        paths = (PATH_INFO * count_paths.value)()
        modes = (MODE_INFO * count_modes.value)()
        error = _user32.QueryDisplayConfig(flags, ctypes.byref(count_paths), paths, ctypes.byref(count_modes), modes,
                                           None)
        if error == 122:  # ERROR_INSUFFICIENT_BUFFER: try again
            continue
        if error:
            raise OSError(error, "QueryDisplayConfig failed")
        return paths[:count_paths.value], modes[:count_modes.value]
    raise OSError("The display layout kept changing.")


def _target_name(target):
    info = TARGET_NAME()
    info.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME
    info.header.size = ctypes.sizeof(TARGET_NAME)
    info.header.adapterId = target.adapterId
    info.header.id = target.id
    if _user32.DisplayConfigGetDeviceInfo(ctypes.byref(info)):
        return "", ""
    return info.monitorFriendlyDeviceName, info.monitorDevicePath


def _source_name(source):
    info = SOURCE_NAME()
    info.header.type = DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME
    info.header.size = ctypes.sizeof(SOURCE_NAME)
    info.header.adapterId = source.adapterId
    info.header.id = source.id
    if _user32.DisplayConfigGetDeviceInfo(ctypes.byref(info)):
        return ""
    return info.viewGdiDeviceName


def is_virtual(device_path):
    return any(marker.lower() in (device_path or "").lower() for marker in VIRTUAL_IDS)


def paths():
    """The active display paths: [{"name", "device", "virtual", "gdi", "x", "y", "w", "h", "source"}]. Two paths with
    the same source show the same picture (duplicate mode)."""
    found = []
    raw_paths, modes = query(QDC_ONLY_ACTIVE_PATHS)
    for path in raw_paths:
        name, device = _target_name(path.targetInfo)
        entry = {"name": name or "Unknown monitor", "device": device, "virtual": is_virtual(device),
                 "gdi": _source_name(path.sourceInfo),
                 "source": (path.sourceInfo.adapterId.HighPart, path.sourceInfo.adapterId.LowPart, path.sourceInfo.id),
                 "x": 0, "y": 0, "w": 0, "h": 0}
        index = path.sourceInfo.modeInfoIdx
        if index < len(modes) and modes[index].infoType == DISPLAYCONFIG_MODE_INFO_TYPE_SOURCE:
            mode = modes[index].mode.sourceMode
            entry.update(x=mode.position.x, y=mode.position.y, w=mode.width, h=mode.height)
        found.append(entry)
    return found


def summary():
    """What Privacy Mode needs to know: is a virtual monitor active, which physical monitors are active, duplicates."""
    current = paths()
    sources = [p["source"] for p in current]
    return {"paths": current, "virtual": [p for p in current if p["virtual"]],
            "physical": [p for p in current if not p["virtual"]],
            "duplicated": len(set(sources)) < len(sources)}


def _set(paths_array, modes_array, flags):
    count_p, count_m = len(paths_array), len(modes_array)
    p = (PATH_INFO * count_p)(*paths_array) if count_p else None
    m = (MODE_INFO * count_m)(*modes_array) if count_m else None
    return _user32.SetDisplayConfig(count_p, p, count_m, m, flags)


def apply_only_virtual():
    """Make the virtual monitor the only active display, temporarily (not saved: restore() or a reboot brings the
    saved layout back). Returns the summary afterwards. Raises when there is no virtual monitor or Windows refuses;
    if a physical monitor is still active afterwards, the change is undone and an error raised (never "private"
    when it isn't)."""
    raw_paths, modes = query(QDC_ONLY_ACTIVE_PATHS)
    keep = [path for path in raw_paths if is_virtual(_target_name(path.targetInfo)[1])]
    if not keep:
        raise RuntimeError("No virtual monitor is active, so the PC's screens can't be hidden.")
    for path in keep:
        path.flags |= DISPLAYCONFIG_PATH_ACTIVE
    flags = SDC_APPLY | SDC_USE_SUPPLIED_DISPLAY_CONFIG | SDC_ALLOW_CHANGES  # no SDC_SAVE_TO_DATABASE: temporary
    error = _set(keep, modes, flags)
    if error:
        raise OSError(error, f"Windows refused the display change (error {error}).")
    after = summary()
    if after["physical"] or not after["virtual"]:
        restore()
        raise RuntimeError("A physical screen stayed on, so Privacy Mode was not turned on.")
    return after


def restore():
    """Bring back the layout Windows has saved for these monitors (what the owner set up). Returns the error code."""
    return _user32.SetDisplayConfig(0, None, 0, None, SDC_APPLY | SDC_USE_DATABASE_CURRENT)
