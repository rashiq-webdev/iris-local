"""Is Windows' default speaker or microphone muted? (Core Audio IAudioEndpointVolume, read only.)

PC microphone and Talk through PC streamed perfectly while Windows had the microphone and the speakers muted: the
owner heard nothing and saw no reason (2026-12-02). They now say so before starting. Reading only: Jarvis never
unmutes on its own.
"""
import ctypes
from ctypes import POINTER, c_float, c_int, c_uint
from ctypes.wintypes import BOOL, DWORD

RENDER, CAPTURE = 0, 1  # EDataFlow: speakers, microphone
_MULTIMEDIA = 1         # ERole eMultimedia


def _interfaces():
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    class IAudioEndpointVolume(IUnknown):
        _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
        _methods_ = [
            COMMETHOD([], HRESULT, "RegisterControlChangeNotify", (["in"], c_int, "p")),
            COMMETHOD([], HRESULT, "UnregisterControlChangeNotify", (["in"], c_int, "p")),
            COMMETHOD([], HRESULT, "GetChannelCount", (["out"], POINTER(c_uint), "n")),
            COMMETHOD([], HRESULT, "SetMasterVolumeLevel", (["in"], c_float, "a"), (["in"], c_int, "b")),
            COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar", (["in"], c_float, "a"), (["in"], c_int, "b")),
            COMMETHOD([], HRESULT, "GetMasterVolumeLevel", (["out"], POINTER(c_float), "a")),
            COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out"], POINTER(c_float), "a")),
            COMMETHOD([], HRESULT, "SetChannelVolumeLevel", (["in"], c_uint, "a"), (["in"], c_float, "b"),
                      (["in"], c_int, "c")),
            COMMETHOD([], HRESULT, "SetChannelVolumeLevelScalar", (["in"], c_uint, "a"), (["in"], c_float, "b"),
                      (["in"], c_int, "c")),
            COMMETHOD([], HRESULT, "GetChannelVolumeLevel", (["in"], c_uint, "a"), (["out"], POINTER(c_float), "b")),
            COMMETHOD([], HRESULT, "GetChannelVolumeLevelScalar", (["in"], c_uint, "a"),
                      (["out"], POINTER(c_float), "b")),
            COMMETHOD([], HRESULT, "SetMute", (["in"], BOOL, "a"), (["in"], c_int, "b")),
            COMMETHOD([], HRESULT, "GetMute", (["out"], POINTER(BOOL), "a")),
        ]

    class IMMDevice(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], DWORD, "ctx"),
                               (["in"], c_int, "p"), (["out"], POINTER(POINTER(IUnknown)), "out"))]

    class IMMDeviceEnumerator(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [
            COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_int, "a"), (["in"], DWORD, "b"),
                      (["out"], POINTER(c_int), "c")),
            COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_int, "flow"), (["in"], c_int, "role"),
                      (["out"], POINTER(POINTER(IMMDevice)), "dev")),
        ]

    return comtypes, GUID, IAudioEndpointVolume, IMMDeviceEnumerator


def muted(flow):
    """True or False for the default endpoint of `flow` (RENDER or CAPTURE); None when it can't be read (no device,
    no COM, not Windows): callers then carry on as before."""
    try:
        comtypes, GUID, IAudioEndpointVolume, IMMDeviceEnumerator = _interfaces()
        comtypes.CoInitialize()
        try:
            enum = comtypes.CoCreateInstance(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), IMMDeviceEnumerator,
                                             comtypes.CLSCTX_ALL)
            device = enum.GetDefaultAudioEndpoint(flow, _MULTIMEDIA)
            volume = device.Activate(ctypes.byref(IAudioEndpointVolume._iid_), comtypes.CLSCTX_ALL, 0)
            return bool(volume.QueryInterface(IAudioEndpointVolume).GetMute())
        finally:
            comtypes.CoUninitialize()
    except Exception:  # noqa: BLE001 - reading is best effort: never block the feature on it
        return None
