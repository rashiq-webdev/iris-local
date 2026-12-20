"""Peak RAM and VRAM during a run. Read-only sampling; values are None (never 0) when they can not be read.

RAM: psutil system memory in use (GB) and this process' RSS. VRAM: NVML used memory of GPU 0 through pynvml (the same
library jarvis_core/gpu.py and hardware.py use); gpu.free_mb() is the fallback for the free side only. Nothing here
loads a model.
"""
import threading
import time


def _ram():
    try:
        import psutil

        return psutil.virtual_memory().used / 2**30, psutil.Process().memory_info().rss / 2**30
    except Exception:  # noqa: BLE001
        return None, None


def vram_used_mb():
    try:
        import pynvml

        pynvml.nvmlInit()
        try:
            info = pynvml.nvmlDeviceGetMemoryInfo(pynvml.nvmlDeviceGetHandleByIndex(0))
            return int(info.used // 2**20)
        finally:
            pynvml.nvmlShutdown()
    except Exception:  # noqa: BLE001 - no NVIDIA driver or library
        return None


class Sampler:
    """Samples in a background thread every `interval` seconds, plus once at start and once at stop."""

    def __init__(self, interval=0.5, ram=_ram, vram=vram_used_mb):
        self.interval, self._ram, self._vram = interval, ram, vram
        self.system_ram, self.process_rss, self.vram = [], [], []
        self._stop = threading.Event()
        self._thread = None

    def _sample(self):
        used, rss = self._ram()
        if used is not None:
            self.system_ram.append(used)
        if rss is not None:
            self.process_rss.append(rss)
        v = self._vram()
        if v is not None:
            self.vram.append(v)

    def __enter__(self):
        self._sample()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="eval-resource-sampler")
        self._thread.start()
        return self

    def _loop(self):
        while not self._stop.wait(self.interval):
            self._sample()

    def __exit__(self, *exc):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        self._sample()
        return False

    def peaks(self):
        def top(values, digits):
            return round(max(values), digits) if values else None
        return {"peak_system_ram_gb": top(self.system_ram, 2), "peak_process_rss_gb": top(self.process_rss, 3),
                "peak_vram_mb": top(self.vram, 0), "samples": len(self.system_ram)}


def merge_peaks(items):
    """Run-level peaks from per-task peaks (None when no task could be sampled)."""
    out = {}
    for key in ("peak_system_ram_gb", "peak_process_rss_gb", "peak_vram_mb"):
        values = [item[key] for item in items if item and item.get(key) is not None]
        out[key] = max(values) if values else None
    return out
