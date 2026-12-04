"""Community models (abliterated, uncensored, fine-tuned ...): a separate catalog, never mixed with the official one.

Rules this module enforces, so no other code has to remember them:
  * every entry is experimental and is never downloaded or selected automatically (``auto_download`` and
    ``onboarding`` must be absent or false);
  * the official catalog (``model_catalog``) and the recommendation engine do not see these entries;
  * nothing here grants a model any permission: authorization lives in the broker, outside the model;
  * only facts read from a live listing are kept (publisher, upstream model, quantization, digest, license, size).
"""

import json
import math
import re
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

CATALOG_PATH = Path(__file__).resolve().parents[1] / "config" / "community_catalog.json"

CATEGORIES = ("abliterated", "uncensored", "community-finetune", "reasoning", "coding", "multimodal")
MODIFICATIONS = ("abliterated", "uncensored-finetune", "fine-tune", "merge", "quantization-only")
SOURCE_HOSTS = ("ollama.com", "huggingface.co")

_ID = re.compile(r"[a-z0-9][a-z0-9.\-]{0,63}")
_PART = r"[a-z0-9][a-z0-9._\-]{0,63}"
_TAG = re.compile(rf"(?:{_PART}/)?{_PART}(:[A-Za-z0-9][A-Za-z0-9._\-]{{0,63}})?")  # tags such as 8b-q4_K_M keep their capitals
_DIGEST = re.compile(r"[0-9a-f]{12}|[0-9a-f]{64}")
_HF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._\-]{0,95}/[A-Za-z0-9][A-Za-z0-9._\-]{0,95}")
_INPUTS = ("text", "image")


class CommunityCatalogError(ValueError):
    """The community catalog could not be read or failed validation."""


def _fail(message):
    raise CommunityCatalogError(message)


def _object(value, field):
    if not isinstance(value, dict):
        _fail(f"{field} must be an object")
    return value


def _text(value, field, *, optional=False):
    if value is None and optional:
        return
    if not isinstance(value, str) or not value.strip() or len(value) > 400:
        _fail(f"{field} must be a short non-empty string")


def _positive(value, field, *, optional=False):
    if value is None and optional:
        return
    if type(value) not in (int, float) or isinstance(value, bool) or value <= 0 or not math.isfinite(value):
        _fail(f"{field} must be a positive number")


def _page(url, field, *, optional=False):
    if url is None and optional:
        return
    parsed = urlparse(url) if isinstance(url, str) else None
    if parsed is None or parsed.scheme != "https" or parsed.hostname not in SOURCE_HOSTS:
        _fail(f"{field} must be an https page on {' or '.join(SOURCE_HOSTS)}")


def _tri(value, field):
    if value is not None and type(value) is not bool:
        _fail(f"{field} must be true, false or null")


def _validate_entry(entry, index):
    entry = _object(entry, f"models[{index}]")
    model_id = entry.get("id")
    if not isinstance(model_id, str) or not _ID.fullmatch(model_id):
        _fail(f"models[{index}] has a missing or invalid id")
    where = model_id
    _text(entry.get("name"), f"{where}.name")
    if entry.get("category") not in CATEGORIES:
        _fail(f"{where}.category must be one of {CATEGORIES}")
    if entry.get("modification") not in MODIFICATIONS:
        _fail(f"{where}.modification must be one of {MODIFICATIONS}")
    _text(entry.get("publisher"), f"{where}.publisher")

    base = _object(entry.get("base_model"), f"{where}.base_model")
    _text(base.get("name"), f"{where}.base_model.name")
    _text(base.get("publisher"), f"{where}.base_model.publisher", optional=True)
    _page(base.get("url"), f"{where}.base_model.url", optional=True)

    _positive(entry.get("params_b"), f"{where}.params_b")
    _positive(entry.get("active_params_b"), f"{where}.active_params_b", optional=True)
    if type(entry.get("moe")) is not bool:
        _fail(f"{where}.moe must be a boolean")
    _text(entry.get("quantization"), f"{where}.quantization")
    _positive(entry.get("download_gb"), f"{where}.download_gb")
    _positive(entry.get("context_max"), f"{where}.context_max", optional=True)

    tag, repo = entry.get("ollama_tag"), entry.get("hf_repo")
    if tag is None and repo is None:
        _fail(f"{where} needs an ollama_tag or an hf_repo")
    if tag is not None:
        if not isinstance(tag, str) or not _TAG.fullmatch(tag):
            _fail(f"{where} has an invalid Ollama tag {tag!r}")
        if any(part == "cloud" or part.endswith("-cloud") for part in tag.split(":")):
            _fail(f"{where} has a cloud Ollama tag {tag!r}")
    if repo is not None and (not isinstance(repo, str) or not _HF.fullmatch(repo)):
        _fail(f"{where} has an invalid Hugging Face repo {repo!r}")
    digest = entry.get("listing_digest")
    if digest is not None and (not isinstance(digest, str) or not _DIGEST.fullmatch(digest)):
        _fail(f"{where}.listing_digest must be a hex digest or null")
    _page(entry.get("source_url"), f"{where}.source_url")

    inputs = entry.get("inputs")
    if not isinstance(inputs, list) or not inputs or any(item not in _INPUTS for item in inputs):
        _fail(f"{where}.inputs must be a non-empty list drawn from {_INPUTS}")
    _tri(entry.get("tools"), f"{where}.tools")
    _tri(entry.get("thinking"), f"{where}.thinking")

    license_info = _object(entry.get("license"), f"{where}.license")
    _text(license_info.get("name"), f"{where}.license.name")
    _tri(license_info.get("commercial"), f"{where}.license.commercial")
    limits = entry.get("known_limitations", [])
    if not isinstance(limits, list) or any(not isinstance(item, str) for item in limits):
        _fail(f"{where}.known_limitations must be a list of strings")

    # The hard rules: experimental, never automatic.
    if entry.get("status", "experimental") != "experimental":
        _fail(f"{where}.status must be experimental")
    for flag in ("auto_download", "onboarding", "recommended"):
        if entry.get(flag, False) is not False:
            _fail(f"{where}.{flag} must be false: community models are never automatic")
    verified = _object(entry.get("verified"), f"{where}.verified")
    _text(verified.get("date"), f"{where}.verified.date")
    _text(verified.get("source"), f"{where}.verified.source")
    return model_id, tag


def validate(catalog):
    _object(catalog, "catalog")
    if type(catalog.get("schema")) is not int or catalog["schema"] != 1:
        _fail("catalog.schema must be 1")
    entries = catalog.get("models")
    if not isinstance(entries, list):
        _fail("catalog.models must be a list")
    ids, tags = set(), set()
    for index, entry in enumerate(entries):
        model_id, tag = _validate_entry(entry, index)
        if model_id in ids:
            _fail(f"duplicate id {model_id!r}")
        ids.add(model_id)
        if tag is not None:
            if tag in tags:
                _fail(f"duplicate Ollama tag {tag!r}")
            tags.add(tag)
    _reject_official_collisions(ids, tags)


def _reject_official_collisions(ids, tags):
    """A community entry must not reuse an official id or Ollama tag: official tags are trusted by name (the owner
    installs them from the Ollama library), so a colliding community entry would inherit that trust."""
    from . import model_catalog

    for official in model_catalog.models():
        if official["id"] in ids:
            _fail(f"id {official['id']!r} collides with the official catalog")
        official_tag = official["engines"].get("ollama", {}).get("tag")
        if official_tag in tags:
            _fail(f"Ollama tag {official_tag!r} collides with the official catalog")


@lru_cache(maxsize=8)
def _read(path, mtime_ns):
    catalog = json.loads(path.read_text(encoding="utf-8-sig"))
    validate(catalog)
    return catalog


def load(path=CATALOG_PATH) -> dict:
    path = Path(path)
    try:
        path = path.resolve()
        return deepcopy(_read(path, path.stat().st_mtime_ns))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CommunityCatalogError(f"Could not read community catalog {path}: {exc}") from exc


def models() -> list[dict]:
    return load()["models"]


def by_id(model_id) -> dict | None:
    return next((entry for entry in models() if entry["id"] == model_id), None)


def by_tag(tag) -> dict | None:
    return next((entry for entry in models() if entry.get("ollama_tag") == tag), None)


def filtered(category=None, modification=None) -> list[dict]:
    """The entries for one category and/or modification type (the Community Models tab filters)."""
    return [entry for entry in models()
            if (category is None or entry["category"] == category)
            and (modification is None or entry["modification"] == modification)]


# Not shown in onboarding or recommendations, whatever the hardware: a community model is chosen by the user.
def onboarding_candidates() -> list[dict]:
    return []


def describe(entry, benchmarks=None) -> dict:
    """What the Community Models screen shows for one entry (spec section 2). No capability is granted here.

    benchmarks: the saved measurements for this model id (from the benchmark store), when there are any.
    """
    license_info = entry["license"]
    benchmarks = benchmarks or {}
    return {
        "id": entry["id"],
        "tag": entry.get("ollama_tag"),  # what select, trust, delete and the lab take
        "name": entry["name"],
        "experimental": True,
        "category": entry["category"],
        "modification": entry["modification"],
        "publisher": entry["publisher"],
        "base_model": deepcopy(entry["base_model"]),
        "license": {"name": license_info["name"], "url": license_info.get("url"),
                    "commercial": license_info.get("commercial"),
                    "restrictions": license_info.get("restrictions", ""),
                    "upstream": license_info.get("upstream_license")},
        "download_gb": entry["download_gb"],
        "quantization": entry["quantization"],
        "memory": entry.get("memory"),  # ESTIMATE until Jarvis measures this PC
        "engines": [name for name, value in (("ollama", entry.get("ollama_tag")), ("gguf", entry.get("hf_repo")))
                    if value],
        "tool_calling": {"claimed_by_listing": entry.get("tools"),
                         "verified_by_jarvis": bool(benchmarks.get("tools_verified"))},
        "benchmarks": benchmarks or None,
        "known_limitations": list(entry.get("known_limitations", [])),
        "may_download_automatically": False,
        "starts_in": "chat-only",  # extra capabilities need explicit approval and the permission broker (stage 2)
        "source_url": entry["source_url"],
        "verified": deepcopy(entry["verified"]),
    }


def may_activate(entry, user_selected_id) -> bool:
    """An experimental model becomes active only when the user picked exactly this one."""
    return bool(entry) and isinstance(user_selected_id, str) and user_selected_id == entry.get("id")
