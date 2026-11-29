"""What this PC can run, and the matching setup (Jarvis 2.0 milestone 5.1).

    jarvis-settings hardware          # shows the hardware, the tier and what it recommends

Tiers (graphics memory decides most; RAM and CPU decide without an NVIDIA GPU):
  lite         no usable GPU, < 16 GB RAM      qwen3.5:4b on the CPU, eco profile, speech on the CPU
  balanced     6-7 GB VRAM, or no GPU + 16 GB+ qwen3.5:4b, balanced profile
  performance  8-11 GB VRAM (this RTX 4070)    qwen3.5:9b, balanced profile (4k context: the model stays 100% on the
                                               GPU next to Whisper + Kokoro, measured 2026-11-27), speech on the GPU
  pro          12 GB+ VRAM                     qwen3.5:9b, performance profile (8k context), everything on the GPU
It only recommends: settings change when the user applies them (`jarvis-settings profile ...`).
"""
import os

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
