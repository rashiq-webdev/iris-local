"""Load the bundled model catalog and validate local Ollama pull names."""

import json
import math
import re
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

CATALOG_PATH = Path(__file__).resolve().parents[1] / "config" / "model_catalog.json"
PURPOSES = ("lite", "voice", "balanced", "coding", "deep")

_ID = re.compile(r"[a-z0-9][a-z0-9.\-]{0,63}")
_TAG = re.compile(r"[a-z0-9][a-z0-9._\-]{0,63}(:[a-z0-9][a-z0-9._\-]{0,63})?")
_STATUSES = ("supported", "candidate", "experimental")


class CatalogError(ValueError):
    """The catalog could not be read or failed validation."""


def _object(value, field):
    if not isinstance(value, dict):
        raise CatalogError(f"{field} must be an object")
    return value


def _positive(value, field):
    if type(value) not in (int, float) or value <= 0:
        raise CatalogError(f"{field} must be a positive number")
    if isinstance(value, float) and not math.isfinite(value):
        raise CatalogError(f"{field} must be finite")


def _validate(catalog):
    _object(catalog, "catalog")
    schema = catalog.get("schema")
    if type(schema) is not int or schema != 1:
        raise CatalogError("catalog.schema must be 1")
    entries = catalog.get("models")
    if not isinstance(entries, list):
        raise CatalogError("catalog.models must be a list")

    ids = set()
    tags = set()
    for index, entry in enumerate(entries):
        _object(entry, f"models[{index}]")
        model_id = entry.get("id")
        if not isinstance(model_id, str) or not _ID.fullmatch(model_id):
            raise CatalogError(f"models[{index}] has a missing or invalid id")
        if model_id in ids:
            raise CatalogError(f"duplicate id {model_id!r}")
        ids.add(model_id)

        engines = _object(entry.get("engines"), f"{model_id}.engines")
        if "ollama" in engines:
            ollama = _object(engines["ollama"], f"{model_id}.engines.ollama")
            tag = ollama.get("tag")
            if not isinstance(tag, str) or not _TAG.fullmatch(tag):
                raise CatalogError(f"{model_id} has an invalid Ollama tag {tag!r}")
            if any(part == "cloud" or part.endswith("-cloud") for part in tag.split(":")):
                raise CatalogError(f"{model_id} has a cloud Ollama tag {tag!r}")
            if tag in tags:
                raise CatalogError(f"duplicate Ollama tag {tag!r}")
            tags.add(tag)
            _positive(ollama.get("download_gb"), f"{model_id}.ollama.download_gb")

        _positive(entry.get("params_b"), f"{model_id}.params_b")
        license_info = _object(entry.get("license"), f"{model_id}.license")
        if type(license_info.get("commercial")) is not bool:
            raise CatalogError(f"{model_id}.license.commercial must be a boolean")
        purposes = entry.get("purposes")
        if not isinstance(purposes, list) or any(p not in PURPOSES for p in purposes):
            raise CatalogError(f"{model_id}.purposes must be a list drawn from {PURPOSES}")
        if entry.get("status") not in _STATUSES:
            raise CatalogError(f"{model_id}.status must be one of {_STATUSES}")


@lru_cache(maxsize=16)
def _read(path, mtime_ns):
    # The timestamp participates in the cache key.
    catalog = json.loads(path.read_text(encoding="utf-8-sig"))
    _validate(catalog)
    return catalog


def load(path=CATALOG_PATH) -> dict:
    """Return a caller-owned copy so edits cannot poison later lookups."""
    path = Path(path)
    try:
        path = path.resolve()
        return deepcopy(_read(path, path.stat().st_mtime_ns))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CatalogError(f"Could not read catalog {path}: {exc}") from exc


def models() -> list[dict]:
    return load()["models"]


def by_id(model_id) -> dict | None:
    return next((entry for entry in models() if entry["id"] == model_id), None)


def by_tag(tag) -> dict | None:
    for entry in models():
        ollama = entry["engines"].get("ollama")
        if ollama is not None and ollama["tag"] == tag:
            return entry
    return None


def estimate_gb(entry, context_tokens) -> float:
    memory = entry["memory"]
    return round(
        memory["weights_gb"]
        + memory["kv_gb_per_8k"] * context_tokens / 8192
        + memory["overhead_gb"],
        1,
    )
