"""Persist local Ollama memory measurements for fully GPU-resident catalog models."""

import json
import math
from datetime import datetime, timezone
from threading import Lock

import httpx

from . import model_catalog, models, state


_LOCK = Lock()
_GIB = 2**30


def _ps():
    with httpx.Client(base_url=models.ENDPOINT, timeout=2.0, trust_env=False) as client:
        response = client.get("/api/ps")
        response.raise_for_status()
        return response.json()["models"]


def _valid_number(value):
    if type(value) is int:
        return True
    return type(value) is float and math.isfinite(value)


def _valid(sample):
    if not isinstance(sample, dict):
        return False
    vram = sample.get("vram_gb")
    ram = sample.get("ram_gb")
    context = sample.get("context_tokens")
    return (
        _valid_number(vram) and vram > 0
        and _valid_number(ram) and ram >= 0
        and type(context) is int and context > 0
    )


def _read():
    path = state.ROOT / "model_measurements.json"
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    if not isinstance(saved, dict):
        return {}
    ids = {entry["id"] for entry in model_catalog.models()}
    return {key: sample for key, sample in saved.items() if key in ids and _valid(sample)}


def measured() -> dict:
    try:
        return _read()
    except Exception:
        return {}


def record_loaded() -> list[str]:
    try:
        # Serialize sampling as well as the merge so a slower, older poll
        # cannot overwrite a newer observation from another request.
        with _LOCK:
            items = _ps()
            at = datetime.now(timezone.utc).isoformat()
            updates = {}
            for item in items:
                if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                    continue
                size = item.get("size")
                vram = item.get("size_vram")
                if type(size) is not int or type(vram) is not int or size <= 0 or size != vram:
                    continue
                entry = model_catalog.by_tag(item["name"])
                if entry is None:
                    continue
                sample = {
                    "vram_gb": round(vram / _GIB, 2),
                    "ram_gb": round((size - vram) / _GIB, 2),
                    "context_tokens": item.get("context_length"),
                    "at": at,
                }
                if _valid(sample):
                    updates[entry["id"]] = sample
            if updates:
                saved = _read()
                saved.update(updates)
                state.atomic_write(state.ROOT / "model_measurements.json",
                                   json.dumps(saved, allow_nan=False))
            return list(updates)
    except Exception:
        return []
