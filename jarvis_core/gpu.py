"""GPU memory budget (Jarvis 2.0 milestone 4.4, finding B9).

The RTX 4070 Laptop has 8 GB. Measured 2026-11-27: the local model (qwen3.5:9b, 4k context) needs ~5.9 GB, English
Whisper 1.1 GB, Tamil Whisper 0.8 GB, the Kokoro voice 0.66 GB: together more than the card, so Ollama put only 83%
of the model on the GPU (the rest on the CPU: slower answers). Rules:

  - The local model comes first: a speech model goes on the GPU only if the model would still fit next to it
    (no reservation when the cloud brain handles every request, or the model is already loaded).
  - Optional models (Tamil Whisper) load when first needed, not at start, and are released after IDLE_SECONDS
    unused; before the local model loads, idle optional models are released to make room.
  - When free memory can't be read (no NVIDIA driver), nothing changes: models load as they did before.
"""
import gc
import json
import threading
import time
import urllib.request

from . import state

LLM_MB = {"qwen3.5:9b": 6000, "qwen3.5:4b": 3600}  # measured / estimated at 4k context, with a little margin
HEADROOM_MB = 350           # Windows' own use and spikes
IDLE_SECONDS = 600
OLLAMA = "http://127.0.0.1:11436"
_lock = threading.Lock()
_optional = {}  # name -> {"release": callable, "used": time}


def free_mb():
    """Free GPU memory in MB, or None when it can't be read."""
    try:
        import pynvml

        pynvml.nvmlInit()
        try:
            info = pynvml.nvmlDeviceGetMemoryInfo(pynvml.nvmlDeviceGetHandleByIndex(0))
            return int(info.free // 2**20)
        finally:
            pynvml.nvmlShutdown()
    except Exception:  # noqa: BLE001 - no NVIDIA driver / library: unknown
        return None


def loaded_models():
    """Local models Ollama has in memory now (names), or None when Ollama can't be asked."""
    try:
        with urllib.request.urlopen(OLLAMA + "/api/ps", timeout=1.5) as reply:
            return [model.get("name", "") for model in json.loads(reply.read()).get("models", [])]
    except Exception:  # noqa: BLE001
        return None


def speech_model(settings=None):
    """The local model a spoken turn runs on: the Voice profile's model (qwen3.5:4b by default), else the everyday one.
    Speech models (Tamil Whisper) only exist to serve voice, so this is the model to keep room for next to them."""
    from . import brain_profiles, runtime

    try:
        return brain_profiles.get("voice", settings)["model"] or runtime.MODELS[0]
    except Exception:  # noqa: BLE001 - an unreadable profile: the larger, safer answer
        return runtime.MODELS[0]


def llm_reserve(settings=None):
    """GPU memory to keep free for the local model: none when a local model is in memory already (the free memory we read
    already accounts for it, whichever of the Voice or everyday models it is) or the cloud handles everything; otherwise
    what the model a spoken turn will load needs. Before 2026-12-05 this always reserved the everyday 9B model (6000 MB):
    with the 4B Voice model loaded (or about to load) that sent Tamil Whisper to the CPU for no reason (25.7 s per turn
    in the 2026-12-01 Tamil call, against about 0.3 s on the GPU)."""
    from . import runtime

    settings = settings or state.load_settings()
    if runtime.cloud_for_all(settings):
        return 0
    loaded = loaded_models()
    if loaded:  # any local model in memory: its share is already out of the free memory
        return 0
    return LLM_MB.get(speech_model(settings), 6000)


def place(name, need_mb):
    """"cuda" or "cpu" for a model that needs need_mb of GPU memory (see the module docstring)."""
    free = free_mb()
    if free is None:
        return "cuda"
    reserve = llm_reserve()
    device = "cuda" if free - need_mb - reserve >= HEADROOM_MB else "cpu"
    state.audit("gpu", "placed", {"model": name, "device": device, "free_mb": free, "need_mb": need_mb,
                                  "reserved_for_llm_mb": reserve})
    return device


def optional(name, release):
    """Register a model that may be released when idle (release() drops it; it loads again when next needed)."""
    with _lock:
        _optional[name] = {"release": release, "used": time.monotonic()}


def touch(name):
    with _lock:
        if name in _optional:
            _optional[name]["used"] = time.monotonic()


def _release(name, why):
    entry = _optional.pop(name, None)
    if entry is None:
        return False
    try:
        entry["release"]()
    finally:
        gc.collect()
    state.audit("gpu", "released", {"model": name, "why": why})
    return True


def sweep(now=None):
    """Release optional models idle for IDLE_SECONDS (called every so often). Returns their names."""
    now = time.monotonic() if now is None else now
    with _lock:
        idle = [name for name, entry in _optional.items() if now - entry["used"] > IDLE_SECONDS]
        for name in idle:
            _release(name, "idle")
    return idle


def make_room(need_mb):
    """Before the local model loads: release optional models (least recently used first) until need_mb is free.
    Returns the names released."""
    released = []
    with _lock:
        for name in sorted(_optional, key=lambda key: _optional[key]["used"]):
            free = free_mb()
            if free is None or free >= need_mb + HEADROOM_MB:
                break
            if _release(name, "room for the local model"):
                released.append(name)
    return released
