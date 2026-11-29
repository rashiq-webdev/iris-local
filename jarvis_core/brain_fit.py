"""Select a local Fast model for one turn under GPU memory pressure."""

import threading
import time
from dataclasses import dataclass

from . import gpu
from .models import MODELS


@dataclass(frozen=True)
class Fit:
    model: str | None
    reason: str = ""


def decide_fit(chosen, free_mb, total_mb=None, *, approved_mb=gpu.LLM_MB, installed=(), loaded=()):
    """Use only Ollama Fast models. A result with model=None stops the local turn.

    All sizes are MiB. Unknown free memory preserves CPU-only operation.
    Installed names must identify local weights. Loaded names waive only the memory check.
    """
    if chosen not in MODELS:
        raise ValueError("Expected an approved everyday Ollama model.")
    need = approved_mb.get(chosen)
    loaded = loaded or ()
    if chosen in loaded or free_mb is None or need is None:
        return Fit(chosen)
    available = free_mb if total_mb is None else min(free_mb, total_mb)
    budget = available - gpu.HEADROOM_MB
    if need <= budget:
        return Fit(chosen)

    busy = f"The GPU is busy ({available} MiB free)."
    if installed is None:
        return Fit(None, f"{busy} Jarvis couldn't check which smaller models are installed.")
    smaller = [name for name in MODELS if name in installed and name in approved_mb
               and approved_mb[name] < need and (name in loaded or approved_mb[name] <= budget)]
    if smaller:
        model = max(smaller, key=approved_mb.__getitem__)
        return Fit(model, f"{busy} Using {model} for this turn.")
    return Fit(None, f"{busy} No smaller installed Fast model fits.")


class FreeMemoryCache:
    """Share one GPU reading, including an unavailable reading, for ten seconds."""

    def __init__(self, read, clock=time.monotonic):
        self._read = read
        self._clock = clock
        self._lock = threading.Lock()
        self._expires = float("-inf")
        self._value = None

    def get(self):
        with self._lock:
            if self._clock() >= self._expires:
                self._value = self._read()
                self._expires = self._clock() + 10
            return self._value


_free = FreeMemoryCache(gpu.free_mb)


def _installed_models():
    """Read the same local-weight evidence that LocalEngine.generate checks."""
    import httpx

    try:
        with httpx.Client(base_url=gpu.OLLAMA, timeout=1.5, trust_env=False) as client:
            response = client.get("/api/tags")
            response.raise_for_status()
            return {item["name"] for item in response.json()["models"]
                    if item.get("size", 0) > 0 and not item.get("remote_model") and not item.get("remote_host")}
    except (httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError):
        return None


def fit_for_turn(chosen, *, total_mb=None):
    """Read live Ollama inventory only when the GPU reading would displace the chosen model."""
    free = _free.get()
    initial = decide_fit(chosen, free, total_mb)
    if initial.model is not None:
        return initial
    loaded = gpu.loaded_models() or ()
    installed = () if chosen in loaded else _installed_models()
    return decide_fit(chosen, free, total_mb, installed=installed, loaded=loaded)
