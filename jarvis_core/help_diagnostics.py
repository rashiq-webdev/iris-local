"""Builds the READ-ONLY diagnostic snapshot that the Help Center's troubleshooting flows consume.

The snapshot is a small dict with a fixed set of fields (SNAPSHOT_FIELDS). Two layers keep it harmless:

1. An explicit allow-list of SOURCES: only the existing read-only status functions named in ALLOWED_SOURCES are ever
   called (version file, hardware inventory, last download outcome). Nothing here reads settings, tokens, keys,
   conversations, memory, audit logs or arbitrary files, and nothing here changes state. Sources are injectable, so
   tests (and the phone app) pass fakes; the default sources are imported lazily and only run on a real PC.
2. An allow-list of FIELDS and VALUES (``normalize_snapshot``): every field is coerced to a bool, a bounded number or
   a value from a fixed set; anything else becomes "unknown"/None. The only free text is ``last_error``, which passes
   through help_errors.sanitize_text (paths, user names, IP addresses, host names, URLs, e-mail addresses, Wi-Fi names,
   keys and tokens removed) and is capped. Unknown keys are dropped, so a path or token under any other name cannot
   get through.
"""
import math
import re

from . import help_errors, help_registry

SNAPSHOT_VERSION = 1
_VERSION = re.compile(r"^\d{1,3}\.\d{1,3}\.\d{1,3}(-beta\.\d{1,3}(\.\d{1,3})?)?$")

ENUMS = {
    "platform": ("windows", "android"),
    "engine_health": ("ok", "down", "starting", "unknown"),
    "model_status": ("ready", "not_selected", "not_installed", "incompatible", "downloading", "download_interrupted",
                     "failed", "unknown"),
    "connectivity": ("online", "offline", "timeout", "pc_unreachable", "pc_reachable", "unknown"),
    "pairing": ("paired", "unpaired", "failed", "expired", "unknown"),
}
BOOLS = ("setup_ready", "model_fits", "on_battery")
NUMBERS = {  # name -> (min, max)
    "free_storage_gb": (0, 1_000_000), "needed_storage_gb": (0, 1_000_000), "free_memory_gb": (0, 100_000),
    "needed_memory_gb": (0, 100_000), "installed_model_count": (0, 100_000),
}
AVAILABILITY = ("available", "needs_pc", "needs_grant", "needs_permission", "experimental", "unavailable", "unknown")
PERMISSIONS = {
    "microphone": ("granted", "denied", "unknown"), "overlay": ("granted", "denied", "unknown"),
    "notification_access": ("granted", "denied", "unknown"), "camera": ("granted", "denied", "unknown"),
    "battery_optimization": ("exempt", "optimized", "granted", "denied", "unknown"),
}
SERVICES = {
    "background_service": ("running", "stopped", "unknown"), "companion": ("installed", "on", "off", "missing", "unknown"),
    "updater": ("ok", "failed", "unknown"), "startup": ("ok", "failed", "unknown"),
    "privacy_mode": ("on", "off", "unknown"), "video_engine": ("python", "native", "unknown"),
    "video_stream": ("ok", "failed", "fell_back", "unknown"), "remote_display": ("ok", "blank", "unknown"),
    "remote_latency": ("good", "high", "unknown"), "speech": ("ok", "failed", "unknown"),
    "bluetooth_audio": ("connected", "disconnected", "unknown"), "audio_input": ("ok", "silent", "unknown"),
}
SNAPSHOT_FIELDS = ("snapshot_version", "app_version", *ENUMS, *BOOLS, *NUMBERS, "features", "permissions", "services",
                   "last_error")
ALLOWED_SOURCES = ("version", "inventory", "last_download")
MAX_FEATURES = 64


def _number(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return round(float(value), 2) if low <= value <= high else None


def normalize_snapshot(raw):
    """Coerce any dict to the allow-listed snapshot shape. Missing or invalid values are dropped (unknown)."""
    raw = raw if isinstance(raw, dict) else {}
    out = {"snapshot_version": SNAPSHOT_VERSION}
    version = raw.get("app_version")
    if isinstance(version, str) and _VERSION.match(version):
        out["app_version"] = version
    for name, allowed in ENUMS.items():
        value = raw.get(name)
        if isinstance(value, str) and value in allowed:
            out[name] = value
    for name in BOOLS:
        if isinstance(raw.get(name), bool):
            out[name] = raw[name]
    for name, (low, high) in NUMBERS.items():
        value = _number(raw.get(name), low, high)
        if value is not None:
            out[name] = int(value) if name == "installed_model_count" else value
    for group, allowed_by_key in (("permissions", PERMISSIONS), ("services", SERVICES)):
        values = raw.get(group)
        if isinstance(values, dict):
            kept = {k: v for k, v in values.items() if k in allowed_by_key and isinstance(v, str) and v in allowed_by_key[k]}
            if kept:
                out[group] = kept
    features = raw.get("features")
    if isinstance(features, dict):
        kept = {k: v for k, v in list(features.items())[:MAX_FEATURES]
                if isinstance(k, str) and help_registry.is_feature(k) and isinstance(v, str) and v in AVAILABILITY}
        if kept:
            out["features"] = kept
    if "last_error" in raw:
        error = raw["last_error"]
        out["last_error"] = help_errors.sanitize_text(error) if isinstance(error, str) and error.strip() else None
    return out


# --- default sources: existing read-only functions, imported lazily ---------------------------------------------------
def _source_version():
    from . import updates

    return {"app_version": updates.current()}


def _source_inventory():
    from . import hardware

    inventory = hardware.inventory(settings={})
    engines = inventory.get("engines") if isinstance(inventory.get("engines"), dict) else {}
    ollama = engines.get("ollama") if isinstance(engines.get("ollama"), dict) else {}
    memory = inventory.get("memory") if isinstance(inventory.get("memory"), dict) else {}
    storage = inventory.get("storage") if isinstance(inventory.get("storage"), dict) else {}  # only free_gb is kept
    power = inventory.get("power") if isinstance(inventory.get("power"), dict) else {}
    found = {"free_memory_gb": memory.get("available_gb"), "free_storage_gb": storage.get("free_gb"),
             "on_battery": power.get("on_battery"), "installed_model_count": len(inventory.get("models") or [])}
    if "running" in ollama:
        found["engine_health"] = "ok" if ollama["running"] else "down"
    return found


def _source_last_download():
    from . import model_downloads

    history = model_downloads.history(1)
    if history and isinstance(history[-1], dict) and history[-1].get("outcome") == "failed":
        return {"model_status": "failed"}
    return {}


DEFAULT_SOURCES = {"version": _source_version, "inventory": _source_inventory, "last_download": _source_last_download}


def build_snapshot(sources=None, extra=None):
    """Build the snapshot from allow-listed sources plus the caller's own facts (`extra`: connectivity, pairing,
    permissions, services, needed storage/memory, last error ... whatever the app on that device knows).

    `sources` maps allow-listed names to zero-argument callables returning a dict (default: the real read-only
    functions). A name outside ALLOWED_SOURCES raises ValueError. A source that fails is skipped and recorded in
    ``sources_failed`` (names only). `extra` is normalised exactly like source output and wins over sources."""
    chosen = DEFAULT_SOURCES if sources is None else sources
    unknown = set(chosen) - set(ALLOWED_SOURCES)
    if unknown:
        raise ValueError(f"not an allowed diagnostic source: {sorted(unknown)}")
    merged, failed = {}, []
    for name in ALLOWED_SOURCES:
        if name not in chosen:
            continue
        try:
            reply = chosen[name]()
        except Exception:  # noqa: BLE001 - a broken probe must not break Help
            failed.append(name)
            continue
        if isinstance(reply, dict):
            merged.update(reply)
    if isinstance(extra, dict):
        for key, value in extra.items():
            if isinstance(value, dict) and isinstance(merged.get(key), dict):
                merged[key] = {**merged[key], **value}
            else:
                merged[key] = value
    snapshot = normalize_snapshot(merged)
    snapshot.setdefault("platform", "windows")
    snapshot["sources_failed"] = failed
    return snapshot
