"""Bring your own model: GGUF files, models already in Ollama, and local inference endpoints.

Everything imported is untrusted and experimental: it starts chat-only (model_trust) and is used only when the user
picks it. What this module guarantees:
  * A GGUF file is parsed with hard limits (header, metadata and tensor table; no code is run) and hashed. Ollama then
    receives the raw file as a blob and creates the model from it with NO Modelfile text from us: no TEMPLATE, SYSTEM,
    PARAMETER or ADAPTER lines. The raw file may carry its own chat template, which Ollama may use.
  * Only a local, regular, non-symlink ``.gguf`` file can be imported (no network paths, no device paths).
  * A local endpoint must be on this PC (loopback, plain http, no credentials in the URL, no redirects).
  * Nothing here downloads from the internet, and nothing here grants a model a permission.
The record kept for each import has no file path (only the file name, size and hash) and only sanitised identifiers
(the name and licence from the file are reduced to plain characters and truncated).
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

from . import community_catalog, model_catalog, models, record_seal, state
from .branding import ASSISTANT_NAME

KINDS = ("gguf", "ollama", "endpoint")
MIN_BYTES = 1 << 20
MAX_BYTES = 120 << 30
_MAX_KV, _MAX_TENSORS, _MAX_STRING, _MAX_ARRAY = 4096, 100_000, 1 << 20, 4_000_000
_MAX_HEADER_BYTES = 256 << 20
_MAX_DEPTH = 2          # arrays inside arrays: real files use one level
_MAX_WORK = 8_000_000   # values read while parsing one header
_NAME_LIMIT, _LICENSE_LIMIT = 60, 40
_JSON_LIMIT = 8 << 20
_PROBE_LIMIT, _PROBE_SECONDS = 1 << 20, 4.0
_UNSAFE_TEXT = re.compile(r"[^A-Za-z0-9 ._()+\-]")
_SLUG = re.compile(r"[a-z0-9][a-z0-9._\-]{0,40}")
_TAG = re.compile(r"(?:[a-z0-9][a-z0-9._\-]{0,63}/)?[a-z0-9][a-z0-9._\-]{0,63}(?::[A-Za-z0-9][A-Za-z0-9._\-]{0,63})?")
_HOSTS = ("127.0.0.1", "localhost", "::1")
_FILE = "model-imports.json"
NAMESPACE = "imported"


class ModelImportError(ValueError):
    """The thing offered for import was refused (the message says why, in plain words)."""


_STORE_LOCK = threading.RLock()  # one transaction at a time on the registry file
_INSPECT_LOCK = threading.RLock()  # one GGUF inspection at a time


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------ the registry

def _path():
    return state.ROOT / _FILE


_SEAL = record_seal.Seal("model-imports-seal", "jarvis model-imports.json v1")


def _load():
    return _SEAL.load(_path())


def _clean(saved):
    items = saved.get("models") if isinstance(saved, dict) else None
    if not isinstance(items, dict):
        return {}
    return {key: value for key, value in items.items()
            if isinstance(key, str) and isinstance(value, dict) and value.get("kind") in KINDS
            and isinstance(value.get("tag"), str)}


def _read():
    """The registry. A file that fails its integrity check (record_seal) lists nothing: an imported model is only known
    to Jarvis through a verified record."""
    return _clean(_load().data)


def _write(items):
    try:
        _SEAL.write(_path(), {"schema": 1, "models": items}, _load())
    except record_seal.SealError as error:
        raise ModelImportError(str(error)) from error


def integrity() -> dict:
    loaded = _load()
    out = {"verified": loaded.verified, "state": loaded.state, "can_reconfirm": loaded.can_adopt}
    if not loaded.verified:
        out["message"] = ("The list of imported models could not be verified, so none is shown or can be chosen. "
                          "Import them again" + (" or re-confirm the earlier list." if loaded.can_adopt else "."))
    return out


def adopt_unsigned(*, confirmed) -> dict:
    """The owner re-confirms an import list saved before sealing existed (a `legacy` read only). Returns what was kept."""
    if confirmed is not True:
        raise ModelImportError("Confirm before re-confirming the earlier list.")
    with _STORE_LOCK:
        loaded = _load()
        if not loaded.can_adopt:
            raise ModelImportError("There is no earlier list of imported models to re-confirm.")
        items = _clean(loaded.legacy_view())
        try:
            _SEAL.adopt(_path(), {"schema": 1, "models": items})
        except record_seal.SealError as error:
            raise ModelImportError(str(error)) from error
        tags = sorted(value["tag"] for value in items.values())
        state.audit("model_import", "reconfirmed_unsigned", {"models": tags})
        return {"models": tags}


def records() -> list[dict]:
    return [dict(value, id=key) for key, value in sorted(_read().items())]


def by_tag(tag) -> dict | None:
    return next((item for item in records() if item["tag"] == tag), None)


def _remember(record):
    with _STORE_LOCK:
        items = _read()
        items[record["id"]] = {key: value for key, value in record.items() if key != "id"}
        _write(items)
    state.audit("model_import", record["kind"], {"model": record["tag"]})
    return record


def remove(model, *, confirmed, delete_weights=False) -> dict:
    """Forget an import (and, for a GGUF import, optionally remove its weights from Ollama). Also revokes its tools.

    With delete_weights the weights go first and the record is forgotten only after Ollama confirms (or the model is
    already gone), so a failed deletion can be retried."""
    if confirmed is not True:
        raise ModelImportError("Confirm before removing a model.")
    from . import model_trust

    with _STORE_LOCK:
        item = next((rec for rec in records() if model in (rec["id"], rec["tag"])), None)
    if item is None:
        raise ModelImportError(f"That model was not imported through {ASSISTANT_NAME}.")
    if delete_weights and not (item["kind"] == "gguf" and item["tag"].startswith(NAMESPACE + "/")):
        raise ModelImportError(f"{ASSISTANT_NAME} deletes only the weights it imported itself. Remove this model in Ollama if "
                               "you want its files gone.")
    model_trust.revoke(item["tag"])
    deleted = False
    if delete_weights:
        try:
            with _client() as client:
                response = client.request("DELETE", "/api/delete", json={"model": item["tag"]})
        except httpx.HTTPError as error:
            raise ModelImportError("Could not reach Ollama to delete the weights. The model is still listed; "
                                   "try again.") from error
        if response.status_code not in (200, 404):
            raise ModelImportError("Ollama did not delete the weights. The model is still listed; try again.")
        deleted = response.status_code == 200
    with _STORE_LOCK:
        items = _read()
        items.pop(item["id"], None)
        _write(items)
    state.audit("model_import", "removed", {"model": item["tag"], "weights_deleted": deleted})
    return {"removed": item["tag"], "weights_deleted": deleted}


def _client():
    return httpx.Client(base_url=models.ENDPOINT, timeout=httpx.Timeout(600, connect=3), trust_env=False)


# ------------------------------------------------------------------ GGUF files

_FIXED = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
_WANTED_NUMBERS = ("general.file_type", "general.quantization_version", "general.alignment")
_FILE_TYPES = {0: "F32", 1: "F16", 2: "Q4_0", 3: "Q4_1", 7: "Q8_0", 8: "Q5_0", 9: "Q5_1", 10: "Q2_K", 11: "Q3_K_S",
               12: "Q3_K_M", 13: "Q3_K_L", 14: "Q4_K_S", 15: "Q4_K_M", 16: "Q5_K_S", 17: "Q5_K_M", 18: "Q6_K",
               32: "BF16"}


class _Reader:
    """Bounded little-endian reads from the start of a file, with a cap on the values read in total."""

    def __init__(self, handle, size):
        self.handle, self.size, self.read_bytes, self.work = handle, size, 0, 0

    def tick(self, count=1):
        self.work += count
        if self.work > _MAX_WORK:
            raise ModelImportError("This file's header holds too many values to be a model.")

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


def _value(reader, kind, keep, depth=0):
    reader.tick()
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
        if depth >= _MAX_DEPTH:
            raise ModelImportError("This file nests lists too deeply in its header.")
        inner, count = reader.u32(), reader.u64()
        if count > _MAX_ARRAY:
            raise ModelImportError("This file has an oversized list in its header.")
        if inner in _FIXED:
            reader.tick()
            reader.skip(_FIXED[inner] * count)
        else:
            reader.tick(count)
            for _ in range(count):
                _value(reader, inner, False, depth + 1)
        return None
    raise ModelImportError(f"This file uses a header field type {ASSISTANT_NAME} does not know.")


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


def clean_text(value, limit):
    """Plain characters only ([A-Za-z0-9 ._()+-]) and at most `limit` of them: all that is kept of a file's own text."""
    return _UNSAFE_TEXT.sub("", str(value))[:limit].strip()


def _stat_key(info):
    return (info.st_size, info.st_mtime_ns)


def _inspect(path):
    """(summary, resolved path, (size, mtime)) for a GGUF file. One inspection at a time."""
    with _INSPECT_LOCK:
        target = _plain_path(path)
        before = target.stat()
        size = before.st_size
        if size < MIN_BYTES:
            raise ModelImportError("This file is too small to be a model.")
        if size > MAX_BYTES:
            raise ModelImportError(f"This file is larger than {ASSISTANT_NAME} will import.")
        meta, arch_keys = {}, {}
        with target.open("rb") as handle:
            if _stat_key(os.fstat(handle.fileno())) != _stat_key(before):
                raise ModelImportError("The file changed while it was being checked.")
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
                    template_chars = len(reader.string(limit=_MAX_STRING) or "")  # measured, never kept
                    continue
                value = _value(reader, kind, wanted)
                if wanted and value is not None:
                    (arch_keys if key.endswith((".context_length", ".block_count")) else meta)[key] = value
            alignment = meta.get("general.alignment", 32)
            if (type(alignment) is not int or alignment < 1 or alignment > (1 << 20)
                    or alignment & (alignment - 1)):
                raise ModelImportError("This file declares an unusable tensor alignment.")
            offsets = []
            for _ in range(tensors):
                reader.tick()
                reader.string(keep=False, limit=1024)
                dims = reader.u32()
                if dims > 8:
                    raise ModelImportError("A tensor in this file has too many dimensions.")
                reader.skip(8 * dims + 4)
                offsets.append(reader.u64())
            table_end = handle.tell()
            if table_end > size:
                raise ModelImportError("This file's tensor table runs past its end.")
            # Tensor offsets are relative to the data region, which starts at the next alignment boundary.
            data_start = -(-table_end // alignment) * alignment
            if tensors and data_start >= size:
                raise ModelImportError("This file has no room for its tensor data.")
            for offset in offsets:
                if offset % alignment or offset >= size or data_start + offset >= size:
                    raise ModelImportError("A tensor in this file points outside the file's data.")
            if _stat_key(os.fstat(handle.fileno())) != _stat_key(before):
                raise ModelImportError("The file changed while it was being checked.")
        arch = meta.get("general.architecture")
        if not isinstance(arch, str) or not re.fullmatch(r"[a-z0-9_.\-]{1,40}", arch):
            raise ModelImportError("This file does not name its architecture.")
        context = arch_keys.get(f"{arch}.context_length")
        file_type = meta.get("general.file_type")
        warnings = []
        if template_chars:
            warnings.append("The file carries its own chat template, which Ollama may use. "
                            f"{ASSISTANT_NAME} cannot see or change it.")
        name = clean_text(meta.get("general.name") or "", _NAME_LIMIT) or clean_text(target.stem, _NAME_LIMIT) or "model"
        licence = clean_text(meta["general.license"], _LICENSE_LIMIT) if meta.get("general.license") else ""
        summary = {
            "file_name": target.name, "size_bytes": size, "size_gb": round(size / (1 << 30), 2), "gguf_version": version,
            "architecture": arch, "name": name,
            "quantization": _FILE_TYPES.get(file_type) if isinstance(file_type, int) else None,
            "context_max": context if isinstance(context, int) and context > 0 else None,
            "license": licence or None,
            "tensor_count": tensors, "header_bytes": data_start, "warnings": warnings,
            "hashed": False, "sha256": None,
        }
        return summary, target, _stat_key(before)


def inspect_gguf(path) -> dict:
    """Validate a GGUF file's structure and summarize it. Reads the header only; the weights are not loaded."""
    return _inspect(path)[0]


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
    from . import model_downloads

    with _lock:
        if _worker is not None and _worker.is_alive():
            raise RuntimeError("Another model import is running.")
        summary, target, key = _inspect(path)  # refuses a bad file before anything starts
        free = model_downloads._free_gb()
        if free is not None and free < summary["size_gb"] * 1.1 + 1:
            raise ModelImportError(f"Not enough free space: {summary['size_gb']} GB needed, {round(free, 1)} GB free.")
        _cancel.clear()
        _job.clear()
        _job.update(state="running", phase="hashing", done_bytes=0, total_bytes=summary["size_bytes"],
                    file_name=summary["file_name"], error=None)
        worker = threading.Thread(target=_run, args=(target, summary, name, key), name="jarvis-model-import",
                                  daemon=True)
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


_CHANGED = "The file changed while it was being imported."


def _blocks(target, size, key):
    """The file's bytes in blocks: exactly the inspected size, from the inspected version of the file."""
    with target.open("rb") as handle:
        if _stat_key(os.fstat(handle.fileno())) != key:
            raise ModelImportError(_CHANGED)
        sent = 0
        while sent < size:
            if _cancel.is_set():
                raise InterruptedError
            block = handle.read(min(8 << 20, size - sent))
            if not block:
                raise ModelImportError(_CHANGED)
            sent += len(block)
            yield block, sent
        if handle.read(1) or _stat_key(os.fstat(handle.fileno())) != key:
            raise ModelImportError(_CHANGED)


def _hash(target, size, key):
    digest = hashlib.sha256()
    for block, sent in _blocks(target, size, key):
        digest.update(block)
        _set(done_bytes=sent)
    return digest.hexdigest()


def _chunks(target, size, key, expected):
    digest = hashlib.sha256()
    for block, sent in _blocks(target, size, key):
        digest.update(block)
        _set(done_bytes=sent)
        yield block
    if digest.hexdigest() != expected:
        raise ModelImportError(_CHANGED)


def _bounded_json(client, method, path, *, limit=_JSON_LIMIT, **kwargs):
    """(status code, parsed JSON or None) with the body capped at `limit` bytes (never buffers more)."""
    with client.stream(method, path, **kwargs) as response:
        body = bytearray()
        for block in response.iter_bytes():
            body += block
            if len(body) > limit:
                raise ModelImportError("Ollama sent an unexpectedly large answer.")
        code = response.status_code
    try:
        return code, json.loads(bytes(body)) if body else None
    except ValueError:
        return code, None


def _model_rows(parsed):
    """The list of model records in an Ollama /api/tags answer, or a refusal if it has another shape."""
    rows = parsed.get("models") if isinstance(parsed, dict) else None
    if not isinstance(rows, list):
        raise ModelImportError(f"Ollama sent a list {ASSISTANT_NAME} does not understand.")
    return [row for row in rows if isinstance(row, dict)]


def _run(target, summary, name, key):
    try:
        size = summary["size_bytes"]
        sha = _hash(target, size, key)
        again, _, again_key = _inspect(target)
        if again_key != key or any(again[field] != summary[field] for field in ("size_bytes", "tensor_count",
                                                                                 "architecture")):
            raise ModelImportError(_CHANGED)
        tag = f"{NAMESPACE}/{_slug(name or summary['name'], 'model')}:{sha[:12]}"
        _set(phase="uploading", done_bytes=0)
        with _client() as client:
            sent = client.post(f"/api/blobs/sha256:{sha}", content=_chunks(target, size, key, sha))
            if sent.status_code not in (200, 201):
                raise ModelImportError(f"Ollama refused the file ({sent.status_code}).")
            if _cancel.is_set():
                raise InterruptedError
            _set(phase="creating")
            made = client.post("/api/create", json={"model": tag, "files": {"model.gguf": f"sha256:{sha}"},
                                                    "stream": False})
            if made.status_code != 200:
                raise ModelImportError("Ollama could not create the model from this file.")
            code, parsed = _bounded_json(client, "GET", "/api/tags")
            if code != 200:
                raise ModelImportError("Ollama did not list the new model.")
            digest = next((item.get("digest") for item in _model_rows(parsed) if item.get("name") == tag), None)
        if not isinstance(digest, str) or not digest:
            raise ModelImportError("Ollama did not list the new model.")
        _remember({"id": "gguf-" + hashlib.sha256(tag.encode()).hexdigest()[:12], "kind": "gguf", "tag": tag,
                   "name": summary["name"], "sha256": sha,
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
    except Exception:  # noqa: BLE001 - whatever went wrong, the job must end in a terminal state
        _set(state="failed", error="The import failed unexpectedly.")


# ------------------------------------------------------------------ a model that is already in Ollama

def register_ollama(tag) -> dict:
    """Adopt a model already installed in Ollama (not one Jarvis lists). It starts chat-only like every import."""
    if (not isinstance(tag, str) or not _TAG.fullmatch(tag) or tag.endswith("-cloud") or ":cloud" in tag
            or any(part == "cloud" or part.endswith("-cloud") for part in re.split(r"[:/]", tag))):
        raise ModelImportError("That is not a valid local Ollama model name.")
    if model_catalog.by_tag(tag) is not None or community_catalog.by_tag(tag) is not None:
        raise ModelImportError(f"{ASSISTANT_NAME} already lists this model; use it from the catalog.")
    with _client() as client:
        code, parsed = _bounded_json(client, "GET", "/api/tags")
        if code != 200:
            raise ModelImportError("Could not read Ollama's model list.")
        rows = _model_rows(parsed)
        items = models.local_weight_names(rows)
        item = next((row for row in rows if row.get("name") == tag and tag in items), None)
        if item is None:
            raise ModelImportError("That model is not installed in Ollama on this PC.")
        warnings = []
        shown_code, shown = _bounded_json(client, "POST", "/api/show", json={"model": tag})
        if shown_code == 200 and isinstance(shown, dict) and isinstance(shown.get("system"), str)                 and shown["system"].strip():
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
    host = {"::1": "[::1]", "localhost": "127.0.0.1"}.get(parsed.hostname, parsed.hostname)  # numeric loopback only
    return f"http://{host}:{port}{(parsed.path or '').rstrip('/')}"


def _probe(url):
    """True if the address answers 200 within the time and size limits (the body is never buffered whole)."""
    started = time.monotonic()
    total = 0
    with httpx.Client(timeout=httpx.Timeout(4, connect=2), trust_env=False, follow_redirects=False) as client:
        with client.stream("GET", url) as response:
            if response.status_code != 200:
                return False
            for block in response.iter_bytes():
                total += len(block)
                if total > _PROBE_LIMIT or time.monotonic() - started > _PROBE_SECONDS:
                    return False
    return True


def register_endpoint(url, model, *, probe=True) -> dict:
    """Record a local OpenAI-compatible server. It is stored and checked (it answers on this PC); it never gets tools."""
    clean = validate_endpoint_url(url)
    if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/\-]{0,100}", model):
        raise ModelImportError("Give the model name the server uses.")
    answered = None
    if probe:
        try:
            answered = _probe(clean + "/models")
        except httpx.HTTPError:
            answered = False
        if not answered:
            raise ModelImportError("Nothing answered at that address. Start the server first.")
    ident = hashlib.sha256(f"{clean}|{model}".encode()).hexdigest()[:12]
    return _remember({"id": f"endpoint-{ident}", "kind": "endpoint", "tag": f"endpoint:{ident}", "name": model,
                      "url": clean, "model": model, "tools": False, "answered": answered,
                      "warnings": ["Stored and checked only: a custom endpoint is chat-only and is not wired in yet."],
                      "imported_at": _now()})
