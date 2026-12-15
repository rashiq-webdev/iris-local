"""A diagnostics bundle: one zip with what's needed to understand a problem, and nothing private (Jarvis 2.0 8.4).

    iris-settings diagnostics        # writes %LOCALAPPDATA%\\OpenJarvisLocal\\diagnostics\\jarvis-diag-<time>.zip

Contains: versions (Jarvis commit, Python, packages vs requirements.lock), hardware and GPU memory, settings with
secrets removed, health checks (server, Ollama, unlock helper, session helpers, scheduled tasks), recent tasks, and
the last lines of each log, all passed through the audit redaction (state.redact / state.mask) plus a final scrub
for keys, PINs, tokens and this account's user name. Never included: conversation history, voice recordings,
screenshots, wake-word samples, device keys or approval files.
"""
from datetime import datetime
import io
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import zipfile

from . import state
from .branding import ASSISTANT_NAME

LOG_LINES = 200
LOGS = ("voice-call.log", "dashboard.log", "dashboard.stderr.log", "claude-monitor.log", "model-pull.log")
SECRET_SETTINGS = {"call_pin"}
# Final scrub: anything that looks like a key, token, PIN or e-mail is removed from every text in the bundle.
SCRUB = [
    (re.compile(r"(gh[pousr]_\w{20,}|sk-[A-Za-z0-9_-]{16,}|AKIA[A-Z0-9]{16}|AIza[\w-]{30,}|xox[baprs]-[\w-]{10,}|"
                r"eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,})"), "<secret>"),
    (re.compile(r"(?i)\b(pin|password|token|secret|api[_-]?key|authorization|cookie)(\W{1,4})([^\s\"',}]{4,})"),
     r"\1\2<redacted>"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "<email>"),
]


def _scrub(text):
    text = str(text)
    for pattern, replacement in SCRUB:
        text = pattern.sub(replacement, text)
    for user in _user_names():
        text = re.sub(re.escape(user), "<user>", text, flags=re.I)
    return text


def _user_names():
    """The account name as this system spells it: USERNAME on Windows, USER/LOGNAME on Linux, and the home folder's name."""
    names = {os.environ.get(key, "") for key in ("USERNAME", "USER", "LOGNAME")}
    try:
        names.add(os.path.basename(os.path.expanduser("~")))
    except (OSError, RuntimeError):
        pass
    return sorted((name for name in names if len(name) >= 3), key=len, reverse=True)


def _run(command, timeout=10):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return (result.stdout or result.stderr).strip()
    except Exception as error:  # noqa: BLE001
        return f"(failed: {error})"


def _http(url, timeout=3):
    import urllib.request

    try:
        with urllib.request.urlopen(url, timeout=timeout) as reply:
            return {"status": reply.status, "body": reply.read(400).decode("utf-8", "replace")}
    except Exception as error:  # noqa: BLE001
        return {"error": str(error)[:200]}


def versions():
    project = Path(__file__).resolve().parents[1]
    lock = project / "scripts" / "check_lock.py"
    return {
        "jarvis_commit": _run(["git", "-C", str(project), "log", "-1", "--format=%h %cs %s"]),
        "branch": _run(["git", "-C", str(project), "branch", "--show-current"]),
        "python": sys.version.split()[0], "windows": platform.platform(),
        "packages_vs_lock": _run([sys.executable, str(lock)], timeout=60) if lock.is_file() else "(no checker)",
    }


def health():
    from . import gpu, hardware, storage, unlock

    checks = {
        "server_status": _http("http://127.0.0.1:8765/status"),
        "ollama_version": _http("http://127.0.0.1:11436/api/version"),
        "ollama_loaded_models": gpu.loaded_models(),
        "gpu_free_mb": gpu.free_mb(),
        "paused": state.paused(),
        "database_schema": None, "unlock_helper": None,
        "scheduled_tasks": _run(["powershell", "-NoProfile", "-Command",
                                 "Get-ScheduledTask | Where-Object { $_.TaskName -match 'Jarvis|Iris' } | "
                                 "ForEach-Object { $_.TaskName + ': ' + $_.State }"], timeout=20),
        "hardware": hardware.recommendation(),
    }
    try:
        checks["database_schema"] = storage.schema_version()
    except Exception as error:  # noqa: BLE001
        checks["database_schema"] = f"(failed: {error})"
    try:
        checks["unlock_helper"] = {"available": unlock.available(), "accounts": len(unlock.accounts())}
    except Exception as error:  # noqa: BLE001
        checks["unlock_helper"] = f"(failed: {error})"
    return checks


def settings_view():
    view = {}
    for key, value in state.load_settings().items():
        view[key] = "<set>" if key in SECRET_SETTINGS and value else value
    return state.redact(view)


def recent_tasks(limit=30):
    from . import tasks

    rows = []
    for task in tasks.listing(limit=limit):
        rows.append({key: task.get(key) for key in ("kind", "state", "attempts", "max_attempts", "error", "created",
                                                     "updated")})
    return rows


def recent_audit(limit=300):
    """The last audit events, redacted again: entries written before v2 2.5 may still hold commands or typed text."""
    events = []
    for event in state.recent_audit(limit):
        details = event.get("details")
        try:
            details = json.loads(details) if isinstance(details, str) else details
        except ValueError:
            pass
        events.append({**event, "details": state.redact(details) if isinstance(details, (dict, list)) else
                       state.mask(details or "")})
    return events


def _where(frame):
    """The innermost function of a thread as 'folder/file.py:function' (no absolute path, so no account name)."""
    code = frame.f_code
    parts = code.co_filename.replace("\\", "/").split("/")
    return f"{'/'.join(parts[-2:])}:{code.co_name}"


def thread_cpu():
    """Cumulative CPU time of every thread in this process, by the name the code gave it, for finding what burns idle CPU.
    Take two readings a few seconds apart and subtract. Only names, numbers and the innermost function's name: no
    arguments, no variables, no data. Threads started by native code (thread pools, audio, GPU) have no Python name and
    are listed as "native-<id>"."""
    import threading
    import time

    import psutil

    process = psutil.Process()
    names = {t.native_id: t for t in threading.enumerate() if t.native_id}
    frames = sys._current_frames()
    rows = []
    for item in process.threads():
        thread = names.get(item.id)
        frame = frames.get(thread.ident) if thread else None
        rows.append({"name": thread.name if thread else f"native-{item.id}", "id": item.id,
                     "cpu_s": round(item.user_time + item.system_time, 3),
                     "where": _where(frame) if frame is not None else ""})
    rows.sort(key=lambda row: -row["cpu_s"])
    cpu = process.cpu_times()
    return {"time": round(time.time(), 3), "pid": process.pid, "process_cpu_s": round(cpu.user + cpu.system, 3),
            "threads": rows}


def tail(path, lines=LOG_LINES):
    try:
        with open(path, "rb") as stream:
            stream.seek(0, 2)
            stream.seek(max(0, stream.tell() - 200_000))
            text = stream.read().decode("utf-8", "replace")
    except OSError:
        return None
    return "\n".join(text.splitlines()[-lines:])


def build(folder=None):
    """Write the bundle; returns its path."""
    folder = Path(folder or (state.ROOT / "diagnostics"))
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(state.IST).strftime("%Y%m%d-%H%M%S")
    target = folder / f"jarvis-diag-{stamp}.zip"
    parts = {"versions.json": versions, "health.json": health, "settings.json": settings_view,
             "tasks.json": recent_tasks, "audit-tail.json": recent_audit}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
        problems = {}
        for name, collect in parts.items():
            try:
                bundle.writestr(name, _scrub(json.dumps(collect(), indent=2, default=str, ensure_ascii=False)))
            except Exception as error:  # noqa: BLE001 - one failing part never stops the bundle
                problems[name] = str(error)[:300]
        for log in LOGS:
            text = tail(state.ROOT / log)
            if text is not None:
                bundle.writestr(f"logs/{log}", _scrub(state.mask(text)))
        bundle.writestr("README.txt", f"{ASSISTANT_NAME} diagnostics bundle. Secrets, PINs, keys, e-mail addresses and the user "
                                      "name are removed. Not included: conversations, recordings, screenshots, keys.\n"
                        + (f"\nParts that failed: {json.dumps(problems)}\n" if problems else ""))
    target.write_bytes(buffer.getvalue())
    state.audit("diagnostics", "bundle_written", {"file": target.name, "bytes": target.stat().st_size})
    return target
