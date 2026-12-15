"""What OpenAI Codex is doing on this PC, read from Codex's own session logs (read-only).

Codex writes one JSON-lines "rollout" file per session under ~/.codex/sessions/YYYY/MM/DD/. Each account has its own
~/.codex, so the main Jarvis reads its own account's logs and each account's session helper (session_agent.py)
reads that account's. Only short summaries leave this function: project folder, the first 200 characters of the
user's request, the current step (a command or tool name) and the final message's first 300 characters.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path, PureWindowsPath
import time
from .branding import ASSISTANT_NAME

RECENT_HOURS = 7 * 24  # show the latest sessions from the past week (newest first)
ACTIVE_SECONDS = 120  # a session that wrote nothing for this long while "working" is shown as quiet
MAX_SESSIONS = 6
TAIL_BYTES = 400_000  # read only the end of big logs
HEAD_BYTES = 200_000


def _text(content):
    from html import unescape

    if isinstance(content, list):
        content = " ".join(part.get("text", "") for part in content if isinstance(part, dict))
    # Codex's app stores rich text with HTML entities (&#x20;) and markdown; keep it readable.
    return " ".join(unescape(str(content or "")).replace("**", "").split())


def _step(item):
    kind = item.get("type")
    if kind == "CommandExecution":
        parsed = item.get("parsed_cmd") or []
        if parsed and isinstance(parsed[0], dict) and parsed[0].get("cmd"):
            return f"Running: {parsed[0]['cmd'][:120]}"
        command = item.get("command")
        return "Running: " + (command[-1] if isinstance(command, list) and command else str(command))[:120]
    if kind == "McpToolCall":
        return f"Using {item.get('appName') or item.get('server') or 'a tool'}: {item.get('actionName') or item.get('tool')}"
    if kind == "Reasoning":
        return "Thinking"
    if kind == "AgentMessage":
        return "Writing a reply"
    return ""


_parsed = {}  # path -> ((size, mtime_ns), info, working): an unchanged log isn't read again


def summarize(path):
    """One session's status from its rollout file. The log is parsed again only when it changed: re-reading every
    recent log every 10 s cost ~0.45 s of CPU each round, ~40% of the idle server's CPU (2026-12-01)."""
    stat = path.stat()
    key = (stat.st_size, stat.st_mtime_ns)
    cached = _parsed.get(str(path))
    if cached is not None and cached[0] == key:
        info, working = dict(cached[1]), cached[2]
    else:
        info, working = _parse(path, stat.st_size)
        _parsed[str(path)] = (key, dict(info), working)
    age = time.time() - stat.st_mtime
    if info["needs"]:
        info["state"] = "needs_you"
    elif working:
        info["state"] = "working" if age < ACTIVE_SECONDS else "quiet"
    else:
        info["state"] = "idle"
    info["seconds_ago"] = int(age)
    info["updated"] = datetime.fromtimestamp(stat.st_mtime, timezone.utc).astimezone().isoformat(timespec="seconds")
    return info


def _parse(path, size):
    with open(path, "rb") as handle:
        if size > TAIL_BYTES:
            # Big log: the start has the project and first request, the end has the current state.
            head = handle.read(HEAD_BYTES).decode("utf-8", errors="replace").splitlines()[:-1]
            handle.seek(size - TAIL_BYTES)
            handle.readline()  # skip the partial line
            lines = head + handle.read().decode("utf-8", errors="replace").splitlines()
        else:
            lines = handle.read().decode("utf-8", errors="replace").splitlines()
    info = {"session": path.stem[-36:], "project": "", "request": "", "step": "", "last_message": "",
            "state": "unknown", "model": "", "needs": "", "trigger": ""}
    working = False
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            continue
        payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
        kind, sub = event.get("type"), payload.get("type")
        if kind == "turn_context" and payload.get("cwd"):
            info["project"] = PureWindowsPath(payload["cwd"]).name or payload["cwd"]  # reads "C:\\dev\\x" and "/home/x" alike
        elif kind == "event_msg" and sub == "thread_settings_applied":
            info["model"] = (payload.get("thread_settings") or {}).get("model", "") or info["model"]
        elif sub == "task_started":
            working, info["needs"], info["step"] = True, "", "Starting"
            info["trigger"] = info["trigger"] or str((payload.get("turn_attribution") or {}).get("turn_trigger") or "")
        elif sub == "task_complete":
            working, info["needs"], info["step"] = False, "", ""
            info["last_message"] = str(payload.get("last_agent_message") or "")[:300]
        elif sub and "approval" in sub and "request" in sub:  # e.g. exec_approval_request
            info["needs"] = "Codex is waiting for your approval"
        elif sub == "item_completed" and isinstance(payload.get("item"), dict):
            item = payload["item"]
            if item.get("type") == "UserMessage":
                info["request"] = _text(item.get("content"))[:200]
            elif item.get("type") == "AgentMessage" and item.get("phase") == "final_answer":
                info["last_message"] = _text(item.get("content"))[:300]
            step = _step(item)
            if step and working:
                info["step"] = step
    return info, working


def sessions(home=None):
    """Recent Codex sessions of this account, most recently active first."""
    root = Path(home or Path.home()) / ".codex" / "sessions"
    if not root.is_dir():
        return []
    cutoff = time.time() - RECENT_HOURS * 3600
    files = []
    for path in root.rglob("rollout-*.jsonl"):
        try:
            if path.stat().st_mtime >= cutoff:
                files.append(path)
        except OSError:
            continue
    files.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    recent = {str(path) for path in files}
    for stale in [name for name in _parsed if name not in recent and Path(name).is_relative_to(root)]:
        del _parsed[stale]  # no longer recent: forget it
    result = []
    for path in files:
        if len(result) >= MAX_SESSIONS:
            break
        try:
            row = summarize(path)
        except OSError:
            continue
        if internal(row):
            continue
        row["account"] = os.environ.get("USERNAME", "")
        result.append(row)
    return result


def internal(row):
    """Codex's own background sessions (its approval reviewer), not work the user asked for."""
    return row["request"].startswith("The following is the Codex agent history")         or row["last_message"].lstrip().startswith('{"risk_level"')         or row.get("trigger") == "exec"  # one-off `codex exec` runs started by other tools, not a conversation


HOOK_COMMAND = r"C:\ProgramData\JarvisShared\python\pythonw.exe C:\ProgramData\JarvisShared\app\claude_code_hook.py --agent=codex"


def install_approval_hook(home=None):
    """Add Jarvis's phone-approval hook to this account's Codex hooks (~/.codex/hooks.json), keeping existing hooks.

    Codex runs a new hook only after the user reviews and trusts it in Codex (/hooks), so this alone changes nothing.
    Returns {"path", "added"}."""
    path = Path(home or Path.home()) / ".codex" / "hooks.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except ValueError as error:
        raise RuntimeError(f"{path} isn't valid JSON, so it was left alone: {error}") from error
    groups = data.setdefault("hooks", {}).setdefault("PermissionRequest", [])
    if any(handler.get("command") == HOOK_COMMAND for group in groups for handler in group.get("hooks", [])):
        return {"path": str(path), "added": False}
    groups.append({"matcher": "*", "hooks": [{"type": "command", "command": HOOK_COMMAND, "timeout": 130,
                                              "statusMessage": f"Waiting for approval from your phone ({ASSISTANT_NAME})"}]})
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        backup = path.with_name("hooks.json.bak-jarvis")
        if not backup.exists():
            backup.write_bytes(path.read_bytes())
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return {"path": str(path), "added": True}


def codex_executable():
    """The Codex command for this account: on PATH (CLI install) or the one the Codex app is running."""
    import shutil

    found = shutil.which("codex")
    if found:
        return found
    import ctypes

    import psutil

    from . import sessions

    mine = sessions.own_session()
    for process in psutil.process_iter(["name", "exe"]):
        try:
            if (process.info["name"] or "").lower() == "codex.exe" and process.info["exe"]:
                session = ctypes.c_ulong()
                ctypes.windll.kernel32.ProcessIdToSessionId(process.pid, ctypes.byref(session))
                if session.value == mine:  # the Codex app of this same account
                    return process.info["exe"]
        except (psutil.Error, OSError):
            continue
    raise RuntimeError("Codex isn't installed or running in this Windows account")


def send(thread, message):
    """Queue a message for an existing Codex session and resume it (`codex queue --resume`)."""
    from . import strict_local

    strict_local.guard("external_ai", "codex")
    import re
    import subprocess

    if not re.fullmatch(r"[0-9a-fA-F-]{8,64}", str(thread or "")):
        raise ValueError("Choose a Codex session")
    message = str(message or "").strip()
    if not message or len(message) > 4000:
        raise ValueError("Type a message of up to 4000 characters")
    result = subprocess.run([codex_executable(), "queue", "--thread", thread, "--message", message, "--resume"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
                            stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    output = (result.stdout + result.stderr).strip()
    if result.returncode:
        raise RuntimeError(f"Codex couldn't take the message: {output[-300:] or result.returncode}")
    return {"ok": True, "output": output[-300:]}
