"""Pure fit classification and ranking for the AI Hub."""

from math import isfinite

from .model_catalog import estimate_gb
from .branding import ASSISTANT_NAME

# Windows and Jarvis keep more RAM on machines with at least 32 GB.
RAM_RESERVE_GB = 4.0
LARGE_RAM_THRESHOLD_GB = 32.0
LARGE_RAM_RESERVE_GB = 6.0

# Dedicated VRAM reserves, in GB. Speech moves to RAM on CPU-only PCs.
VRAM_HEADROOM_GB = 0.35
SPEECH_GB = 1.8  # English Whisper and Kokoro
TAMIL_EXTRA_GB = 0.8
ENCODER_GB = 0.4
REDUCED_CONTEXT = 2048

_USABLE = {"compatible", "compatible_reduced_context", "cpu_fallback"}
_PLACEMENT_ORDER = {"gpu": 0, "hybrid": 1, "cpu": 2}


def _active(entry):
    active = entry.get("active_params_b")
    return entry["params_b"] if active is None else active


def _primary_discrete(hw):
    index = hw.get("primary_gpu")
    gpus = hw.get("gpus") or []
    if type(index) is int and 0 <= index < len(gpus):
        gpu = gpus[index] or {}
        if gpu.get("integrated") is False or gpu.get("unified"):
            return gpu
    return None


def _budgets(hw, workload, gpu):
    speech = workload.get("speech_on_gpu_gb")
    speech = SPEECH_GB if speech is None else speech
    if workload.get("tamil_speech"):
        speech += TAMIL_EXTRA_GB

    total = (hw.get("memory") or {}).get("total_gb") or 0
    reserve = LARGE_RAM_RESERVE_GB if total >= LARGE_RAM_THRESHOLD_GB else RAM_RESERVE_GB
    if gpu is None:
        return 0.0, max(0.0, total - reserve - speech)

    dedicated = gpu.get("dedicated_vram_gb") or 0
    encoder = ENCODER_GB if workload.get("streaming") else 0
    other = workload.get("other_model_gb") or 0
    if gpu.get("unified"):
        # Apple silicon: the GPU's share is the same memory, so there is no RAM besides it. Speech does not run on a Mac yet.
        return max(0.0, dedicated - VRAM_HEADROOM_GB - encoder - other), 0.0
    return (
        max(0.0, dedicated - VRAM_HEADROOM_GB - speech - encoder - other),
        max(0.0, total - reserve),
    )


def _need(entry, tokens, measurement, discrete):
    if measurement and measurement.get("context_tokens") == tokens:
        field = "vram_gb" if discrete else "ram_gb"
        value = measurement.get(field)
        if type(value) in (int, float) and isfinite(value) and value > 0:
            return value, True
    return estimate_gb(entry, tokens), False


def classify(entry, hw, *, workload=None, purpose=None, context_tokens=None,
             measured=None, installed=False) -> dict:
    gpu = _primary_discrete(hw)
    gpu_budget, ram_budget = _budgets(hw, workload or {}, gpu)
    tokens = context_tokens
    if tokens is None:
        tokens = (entry.get("context") or {}).get("recommended_tokens") or 4096

    need, real = _need(entry, tokens, measured, gpu is not None)
    ollama = (entry.get("engines") or {}).get("ollama")
    cpu = hw.get("cpu") or {}
    memory = hw.get("memory") or {}
    free = (hw.get("storage") or {}).get("free_gb")
    placement = None
    active = _active(entry)

    if ollama is None:
        kind = "incompatible"
        reason = f"{ASSISTANT_NAME} can't run this model with Ollama (0 supported engines)."
    elif not installed and free is not None and ollama["download_gb"] + 2 > free:
        kind = "insufficient_storage"
        reason = (
            f"The {ollama['download_gb']:g} GB download needs 2 GB of extra disk "
            f"space and only {free:g} GB is free."
        )
    elif cpu.get("arch") == "x86":
        kind = "incompatible"
        reason = "This PC has a 32-bit processor."
    else:
        if gpu is not None and need <= gpu_budget:
            kind, placement = "compatible", "gpu"
        elif gpu is not None and tokens > REDUCED_CONTEXT:
            reduced, reduced_real = _need(entry, REDUCED_CONTEXT, measured, True)
            if reduced <= gpu_budget:
                kind, placement = "compatible_reduced_context", "gpu"
                tokens, need, real = REDUCED_CONTEXT, reduced, reduced_real

        amount = f"{'' if real else 'about '}{need:.1f} GB"
        if placement == "gpu":
            name = gpu.get("name") or gpu.get("vendor") or "dedicated GPU"
            short = f" ({tokens // 1024}k context)" if tokens < REDUCED_CONTEXT * 2 else ""
            reason = (
                f"Fits on the {name}{short}: needs {amount} of the {gpu_budget:.1f} GB available for AI "
                f"next to {ASSISTANT_NAME}'s voices."
            )
        elif need > ram_budget + gpu_budget:
            kind = "insufficient_memory"
            reason = (
                f"Needs {amount}, exceeding the {ram_budget + gpu_budget:.1f} GB "
                "combined memory budget."
            )
        elif active > 14:
            # It fits in memory, but every token reads all those weights from RAM: very slow on the processor.
            placement = "cpu" if gpu is None else "hybrid"
            kind = "slow"
            reason = (
                f"Fits in memory (needs {amount}), but its {active:g}B active parameters don't fit on the GPU, so "
                "replies would be very slow."
            )
        else:
            placement = "cpu" if gpu is None else "hybrid"
            kind = "cpu_fallback" if active <= 4.5 else "slow"
            where = ("from RAM on the processor" if placement == "cpu"
                     else "split between the graphics card and RAM")
            reason = (
                f"Runs {where}: needs {amount} of the {ram_budget + gpu_budget:.1f} GB available for AI "
                f"({active:g}B active parameters)."
            )

        if placement and entry.get("status") == "experimental":
            kind = "experimental"
            reason = f"Experimental model. {reason}"

    reasons = [reason]
    if memory.get("total_gb") is None:
        reasons.append("Couldn't read this PC's memory")

    warnings = []
    engine = (hw.get("engines") or {}).get("ollama") or {}
    if engine.get("running") is False:
        warnings.append("Ollama isn't running yet")
    available = memory.get("available_gb")
    if available is not None and available < need:
        warnings.append(f"Only {available:.1f} GB of RAM is currently available.")
    if (placement == "cpu" and cpu.get("arch") == "x64"
            and (cpu.get("features") or {}).get("avx2") is False):
        warnings.append("This CPU lacks AVX2, so the processor runs local models slowly")
    if (placement in ("gpu", "hybrid") and need > 6
            and (hw.get("power") or {}).get("on_battery")):
        warnings.append("On battery: larger models drain the battery quickly")

    return {
        "id": entry["id"],
        "class": kind,
        "placement": placement,
        "context_tokens": tokens,
        "need_gb": need,
        "estimate": not real,
        "measured": real,
        "gpu_budget_gb": gpu_budget,
        "ram_budget_gb": ram_budget,
        "reasons": reasons,
        "warnings": warnings,
    }


def recommend(entries, hw, *, purpose, workload=None, installed=(), measured=None,
              limit=3, allow_noncommercial=False) -> list[dict]:
    installed = set(installed)
    measurements = measured or {}
    candidates = []
    slow = []
    for entry in entries:
        if purpose not in entry["purposes"]:
            continue
        present = entry["id"] in installed
        result = classify(
            entry, hw, workload=workload, purpose=purpose,
            installed=present, measured=measurements.get(entry["id"]),
        )
        if not allow_noncommercial and not entry["license"]["commercial"]:
            continue
        # Voice and Lite run Jarvis's commands, so they need tool calling (Gemma 3 has none).
        if purpose in ("voice", "lite") and (entry.get("capabilities") or {}).get("tools") is not True:
            continue
        kind = result["class"]
        if kind not in _USABLE and kind != "slow":
            continue
        quality = _active(entry) if purpose in ("lite", "voice") else -entry["params_b"]
        tested = entry["status"] != "supported"
        # Voice: a model proven in Jarvis Live calls ("good") stays first until another one proves better (spec 13).
        voice = {"good": 0, "untested": 1}.get((entry.get("capabilities") or {}).get("voice_conversation"), 2)
        rank = (
            _PLACEMENT_ORDER[result["placement"]],
            kind == "compatible_reduced_context",
            voice if purpose == "voice" else 0,
            quality,
            tested,
            not present,
        )
        pool = slow if kind == "slow" else candidates
        pool.append((rank, result))

    ranked = sorted(candidates or slow, key=lambda pair: pair[0])
    results = []
    for _, result in ranked[:max(0, limit)]:
        result["fit_class"] = result["class"]  # how it fits (e.g. "slow"), kept for the card
        result["class"] = "recommended"
        result["reasons"][0] = f"Recommended for {purpose}: {result['reasons'][0]}"
        results.append(result)
    return results


def reflex_only(entries, hw, workload=None) -> bool:
    return not any(
        (entry.get("capabilities") or {}).get("tools") is True
        and classify(entry, hw, workload=workload)["class"] in _USABLE
        for entry in entries
    )
