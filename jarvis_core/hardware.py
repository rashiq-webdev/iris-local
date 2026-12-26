"""What this PC can run, and the matching setup (Jarvis 2.0 milestone 5.1).

    iris-settings hardware          # shows the hardware, the tier and what it recommends

Tiers (graphics memory decides most; RAM and CPU decide without an NVIDIA GPU):
  lite         no usable GPU, < 16 GB RAM      qwen3.5:4b on the CPU, eco profile, speech on the CPU
  balanced     6-7 GB VRAM, or no GPU + 16 GB+ qwen3.5:4b, balanced profile
  performance  8-11 GB VRAM (this RTX 4070)    qwen3.5:9b, balanced profile (4k context: the model stays 100% on the
                                               GPU next to Whisper + Kokoro, measured 2026-11-27), speech on the GPU
  pro          12 GB+ VRAM                     qwen3.5:9b, performance profile (8k context), everything on the GPU
It only recommends: settings change when the user applies them (`iris-settings profile ...`).

inventory() reports Windows hardware, DXGI adapters, storage, power and local engine
state independently of the tier calculation. Memory quantities are reported in GiB.
"""
import ctypes
import json
import os
import platform
import shutil
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from uuid import UUID

TIERS = {
    "lite": {"model": "qwen3.5:4b", "profile": "eco", "speech": "cpu",
             "why": "no usable GPU and under 16 GB of RAM: the small model on the CPU, short answers"},
    "balanced": {"model": "qwen3.5:4b", "profile": "balanced", "speech": "gpu if it fits",
                 "why": "a 6-7 GB GPU (or a strong CPU with 16 GB+): the 4B model fits with room for speech"},
    "performance": {"model": "qwen3.5:9b", "profile": "balanced", "speech": "gpu",
                    "why": "an 8-11 GB GPU: the 9B model at 4k context stays fully on the GPU next to the voices"},
    "pro": {"model": "qwen3.5:9b", "profile": "performance", "speech": "gpu",
            "why": "12 GB+ of graphics memory: the 9B model with an 8k context and every voice on the GPU"},
}


def probe():
    """RAM, CPU and GPU of this PC (values None when they can't be read)."""
    found = {"ram_gb": None, "cpu": None, "cores": os.cpu_count(), "gpu": None, "vram_gb": None, "driver": None}
    try:
        import psutil

        found["ram_gb"] = round(psutil.virtual_memory().total / 2**30, 1)
        found["cores"] = psutil.cpu_count(logical=False) or found["cores"]
    except Exception:  # noqa: BLE001
        pass
    try:
        import platform

        found["cpu"] = platform.processor() or None
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            found["cpu"] = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    except Exception:  # noqa: BLE001
        pass
    try:
        import pynvml

        pynvml.nvmlInit()
        try:
            handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            name = pynvml.nvmlDeviceGetName(handle)
            found["gpu"] = name.decode() if isinstance(name, bytes) else name
            found["vram_gb"] = round(pynvml.nvmlDeviceGetMemoryInfo(handle).total / 2**30, 1)
            driver = pynvml.nvmlSystemGetDriverVersion()
            found["driver"] = driver.decode() if isinstance(driver, bytes) else driver
        finally:
            pynvml.nvmlShutdown()
    except Exception:  # noqa: BLE001 - no NVIDIA GPU or driver
        pass
    return found


def tier(hardware):
    """The tier for this hardware (see the module docstring)."""
    vram, ram = hardware.get("vram_gb"), hardware.get("ram_gb") or 0
    if vram is not None and vram >= 11.5:
        return "pro"
    if vram is not None and vram >= 7.5:
        return "performance"
    if vram is not None and vram >= 5.5:
        return "balanced"
    return "balanced" if ram >= 16 and (hardware.get("cores") or 0) >= 8 else "lite"


def recommendation(hardware=None, settings=None):
    """{"hardware", "tier", "model", "profile", "speech", "why", "differs"}: what to use, and how today's settings
    differ from it."""
    from . import runtime, state

    hardware = hardware or probe()
    settings = settings or state.load_settings()
    name = tier(hardware)
    advice = {"hardware": hardware, "tier": name, **TIERS[name]}
    differs = []
    if settings.get("performance_profile") != advice["profile"]:
        differs.append(f"profile is {settings.get('performance_profile')}; {advice['profile']} suits this PC")
    if runtime.MODELS and runtime.MODELS[0] != advice["model"]:
        differs.append(f"the local model is {runtime.MODELS[0]}; {advice['model']} suits this PC")
    advice["differs"] = differs
    return advice


_GIB = 2**30
_FEATURES = {"sse4_2": 38, "avx": 39, "avx2": 40, "avx512f": 41}
_VENDORS = {
    0x10DE: "nvidia", 0x1002: "amd", 0x1022: "amd", 0x8086: "intel",
    0x5143: "qualcomm", 0x4D4F4351: "qualcomm",
}


def _gb(size):
    return round(size / _GIB, 1)


def _read_os():
    if sys.platform == "darwin":
        return {"name": "macOS", "version": platform.mac_ver()[0] or None, "build": None, "release": None,
                "arch": platform.machine().upper()}
    version = sys.getwindowsversion()
    major, minor, build = version.platform_version
    return {"name": platform.system(), "version": f"{major}.{minor}.{build}", "build": build,
            "release": "11" if build >= 22000 else "10", "arch": platform.machine().upper()}


def _read_cpu():
    import psutil

    if sys.platform == "darwin":
        from . import macos_system

        name = macos_system.chip()
        apple = platform.machine() == "arm64"
        return {"name": name, "vendor": "apple" if apple else "intel", "arch": "arm64" if apple else "x64",
                "cores_physical": psutil.cpu_count(logical=False), "cores_logical": psutil.cpu_count(),
                "features": dict.fromkeys(_FEATURES)}
    import winreg

    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        name = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip() or None
    vendor = None
    if name:
        vendor = next((vendor for token, vendor in (("intel", "intel"), ("amd", "amd"),
                      ("snapdragon", "qualcomm"), ("qualcomm", "qualcomm")) if token in name.lower()), "other")
    arch = {"amd64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64",
            "x86": "x86", "i386": "x86", "i686": "x86"}.get(platform.machine().lower())
    present = ctypes.windll.kernel32.IsProcessorFeaturePresent
    return {"name": name, "vendor": vendor, "arch": arch, "cores_physical": psutil.cpu_count(logical=False),
            "cores_logical": psutil.cpu_count(), "features": {k: bool(present(v)) for k, v in _FEATURES.items()}}


def _read_memory():
    import psutil

    memory = psutil.virtual_memory()
    return {"total_gb": _gb(memory.total), "available_gb": _gb(memory.available)}


class _Luid(ctypes.Structure):
    _fields_ = [("low", ctypes.c_uint32), ("high", ctypes.c_int32)]


class _AdapterDesc(ctypes.Structure):
    _fields_ = [
        ("name", ctypes.c_wchar * 128), ("vendor", ctypes.c_uint32), ("device", ctypes.c_uint32),
        ("subsystem", ctypes.c_uint32), ("revision", ctypes.c_uint32), ("dedicated", ctypes.c_size_t),
        ("system", ctypes.c_size_t), ("shared", ctypes.c_size_t), ("luid", _Luid), ("flags", ctypes.c_uint32),
    ]


def _method(obj, index, result, *args):
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(result, ctypes.c_void_p, *args)(table[index])


def _check_hr(hr):
    if hr < 0:
        raise OSError(f"DXGI HRESULT 0x{hr & 0xffffffff:08x}")


def _read_adapters():
    ptr = ctypes.c_void_p
    create = ctypes.WinDLL("dxgi.dll").CreateDXGIFactory1
    create.argtypes = [ptr, ctypes.POINTER(ptr)]
    create.restype = ctypes.c_int32
    iid = (ctypes.c_ubyte * 16).from_buffer_copy(UUID("770aae78-f26f-4dba-a829-253c83d1b387").bytes_le)
    factory = ptr()
    _check_hr(create(iid, ctypes.byref(factory)))
    rows = []
    try:
        enum = _method(factory, 12, ctypes.c_int32, ctypes.c_uint32, ctypes.POINTER(ptr))
        index = 0
        while True:
            adapter = ptr()
            hr = enum(factory, index, ctypes.byref(adapter))
            if hr & 0xffffffff == 0x887A0002:  # DXGI_ERROR_NOT_FOUND
                return rows
            _check_hr(hr)
            try:
                desc = _AdapterDesc()
                get_desc = _method(adapter, 10, ctypes.c_int32, ctypes.POINTER(_AdapterDesc))
                _check_hr(get_desc(adapter, ctypes.byref(desc)))
                rows.append((desc.name, desc.vendor, desc.dedicated, desc.shared,
                             (desc.luid.high, desc.luid.low), desc.flags))
            finally:
                _method(adapter, 2, ctypes.c_uint32)(adapter)
            index += 1
    finally:
        _method(factory, 2, ctypes.c_uint32)(factory)


def _adapter_inventory(rows):
    """Convert plain DXGI descriptor values, selecting the primary before rounding."""
    gpus = []
    seen = set()
    primary = None
    largest = 0
    for name, vendor_id, dedicated, shared, luid, flags in rows:
        if flags & 2 or vendor_id == 0x1414 or luid in seen:
            continue
        seen.add(luid)
        vendor = _VENDORS.get(vendor_id, "other")
        integrated = dedicated < _GIB
        acceleration = []
        if vendor == "nvidia":
            acceleration = ["cuda", "vulkan"]
        elif vendor in ("amd", "intel"):
            acceleration = ["vulkan"]
            if vendor == "amd" and any(token in name.lower() for token in ("radeon rx 7", "radeon rx 9", "radeon pro w7")):
                acceleration.append("rocm")
        if not integrated and dedicated > largest:
            primary, largest = len(gpus), dedicated
        gpus.append({"name": name, "vendor_id": vendor_id, "vendor": vendor, "integrated": integrated,
                     "dedicated_vram_gb": _gb(dedicated), "shared_memory_gb": _gb(shared),
                     "acceleration": acceleration, "driver": None, "free_vram_gb": None})
    return gpus, primary


def _apple_gpu(cpu, memory):
    """Apple silicon: one chip whose GPU uses the Mac's own memory (Ollama runs on it through Metal). Half of the memory is
    counted for AI: careful on purpose, since macOS decides the real limit and it was never measured here."""
    if cpu.get("vendor") != "apple" or not memory.get("total_gb"):
        return [], None
    share = round(memory["total_gb"] / 2, 1)
    return [{"name": cpu.get("name"), "vendor_id": None, "vendor": "apple", "integrated": True, "unified": True,
             "dedicated_vram_gb": share, "shared_memory_gb": memory["total_gb"], "acceleration": ["metal"], "driver": None,
             "free_vram_gb": None}], 0


def _read_nvml():
    """Every NVIDIA GPU the driver knows: [(name, free GiB, driver)]. NVML is the authority on how many there are:
    on hybrid laptops DXGI lists the same NVIDIA GPU twice (seen on this RTX 4070 laptop, 2026-12-02)."""
    import pynvml

    pynvml.nvmlInit()
    try:
        driver = pynvml.nvmlSystemGetDriverVersion()
        if isinstance(driver, bytes):
            driver = driver.decode()
        devices = []
        for i in range(pynvml.nvmlDeviceGetCount()):
            handle = pynvml.nvmlDeviceGetHandleByIndex(i)
            name = pynvml.nvmlDeviceGetName(handle)
            name = name.decode() if isinstance(name, bytes) else name
            devices.append((name, _gb(pynvml.nvmlDeviceGetMemoryInfo(handle).free), driver))
        return devices
    finally:
        pynvml.nvmlShutdown()


def _reconcile_nvidia(gpus, primary, devices):
    """Match DXGI's NVIDIA adapters to NVML's devices by name, in order; drop DXGI duplicates NVML doesn't have.
    Returns the new (gpus, primary). With no NVML reading (None), the DXGI list is kept as it is."""
    if devices is None:
        return gpus, primary
    pending = {}
    for name, free, driver in devices:
        pending.setdefault(name.strip().lower(), []).append((free, driver))
    kept = []
    chosen = gpus[primary] if primary is not None else None
    for gpu in gpus:
        if gpu["vendor"] != "nvidia":
            kept.append(gpu)
            continue
        matches = pending.get(gpu["name"].strip().lower())
        if not matches:
            continue  # a DXGI duplicate (or a device the driver doesn't run): not a separate GPU
        free, driver = matches.pop(0)
        gpu.update(free_vram_gb=free, driver=driver)
        kept.append(gpu)
    if chosen is not None and chosen not in kept:
        chosen = None
    if chosen is None:
        discrete = [g for g in kept if not g["integrated"]]
        chosen = max(discrete, key=lambda g: g["dedicated_vram_gb"]) if discrete else None
    return kept, (kept.index(chosen) if chosen is not None else None)


def _read_storage():
    directory = Path(os.environ.get("OLLAMA_MODELS") or Path.home() / ".ollama" / "models")
    ancestor = next(path for path in (directory, *directory.parents) if path.exists())
    usage = shutil.disk_usage(ancestor)
    return {"model_dir": str(directory), "free_gb": _gb(usage.free), "total_gb": _gb(usage.total)}


def _on_battery():
    from . import power

    return power.on_battery()


def _battery_percent():
    if sys.platform == "darwin":
        import psutil

        battery = psutil.sensors_battery()
        return None if battery is None else round(battery.percent)
    from . import power

    status = power._SystemPowerStatus()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status)):
        raise ctypes.WinError()
    if status.BatteryFlag == 128 or status.BatteryLifePercent == 255:
        return None
    return status.BatteryLifePercent


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _ollama_json(path):
    from . import models

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    with opener.open(models.ENDPOINT + path, timeout=1.5) as response:
        return json.load(response)


def _read_version():
    version = _ollama_json("/api/version")["version"]
    if not isinstance(version, str):
        raise ValueError("invalid Ollama version")
    return version


def _read_models():
    from . import models

    result = []
    for item in _ollama_json("/api/tags")["models"]:
        # Apply the predicate per row: duplicate names can have different metadata.
        if models.local_weight_names([item]):
            details = item.get("details") or {}
            # File sizes in decimal GB, like the Ollama library and the catalog (memory stays in GiB).
            result.append({"name": item["name"], "size_gb": round(item["size"] / 1e9, 1), "digest": item.get("digest") or "",
                           "parameter_size": details.get("parameter_size"), "quantization": details.get("quantization_level"),
                           "family": details.get("family")})
    return result


def _read_loaded():
    return [item["name"] for item in _ollama_json("/api/ps")["models"] if isinstance(item.get("name"), str)]


def inventory(settings=None, *, readers=None):
    """Return a JSON-ready snapshot. Override individual probes by name in readers.

    os, cpu, memory, adapters, storage, on_battery, battery_percent, version, models
    and loaded take no arguments. nvml takes an NVIDIA adapter count. llamacpp and
    colibri take settings and return a configured local URL or an empty string.
    """
    from . import models

    errors = []
    overrides = readers if readers is not None else {}

    def error(name, exc):
        message = " ".join(str(exc).split())[:160] or type(exc).__name__
        errors.append(f"{name}: {message}")

    def read(name, default, fallback, *args):
        try:
            return overrides.get(name, default)(*args)
        except Exception as exc:
            error(name, exc)
            return fallback

    if settings is None:
        from . import state

        settings = read("settings", state.load_settings, {})

    # All three requests share one wall-clock budget, including when Ollama stalls.
    jobs = {"version": _read_version, "models": _read_models, "loaded": _read_loaded}
    pool = ThreadPoolExecutor(max_workers=len(jobs))
    try:
        futures = {name: pool.submit(overrides.get(name, fn)) for name, fn in jobs.items()}
        os_info = read("os", _read_os, dict.fromkeys(("name", "version", "build", "release", "arch")))
        cpu = read("cpu", _read_cpu, {**dict.fromkeys(("name", "vendor", "arch", "cores_physical", "cores_logical")),
                                      "features": dict.fromkeys(_FEATURES)})
        memory = read("memory", _read_memory, {"total_gb": None, "available_gb": None})
        try:
            if sys.platform == "darwin" and "adapters" not in overrides:
                gpus, primary = _apple_gpu(cpu, memory)
            else:
                gpus, primary = _adapter_inventory(overrides.get("adapters", _read_adapters)())
        except Exception as exc:
            error("adapters", exc)
            gpus, primary = [], None
        if any(adapter["vendor"] == "nvidia" for adapter in gpus):
            gpus, primary = _reconcile_nvidia(gpus, primary, read("nvml", _read_nvml, None))
        storage = read("storage", _read_storage, {"model_dir": os.environ.get("OLLAMA_MODELS")
                       or os.path.expanduser(r"~\.ollama\models"), "free_gb": None, "total_gb": None})
        power = {"on_battery": read("on_battery", _on_battery, None),
                 "battery_percent": read("battery_percent", _battery_percent, None)}
        engines = {}
        for name, reader in (("llamacpp", models.llamacpp_url), ("colibri", models.colibri_url)):
            endpoint = read(name, reader, "", settings)
            engines[name] = {"configured": bool(endpoint), "endpoint": endpoint or None}

        done, _ = wait(futures.values(), timeout=1.6)
        replies = {"version": None, "models": [], "loaded": None}
        for name, future in futures.items():
            try:
                if future not in done:
                    raise TimeoutError("Ollama request timed out")
                replies[name] = future.result()
            except Exception as exc:
                error(name, exc)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    engines["ollama"] = {"endpoint": models.ENDPOINT, "version": replies["version"],
                         "running": replies["version"] is not None}
    return {"schema": 1, "os": os_info, "cpu": cpu, "memory": memory, "gpus": gpus, "primary_gpu": primary,
            "storage": storage, "power": power, "engines": engines, "models": replies["models"],
            "loaded": replies["loaded"], "errors": errors}
