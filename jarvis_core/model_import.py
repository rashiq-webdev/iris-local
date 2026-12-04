"""Bring your own model: GGUF files, models already in Ollama, and local inference endpoints.

Everything imported is untrusted and experimental: it starts chat-only (model_trust) and is used only when the user
picks it. What this module guarantees:
  * A GGUF file is parsed with hard limits (header, metadata and tensor table; no code is run, no template or script
    from the file is passed on) and hashed. Ollama then receives the raw file as a blob and creates the model from it
    with NO Modelfile text from us: no TEMPLATE, SYSTEM, PARAMETER or ADAPTER lines.
  * Only a local, regular, non-symlink ``.gguf`` file can be imported (no network paths, no device paths).
  * A local endpoint must be on this PC (loopback, plain http, no credentials in the URL, no redirects).
  * Nothing here downloads from the internet, and nothing here grants a model a permission.
The record kept for each import has no file path (only the file name, size and hash) and no model text.
"""

import hashlib
import json
import os
import re
import struct
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx

from . import community_catalog, model_catalog, models, state

KINDS = ("gguf", "ollama", "endpoint")
MIN_BYTES = 1 << 20
MAX_BYTES = 120 << 30
_MAX_KV, _MAX_TENSORS, _MAX_STRING, _MAX_ARRAY = 4096, 100_000, 1 << 20, 4_000_000
_MAX_HEADER_BYTES = 256 << 20
_SLUG = re.compile(r"[a-z0-9][a-z0-9._\-]{0,40}")
_TAG = re.compile(r"(?:[a-z0-9][a-z0-9._\-]{0,63}/)?[a-z0-9][a-z0-9._\-]{0,63}(?::[A-Za-z0-9][A-Za-z0-9._\-]{0,63})?")
_HOSTS = ("127.0.0.1", "localhost", "::1")
_FILE = "model-imports.json"
NAMESPACE = "imported"


class ModelImportError(ValueError):
    """The thing offered for import was refused (the message says why, in plain words)."""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------ the registry

def _path():
    return state.ROOT / _FILE


def _read():
    try:
        saved = json.loads(_path().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError, UnicodeError):
        return {}
    items = saved.get("models") if isinstance(saved, dict) else None
    return {key: value for key, value in (items or {}).items()
            if isinstance(value, dict) and value.get("kind") in KINDS and isinstance(value.get("tag"), str)}


def _write(items):
    state.atomic_write(_path(), json.dumps({"schema": 1, "models": items}, ensure_ascii=False, allow_nan=False, indent=1))


def records() -> list[dict]:
    return [dict(value, id=key) for key, value in sorted(_read().items())]


def by_tag(tag) -> dict | None:
    return next((item for item in records() if item["tag"] == tag), None)


def _remember(record):
    items = _read()
    items[record["id"]] = {key: value for key, value in record.items() if key != "id"}
    _write(items)
    state.audit("model_import", record["kind"], {"model": record["tag"]})
    return record


def remove(model, *, confirmed, delete_weights=False) -> dict:
    """Forget an import (and, for a GGUF import, optionally remove its weights from Ollama). Also revokes its tools."""
    if confirmed is not True:
        raise ModelImportError("Confirm before removing a model.")
    from . import model_trust

    item = next((rec for rec in records() if model in (rec["id"], rec["tag"])), None)
    if item is None:
        raise ModelImportError("That model was not imported through Jarvis.")
    model_trust.revoke(item["tag"])
    items = _read()
    items.pop(item["id"], None)
    _write(items)
    deleted = False
    if delete_weights and item["kind"] == "gguf":
        with _client() as client:
            response = client.request("DELETE", "/api/delete", json={"model": item["tag"]})
            deleted = response.status_code == 200
    state.audit("model_import", "removed", {"model": item["tag"], "weights_deleted": deleted})
    return {"removed": item["tag"], "weights_deleted": deleted}


def _client():
    return httpx.Client(base_url=models.ENDPOINT, timeout=httpx.Timeout(600, connect=3), trust_env=False)


# ------------------------------------------------------------------ GGUF files

_FIXED = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
_WANTED_NUMBERS = ("general.file_type", "general.quantization_version")
_FILE_TYPES = {0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 7: "Q8_0", 8: "Q5_0", 9: "Q5_1", 10: "Q2_K", 11: "Q3_K_S",
               12: "Q3_K_M", 13: "Q3_K_L", 14: "Q4_K_S", 15: "Q4_K_M", 16: "Q5_K_S", 17: "Q5_K_M", 18: "Q6_K",
               32: "BF16"}


class _Reader:
    """Bounded little-endian reads from the start of a file."""

    def __init__(self, handle, size):
        self.handle, self.size, self.read_bytes = handle, size, 0

    def take(self, count):
        if count < 0 or self.read_bytes + count > _MAX_HEADER_BYTES or self.handle.tell() + count > self.size:
            raise ModelImportError("This file's header is damaged or too large to be a model.")
        data = self.handle.read(count)
        if len(data) != count:
            raise ModelImportError("This file ends in the middle of its header.")
        self.read_bytes += count
        return data

    def skip(self, count):
        if count < 0 or self.read_bytes + count > _MAX_HEADER_BYTES or self.handle.tell() + count > self.size:
            raise ModelImportError("This file's header is damaged or too large to be a model.")
        self.handle.seek(count, os.SEEK_CUR)
        self.read_bytes += count

    def u32(self):
        return struct.unpack("<I", self.take(4))[0]

    def u64(self):
        return struct.unpack("<Q", self.take(8))[0]

    def string(self, keep=True, limit=_MAX_STRING):
        length = self.u64()
        if length > limit:
            raise ModelImportError("This file has an oversized text field in its header.")
        if keep:
            return self.take(length).decode("utf-8", "replace")
        self.skip(length)
        return None


def _value(reader, kind, keep):
    if kind in _FIXED:
        raw = reader.take(_FIXED[kind]) if keep else reader.skip(_FIXED[kind])
        if not keep:
            return None
        if kind in (4, 10):
            return int.from_bytes(raw, "little")
        return int.from_bytes(raw, "little", signed=kind in (1, 3, 5, 11)) if kind not in (6, 12, 7) else None
    if kind == 8:
        return reader.string(keep=keep)
    if kind == 9:
        inner, count = reader.u32(), reader.u64()
        if count > _MAX_ARRAY:
            raise ModelImportError("This file has an oversized list in its header.")
        if inner in _FIXED:
            reader.skip(_FIXED[inner] * count)
        else:
            for _ in range(count):
                _value(reader, inner, False)
        return None
    raise ModelImportError("This file uses a header field type Jarvis does not know.")


def _plain_path(path):
    text = str(path)
    if not text or "\x00" in text or text.startswith(("\\\\", "//")) or text.startswith(("\\\\?\\", "\\\\.\\")):
        raise ModelImportError("Choose a file stored on this PC (network and device paths are not accepted).")
    candidate = Path(text)
    if not candidate.is_absolute():
        raise ModelImportError("Give the full path to the file.")
    if candidate.is_symlink():
        raise ModelImportError("A link is not accepted: choose the model file itself.")
    resolved = candidate.resolve(strict=True)
    drive = os.path.splitdrive(str(resolved))[0]
    if os.name == "nt" and drive.startswith("\\\\"):
        raise ModelImportError("Choose a file stored on this PC (network paths are not accepted).")
    if not resolved.is_file():
        raise ModelImportError("That is not a file.")
    if resolved.suffix.lower() != ".gguf":
        raise ModelImportError("Only .gguf model files can be imported.")
    return resolved


def inspect_gguf(path) -> dict:
    """Validate a GGUF file's structure and summarize it. Reads the header only; the weights are not loaded."""
    target = _plain_path(path)
    size = target.stat().st_size
    if size < MIN_BYTES:
        raise ModelImportError("This file is too small to be a model.")
    if size > MAX_BYTES:
        raise ModelImportError("This file is larger than Jarvis will import.")
    meta, arch_keys = {}, {}
    with target.open("rb") as handle:
        reader = _Reader(handle, size)
        if reader.take(4) != b"GGUF":
            raise ModelImportError("This is not a GGUF model file (wrong signature).")
        version = reader.u32()
        if version not in (2, 3):
            raise ModelImportError(f"GGUF version {version} is not supported (2 and 3 are).")
        tensors, pairs = reader.u64(), reader.u64()
        if tensors > _MAX_TENSORS or pairs > _MAX_KV:
            raise ModelImportError("This file's header claims an implausible number of entries.")
        template_chars = 0
        for _ in range(pairs):
            key = reader.string(limit=256)
            kind = reader.u32()
            wanted = (key in ("general.architecture", "general.name", "general.license", "general.size_label")
                      or key in _WANTED_NUMBERS or key.endswith((".context_length", ".block_count")))
            if key == "tokenizer.chat_template" and kind == 8:
                template_chars = len(reader.string(limit=_MAX_STRING) or "")  # measured, never kept or used
                continue
            value = _value(reader, kind, wanted)
            if wanted and value is not None:
                (arch_keys if key.endswith((".context_length", ".block_count")) else meta)[key] = value
        data_start = handle.tell()
        for _ in range(tensors):
            reader.string(keep=False, limit=1024)
            dims = reader.u32()
            if dims > 8:
                raise ModelImportError("A tensor in this file has too many dimensions.")
            reader.skip(8 * dims + 4)
            if reader.u64() >= size:
                raise ModelImportError("A tensor in this file points past the end of the file.")
        if handle.tell() > size:
            raise ModelImportError("This file's tensor table runs past its end.")
    arch = meta.get("general.architecture")
    if not isinstance(arch, str) or not re.fullmatch(r"[a-z0-9_.\-]{1,40}", arch):
        raise ModelImportError("This file does not name its architecture.")
    context = arch_keys.get(f"{arch}.context_length")
    file_type = meta.get("general.file_type")
    warnings = []
    if template_chars:
        warnings.append("The file carries its own chat template. Jarvis does not pass it on: Ollama picks its own.")
    return {
        "file_name": target.name, "size_bytes": size, "size_gb": round(size / (1 << 30), 2), "gguf_version": version,
        "architecture": arch, "name": str(meta.get("general.name") or target.stem)[:120],
        "quantization": _FILE_TYPES.get(file_type) if isinstance(file_type, int) else None,
        "context_max": context if isinstance(context, int) and context > 0 else None,
        "license": str(meta["general.license"])[:80] if meta.get("general.license") else None,
        "tensor_count": tensors, "header_bytes": data_start, "warnings": warnings,
        "hashed": False, "sha256": None,
    }


def _slug(text, fallback):
    slug = re.sub(r"[^a-z0-9._\-]+", "-", str(text).lower()).strip("-._")[:40]
    return slug if _SLUG.fullmatch(slug or "") else fallback


# ------------------------------------------------------------------ the import job (a GGUF into Ollama)

_lock = threading.RLock()
_job = {"state": "idle"}
_cancel = threading.Event()
_worker = None


def status() -> dict:
    with _lock:
        return dict(_job)


def cancel() -> dict:
    _cancel.set()
    return status()


def _set(**values):
    with _lock:
        _job.update(values)


def start_gguf_import(path, name=None, *, confirmed, background=True) -> dict:
    """Import a GGUF file into Ollama as ``imported/<name>:<hash>``. Long: runs in a worker thread."""
    global _worker
    if confirmed is not True:
        raise ModelImportError("Confirm the import first.")
    summary = inspect_gguf(path)  # refuses a bad file before anything starts
    target = _plain_path(path)
    from . import model_downloads

    free = model_downloads._free_gb()
    if free is not None and free < summary["size_gb"] * 1.1 + 1:
        raise ModelImportError(f"Not enough free space: {summary['size_gb']} GB needed, {round(free, 1)} GB free.")
    with _lock:
        if _worker is not None and _worker.is_alive():
            raise RuntimeError("Another model import is running.")
        _cancel.clear()
        _job.clear()
        _job.update(state="running", phase="hashing", done_bytes=0, total_bytes=summary["size_bytes"],
                    file_name=summary["file_name"], error=None)
        worker = threading.Thread(target=_run, args=(target, summary, name), name="jarvis-model-import", daemon=True)
        _worker = worker
        worker.start()
    if not background:
        worker.join()
    return status()


def wait(timeout=None) -> bool:
    worker = _worker
    if worker is not None:
        worker.join(timeout)
        return not worker.is_alive()
    return True


def _hash(target):
    digest = hashlib.sha256()
    with target.open("rb") as handle:
        for block in iter(lambda: handle.read(8 << 20), b""):
            if _cancel.is_set():
                raise InterruptedError
            digest.update(block)
            _set(done_bytes=handle.tell())
    return digest.hexdigest()


def _chunks(target, expected):
    digest = hashlib.sha256()
    with target.open("rb") as handle:
        for block in iter(lambda: handle.read(8 << 20), b""):
            if _cancel.is_set():
                raise InterruptedError
            digest.update(block)
            _set(done_bytes=handle.tell())
            yield block
    if digest.hexdigest() != expected:
        raise ModelImportError("The file changed while it was being imported.")


def _run(target, summary, name):
    try:
        sha = _hash(target)
        tag = f"{NAMESPACE}/{_slug(name or summary['name'], 'model')}:{sha[:8]}"
        _set(phase="uploading", done_bytes=0)
        with _client() as client:
            sent = client.post(f"/api/blobs/sha256:{sha}", content=_chunks(target, sha))
            if sent.status_code not in (200, 201):
                raise ModelImportError(f"Ollama refused the file ({sent.status_code}).")
            _set(phase="creating")
            made = client.post("/api/create", json={"model": tag, "files": {"model.gguf": f"sha256:{sha}"},
                                                    "stream": False})
            if made.status_code != 200:
                raise ModelImportError("Ollama could not create the model from this file.")
            listing = client.get("/api/tags")
            listing.raise_for_status()
            digest = next((item.get("digest") for item in listing.json().get("models", [])
                           if isinstance(item, dict) and item.get("name") == tag), None)
        if not digest:
            raise ModelImportError("Ollama did not list the new model.")
        _remember({"id": f"gguf-{sha[:12]}", "kind": "gguf", "tag": tag, "name": summary["name"], "sha256": sha,
                   "file_name": summary["file_name"], "size_gb": summary["size_gb"],
                   "architecture": summary["architecture"], "quantization": summary["quantization"],
                   "context_max": summary["context_max"], "license": summary["license"],
                   "warnings": summary["warnings"], "digest": digest, "imported_at": _now()})
        _set(state="done", phase="done", tag=tag)
    except InterruptedError:
        _set(state="cancelled", phase="cancelled")
    except ModelImportError as error:
        _set(state="failed", error=str(error))
    except httpx.HTTPError:
        _set(state="failed", error="Could not reach the local Ollama server.")
    except OSError as error:
        _set(state="failed", error=f"Could not read the file ({type(error).__name__}).")


# ------------------------------------------------------------------ a model that is already in Ollama

def register_ollama(tag) -> dict:
    """Adopt a model already installed in Ollama (not one Jarvis lists). It starts chat-only like every import."""
    if not isinstance(tag, str) or not _TAG.fullmatch(tag) or tag.endswith("-cloud") or ":cloud" in tag:
        raise ModelImportError("That is not a valid local Ollama model name.")
    if model_catalog.by_tag(tag) is not None or community_catalog.by_tag(tag) is not None:
        raise ModelImportError("Jarvis already lists this model; use it from the catalog.")
    with _client() as client:
        listing = client.get("/api/tags")
        listing.raise_for_status()
        items = models.local_weight_names(listing.json().get("models") or [])
        item = next((row for row in listing.json().get("models", [])
                     if isinstance(row, dict) and row.get("name") == tag and tag in items), None)
        if item is None:
            raise ModelImportError("That model is not installed in Ollama on this PC.")
        warnings = []
        shown = client.post("/api/show", json={"model": tag})
        if shown.status_code == 200 and isinstance(shown.json(), dict) and str(shown.json().get("system") or "").strip():
            warnings.append("This model carries its own built-in instructions (system prompt).")
    details = item.get("details") if isinstance(item.get("details"), dict) else {}
    size = item.get("size")
    return _remember({
        "id": "ollama-" + hashlib.sha256(tag.encode()).hexdigest()[:12], "kind": "ollama", "tag": tag, "name": tag,
        "digest": item.get("digest") if isinstance(item.get("digest"), str) else "",
        "size_gb": round(size / (1 << 30), 2) if isinstance(size, (int, float)) else None,
        "architecture": str(details.get("family") or "")[:40] or None,
        "parameter_size": str(details.get("parameter_size") or "")[:20] or None,
        "quantization": str(details.get("quantization_level") or "")[:20] or None,
        "warnings": warnings, "imported_at": _now(),
    })


# ------------------------------------------------------------------ a local inference endpoint

def validate_endpoint_url(url):
    parsed = urlparse(url) if isinstance(url, str) and len(url) <= 200 else None
    if parsed is None or parsed.scheme != "http" or parsed.hostname not in _HOSTS:
        raise ModelImportError("A local endpoint must be http on this PC (127.0.0.1 or localhost).")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ModelImportError("Remove credentials, queries and fragments from the address.")
    try:
        port = parsed.port
    except ValueError:
        port = None
    if not port or not 1 <= port <= 65535:
        raise ModelImportError("Include the port, for example http://127.0.0.1:8080/v1.")
    if not re.fullmatch(r"(?:/[A-Za-z0-9._~\-]{1,64}){0,4}/?", parsed.path or "") \
            or any(part in (".", "..") for part in (parsed.path or "").split("/")):
        raise ModelImportError("That address path is not accepted.")
    host = "[::1]" if parsed.hostname == "::1" else parsed.hostname
    return f"http://{host}:{port}{(parsed.path or '').rstrip('/')}"


def register_endpoint(url, model, *, probe=True) -> dict:
    """Record a local OpenAI-compatible server. It is stored and checked (it answers on this PC); it never gets tools."""
    clean = validate_endpoint_url(url)
    if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/\-]{0,100}", model):
        raise ModelImportError("Give the model name the server uses.")
    answered = None
    if probe:
        try:
            with httpx.Client(timeout=httpx.Timeout(4, connect=2), trust_env=False, follow_redirects=False) as client:
                response = client.get(clean + "/models")
            answered = response.status_code == 200 and len(response.content) <= (1 << 20)
        except httpx.HTTPError:
            answered = False
        if not answered:
            raise ModelImportError("Nothing answered at that address. Start the server first.")
    ident = hashlib.sha256(f"{clean}|{model}".encode()).hexdigest()[:12]
    return _remember({"id": f"endpoint-{ident}", "kind": "endpoint", "tag": f"endpoint:{ident}", "name": model,
                      "url": clean, "model": model, "tools": False, "answered": answered,
                      "warnings": ["Stored and checked only: a custom endpoint is chat-only and is not wired in yet."],
                      "imported_at": _now()})
