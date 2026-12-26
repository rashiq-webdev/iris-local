"""Safety rails for a REAL model run of the evaluation lab (the owner's PC has an 8 GB GPU and little free RAM).

Reuses jarvis_core/agent/brainbench.py (its Ollama client, system monitor and sampling watch) and keeps its limits, with the
start rail raised for a long run:

    start:   free RAM >= MIN_FREE_RAM_MB (5000) and GPU memory used by anything but the model under test < MAX_OTHER_GPU_MB
             (3000); otherwise nothing is loaded and the run is recorded as "skipped: resources"
    during:  free RAM sampled every 0.5 s; under ABORT_FREE_RAM_MB (1200) the model is unloaded at once (that also ends the
             request in flight), the run stops before the next task and is recorded as aborted. No retry, no second attempt.
    after:   the model is unloaded (keep_alive 0) and /api/ps is checked.

One model, one run. Nothing here changes a setting or touches the owner's server.
"""
import time

from jarvis_core.agent import brainbench

MIN_FREE_RAM_MB = 5000
MAX_OTHER_GPU_MB = 3000
ABORT_FREE_RAM_MB = brainbench.ABORT_FREE_RAM_MB


class Rails:
    def __init__(self, model, *, engine=None, monitor=None, min_free_ram_mb=MIN_FREE_RAM_MB, max_other_gpu_mb=MAX_OTHER_GPU_MB,
                 abort_free_ram_mb=ABORT_FREE_RAM_MB, every=brainbench.SAMPLE_EVERY_S, clock=time.monotonic, sleep=time.sleep):
        self.model = model
        self.engine = engine or brainbench.OllamaEngine()
        self.monitor = monitor or brainbench.SystemMonitor()
        self.min_free_ram_mb, self.max_other_gpu_mb, self.abort_free_ram_mb = min_free_ram_mb, max_other_gpu_mb, abort_free_ram_mb
        self.every, self.clock, self.sleep = every, clock, sleep
        self.watch = None
        self.aborted = ""
        self.unloaded = None
        self.start_state = {}

    # ---- before
    def other_gpu_mb(self):
        used = self.monitor.gpu_used_mb()
        if used is None:
            return None
        ours = sum(float(item.get("size_vram") or 0) for item in self._loaded() if item.get("name") == self.model) / 2**20
        return used - ours

    def _loaded(self):
        try:
            return self.engine.loaded()
        except Exception:  # noqa: BLE001
            return []

    def preflight(self):
        """"" when the run may start, else the reason (which the caller records as 'skipped: resources')."""
        free, other = self.monitor.ram_free_mb(), self.other_gpu_mb()
        self.start_state = {"free_ram_mb": None if free is None else round(free), "other_gpu_mb": None if other is None else round(other),
                            "min_free_ram_mb": self.min_free_ram_mb, "max_other_gpu_mb": self.max_other_gpu_mb}
        if free is None or free < self.min_free_ram_mb:
            return f"free RAM {None if free is None else round(free)} MiB is under the {self.min_free_ram_mb:.0f} MiB needed to start"
        if other is not None and other >= self.max_other_gpu_mb:
            return f"GPU memory used by other processes is {round(other)} MiB (limit {self.max_other_gpu_mb:.0f} MiB)"
        return ""

    # ---- during
    def _on_abort(self):
        free = self.monitor.ram_free_mb()
        self.aborted = f"free RAM fell to {None if free is None else round(free)} MiB (rail {self.abort_free_ram_mb:.0f} MiB)"
        self.engine.unload(self.model)

    def __enter__(self):
        self.watch = brainbench.Watch(self.monitor, on_abort=self._on_abort, abort_free_mb=self.abort_free_ram_mb, every=self.every)
        self.watch.__enter__()
        return self

    def __exit__(self, *exc):
        self.watch.__exit__(*exc)
        self.finish()
        return False

    def should_stop(self):
        return self.aborted or ""

    # ---- after
    def finish(self, wait_seconds=20.0):
        """Unload the model under test and confirm it is gone."""
        self.engine.unload(self.model)
        deadline = self.clock() + wait_seconds
        while True:
            names = [item.get("name") for item in self._loaded()]
            if self.model not in names:
                self.unloaded = True
                return True
            if self.clock() >= deadline:
                self.unloaded = False
                return False
            self.sleep(0.5)

    def record(self):
        watch = self.watch
        return {"model": self.model, "start": self.start_state, "aborted": self.aborted or None, "unloaded_after": self.unloaded,
                "min_free_ram_mb": None if watch is None or watch.min_free_ram_mb is None else round(watch.min_free_ram_mb),
                "peak_gpu_used_mb": None if watch is None or watch.peak_gpu_used_mb is None else round(watch.peak_gpu_used_mb),
                "peak_ollama_ram_mb": None if watch is None or watch.peak_ollama_ram_mb is None else round(watch.peak_ollama_ram_mb),
                "memory_growth": [] if watch is None else watch.memory_growth(),
                "abort_rail_mb": self.abort_free_ram_mb}
