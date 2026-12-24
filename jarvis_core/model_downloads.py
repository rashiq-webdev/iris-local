"""Manage catalog-approved downloads on Jarvis's dedicated Ollama listener."""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

import httpx

from . import community_catalog, model_catalog, models, state
from .branding import ASSISTANT_NAME

TAG_RE = r"^[a-z0-9][a-z0-9._\-]{0,63}(:[a-z0-9][a-z0-9._\-]{0,63})?$"
_GB = 1_000_000_000
_lock = threading.RLock()
_thread: threading.Thread | None = None
_recovered = False
_cancel = threading.Event()


def _new_job():
    return {
        "model": None,
        "id": None,
        "name": None,
        "running": False,
        "state": "idle",
        "status": "idle",
        "completed": 0,
        "total": 0,
        "percent": None,
        "speed_bps": None,
        "eta_s": None,
        "error": None,
        "already_installed": False,
        "started": None,
    }


_job = _new_job()


def _client():
    return httpx.Client(
        base_url=models.ENDPOINT,
        timeout=httpx.Timeout(120, connect=3),
        trust_env=False,
    )


def _model_dir():
    return Path(os.environ.get("OLLAMA_MODELS") or "~/.ollama/models").expanduser()


def _free_gb():
    try:
        folder = _model_dir().absolute()
        while not folder.exists() and folder.parent != folder:
            folder = folder.parent
        return shutil.disk_usage(folder).free / _GB
    except (OSError, RuntimeError):
        return None


def _valid_tag(value):
    return isinstance(value, str) and re.fullmatch(TAG_RE, value) is not None


def _local_weights(client):
    response = client.get("/api/tags")
    response.raise_for_status()
    weights = {}
    for item in response.json()["models"]:
        if not isinstance(item, dict):
            continue
        tag = item.get("name")
        size = item.get("size")
        if (
            isinstance(tag, str)
            and type(size) is int
            and size > 0
            and "remote_model" not in item
            and "remote_host" not in item
        ):
            weights[tag] = item
    return weights


def installed() -> list[dict]:
    with _client() as client:
        weights = _local_weights(client)
    result = []
    for tag, item in weights.items():
        entry = model_catalog.by_tag(tag)
        details = item.get("details") or {}
        result.append({
            "tag": tag,
            "size_gb": item["size"] / _GB,
            "digest": item.get("digest"),
            "catalog_id": entry["id"] if entry else None,
            "family": details.get("family"),
            "parameter_size": details.get("parameter_size"),
            "quantization": details.get("quantization_level"),
        })
    return result


def storage() -> dict:
    try:
        with _client() as client:
            used = sum(item["size"] for item in _local_weights(client).values()) / _GB
    except httpx.HTTPError:
        used = None
    return {
        "model_dir": str(_model_dir()),
        "free_gb": _free_gb(),
        "used_by_models_gb": used,
    }


def _journal_path():
    return state.ROOT / "model_download_active.json"


def _journal_write(entry_id, tag, name):
    """Note that a pull is in progress. It is removed when the pull ends in any way we see. If it is still here when the
    server starts, the pull was cut off (the server restarted, the PC lost power): see _recover_interrupted."""
    try:
        _journal_path().write_text(json.dumps({"id": entry_id, "model": tag, "name": name,
                                               "started": time.time()}), encoding="utf-8")
    except OSError:
        pass


def _journal_clear():
    try:
        _journal_path().unlink()
    except OSError:
        pass


def _recover_interrupted():
    """A download that was running when this process died (a restart cuts the pull off; Ollama keeps the partial file
    and resumes it) is shown again as a failed download with a Retry button, instead of vanishing. Done once per
    process, and only when nothing is running here now."""
    global _recovered
    with _lock:
        if _recovered or _job["running"]:
            return
        _recovered = True
        try:
            saved = json.loads(_journal_path().read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeError):
            return
        if not isinstance(saved, dict) or not isinstance(saved.get("id"), str) or not saved["id"]:
            _journal_clear()
            return
        _job.update(_new_job())
        _job.update(id=saved["id"], model=saved.get("model") if isinstance(saved.get("model"), str) else None,
                    name=str(saved.get("name") or saved["id"])[:120], state="failed", status="failed",
                    error=f"This download was interrupted ({ASSISTANT_NAME} restarted while it was running). "
                          "Press Retry to continue where it left off.")
    _journal_clear()
    state.audit("models", "download_interrupted", {"model": saved["id"]})


def status() -> dict:
    _recover_interrupted()
    with _lock:
        return dict(_job)


def _history_path():
    return state.ROOT / "model_downloads.jsonl"


def history(limit=50) -> list:
    if limit <= 0:
        return []
    records = deque(maxlen=limit)
    with _lock:
        try:
            with _history_path().open("rb") as stream:
                for line in stream:
                    try:
                        record = json.loads(line)
                    except (ValueError, UnicodeError):
                        continue
                    if isinstance(record, dict) and record.get("outcome") in (
                        "done", "failed", "cancelled", "already_installed"
                    ):
                        records.append(record)
        except FileNotFoundError:
            pass
    return [_for_screens(record) for record in reversed(records)]


def _for_screens(record):
    """The stored record plus the fields the AI Hub screens read: model (the tag), a readable name, size_gb and
    duration_s. The file keeps its own fields (id, tag, bytes, seconds); the screens used to get NaN from the gap."""
    out = dict(record)
    tag = record.get("tag") if isinstance(record.get("tag"), str) else None
    ident = record.get("id") if isinstance(record.get("id"), str) else None
    entry = (model_catalog.by_id(ident) if ident else None) or (model_catalog.by_tag(tag) if tag else None)
    community = None if entry else ((community_catalog.by_id(ident) if ident else None)
                                    or (community_catalog.by_tag(tag) if tag else None))
    out.setdefault("model", tag or ident or "")
    out.setdefault("name", (entry or community or {}).get("name") or tag or ident or "")
    size, seconds = record.get("bytes"), record.get("seconds")
    out["size_gb"] = round(size / _GB, 2) if isinstance(size, (int, float)) and not isinstance(size, bool) else 0.0
    out["duration_s"] = round(seconds, 1) if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) else 0.0
    return out


def _finish(outcome, began, *, error=None, weight=None):
    """Commit the terminal snapshot and its records while holding the job lock."""
    _journal_clear()
    with _lock:
        if _cancel.is_set():
            outcome, error, weight = "cancelled", None, None
        already = outcome == "already_installed"
        terminal = "done" if already else outcome
        if weight is not None:
            # Preserve the layer totals. Installed size can include manifest overhead.
            if not _job["total"]:
                _job["total"] = weight["size"]
            _job.update(completed=_job["total"], percent=100.0)
            if _job["speed_bps"]:
                _job["eta_s"] = 0
        _job.update(
            state=terminal,
            status=terminal,
            running=False,
            error=error,
            already_installed=already,
        )
        seconds = round(max(0.0, time.monotonic() - began), 3)
        count = weight["size"] if weight is not None else _job["completed"]
        record = {
            "time": datetime.now(timezone.utc).isoformat(),
            "id": _job["id"],
            "tag": _job["model"],
            "outcome": outcome,
            "seconds": seconds,
            "bytes": count,
            "digest": weight.get("digest") if weight is not None else None,
        }
        path = _history_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record) + "\n")
        finally:
            state.audit("models", f"download_{terminal}", {
                "model": record["id"],
                "tag": record["tag"],
                "seconds": seconds,
                "bytes": count,
            })
    from . import companion_sources

    companion_sources.model_event("download", record["tag"], outcome)  # the Companion feed (no-op while off)


def _short_error(exc):
    return (str(exc) or type(exc).__name__)[:200]


def start(model, *, confirmed) -> dict:
    global _thread, _recovered

    entry = None
    if _valid_tag(model):
        entry = model_catalog.by_id(model) or model_catalog.by_tag(model)
    community = None
    if entry is None and isinstance(model, str):
        # An experimental community model (its own catalog, never recommended): only on the user's explicit request.
        community = community_catalog.by_id(model) or community_catalog.by_tag(model)
        if community is not None and not community.get("ollama_tag"):
            community = None
    if community is not None:
        tag, name, size, entry_id = (community["ollama_tag"], community["name"], community["download_gb"],
                                     community["id"])
    else:
        engine = entry["engines"].get("ollama", {}) if entry else {}
        tag = engine.get("tag")
        if not _valid_tag(tag):
            raise ValueError(f"{ASSISTANT_NAME} downloads only models from its catalog.")
        name, size, entry_id = entry["name"], engine["download_gb"], entry["id"]
    if confirmed is not True:
        raise PermissionError(
            f"Confirm the download first: {name} is about {size} GB"
            + (" and is an experimental community model." if community is not None else "."))

    # Ask Ollama before taking the lock: a hung Ollama must never freeze status() for the progress display.
    with _client() as client:
        weight = _local_weights(client).get(tag)
    with _lock:
        if _job["running"]:
            raise RuntimeError(f"Already downloading {_job['name']}.")
        if weight is None:
            free = _free_gb()
            needed = size * 1.1 + 2.0
            if free is not None and free < needed:
                raise RuntimeError(
                    f"Not enough disk space: {name} needs about {needed:.1f} GB free, "
                    f"{free:.1f} GB is free."
                )

        began = time.monotonic()
        _cancel.clear()
        _thread = None
        _job.update(_new_job())
        _job.update(
            id=entry_id, model=tag, name=name, started=time.time(),
            running=True, state="starting", status="starting",
        )
        if community is not None:
            _job.update(experimental=True, listing_digest=community.get("listing_digest"))
        _recovered = True  # a new download supersedes any interrupted one
        if weight is not None:
            _finish("already_installed", began, weight=weight)
        else:
            try:
                _journal_write(entry_id, tag, name)
                state.audit("models", "download_started", {
                    "model": entry_id, "tag": tag, "size_gb": size,
                    **({"experimental": True} if community is not None else {}),
                })
                worker = threading.Thread(
                    target=_run_pull, args=(tag, began, int(size * _GB)), daemon=True, name="ollama-pull"
                )
                worker.start()
                _thread = worker
            except Exception as exc:
                _finish("failed", began, error=_short_error(exc))
        return dict(_job)


class _Progress:
    def __init__(self, began, expected=None):
        # Ollama reveals a model's layers one at a time, so the sum of the layer totals grows during the download
        # and the percentage would jump back (seen on the first real download, 2026-12-02). Until it is verifying,
        # the total shown is at least the catalog's download size.
        self.expected = expected or 0
        self.layers = {}
        self.sample_time = began
        self.sample_bytes = 0

    def update(self, item):
        message = str(item.get("status", ""))
        digest = item.get("digest")
        if isinstance(digest, str) and digest:
            completed, total = self.layers.get(digest, (0, 0))
            if type(item.get("total")) is int:
                total = max(total, item["total"])
            if type(item.get("completed")) is int:
                completed = max(completed, item["completed"])
            self.layers[digest] = completed, total

        completed = sum(min(c, t) for c, t in self.layers.values())
        total = sum(t for _, t in self.layers.values())
        with _lock:
            speed = _job["speed_bps"]
            now = time.monotonic()
            elapsed = now - self.sample_time
            if elapsed >= 0.5:
                sample = (completed - self.sample_bytes) / elapsed
                speed = sample if speed is None else 0.3 * sample + 0.7 * speed
                self.sample_time, self.sample_bytes = now, completed
            verifying = _job["state"] == "verifying" or "verifying" in message.lower()
            if not verifying:
                total = max(total, self.expected)
            _job.update(
                state="verifying" if verifying else "downloading",
                status=message[:80],
                completed=completed,
                total=total,
                percent=100.0 * completed / total if total else None,
                speed_bps=speed,
                eta_s=int((total - completed) / speed) if speed else None,
            )


def _run_pull(tag, began, expected=None):
    progress = _Progress(began, expected)
    weight = None
    error = None
    try:
        with _client() as client:
            success = False
            # Ollama says nothing while it verifies the file, which takes minutes for a big model on a slow disk.
            with client.stream("POST", "/api/pull", json={"model": tag, "stream": True},
                               timeout=httpx.Timeout(120, connect=3, read=1800)) as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if _cancel.is_set():
                        break
                    if not line.strip():
                        continue
                    item = json.loads(line)
                    if "error" in item:
                        raise RuntimeError(str(item["error"]))
                    progress.update(item)
                    if item.get("status") == "success":
                        success = True
                        break
            if not _cancel.is_set():
                if not success:
                    raise RuntimeError("Ollama stopped before the download finished.")
                weight = _local_weights(client).get(tag)
                if weight is None:
                    raise RuntimeError("Ollama finished but the model isn't installed.")
                listed = _job.get("listing_digest")
                installed_digest = str(weight.get("digest") or "").removeprefix("sha256:")
                if listed and not installed_digest.startswith(listed):
                    with _lock:  # not a failure: Ollama verified each layer; the listing may simply be older
                        _job["note"] = f"The installed build differs from the listing {ASSISTANT_NAME} checked."
    except Exception as exc:
        error = _short_error(exc)
    _finish("failed" if error else "done", began, error=error, weight=weight)


def cancel() -> dict:
    with _lock:
        if _job["running"]:
            _cancel.set()
        return dict(_job)


def retry() -> dict:
    with _lock:
        if _job["state"] not in ("failed", "cancelled"):
            raise ValueError("Only a failed or cancelled download can be retried.")
        return start(_job["id"], confirmed=True)


def wait(timeout=None) -> bool:
    with _lock:
        worker = _thread
    if worker is None:
        return True
    worker.join(timeout)
    return not worker.is_alive()


def delete(model, *, confirmed, protected=()) -> dict:
    if confirmed is not True:
        raise PermissionError("Confirm the deletion first.")
    if not _valid_tag(model) and not (isinstance(model, str) and (community_catalog.by_id(model)
                                                                  or community_catalog.by_tag(model))):
        raise ValueError("Expected a catalog id or an installed Ollama tag.")
    entry = model_catalog.by_id(model)
    tag = entry["engines"].get("ollama", {}).get("tag") if entry else model
    if not _valid_tag(tag):
        community = community_catalog.by_id(model) or community_catalog.by_tag(model)
        tag = community.get("ollama_tag") if community else None
    if not isinstance(tag, str) or not tag:
        raise ValueError("Expected a valid Ollama tag.")
    if tag in protected:
        raise RuntimeError(f"{tag} is in use by {ASSISTANT_NAME}: choose another model first.")
    with _lock:
        if _job["running"] and _job["model"] == tag:
            raise RuntimeError(f"Already downloading {_job['name']}.")
    with _client() as client:  # outside the lock (see start())
        if tag not in _local_weights(client):
            raise ValueError(f"{tag} is not installed.")
        response = client.request("DELETE", "/api/delete", json={"model": tag})
        response.raise_for_status()
    state.audit("models", "deleted", {"tag": tag})
    return {"deleted": tag}
