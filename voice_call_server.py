"""Two-way voice calls with Iris from your phone, with live PC status and control. Local-first AI.

The server listens on 127.0.0.1 only. `scripts/remote-call.ps1 Enable` makes
it reachable from devices on your own Tailscale network via `tailscale serve`
(HTTPS, tailnet-only; Funnel is never used). Access additionally needs the
pairing PIN, and, when configured, your Tailscale login.

Speech is transcribed locally with faster-whisper (large-v3-turbo) and answered by the
orchestrator on the "phone" channel (jarvis_core/speech.py). Consequential actions are approved only
by tapping Approve on the signed-in call page, which shows the exact action;
spoken words never approve anything. Replies are spoken with local neural voices:
Kokoro (English) and Meta MMS (Tamil). The page also shows live PC status,
each step Iris takes, on-demand screen snapshots and quick controls.
"""
import argparse
import asyncio
import base64
from collections import deque
from datetime import datetime
from functools import partial
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

# Started as a script (pythonw voice_call_server.py), this module is __main__; the route modules in jarvis_server
# import it as "voice_call_server". Register it under that name too, or they would load a second, separate copy
# with its own LIVE, sessions and locks (v2 3.7).
if __name__ == "__main__":
    sys.modules.setdefault("voice_call_server", sys.modules[__name__])
    from jarvis_core import native_preload

    native_preload.load()  # before any thread exists: loaded later, it can crash the server (2026-12-29)
import tempfile
import threading
import time

import numpy

import assistant
from jarvis_core import live_progress, login_guard, state
from jarvis_core.branding import ASSISTANT_NAME
from jarvis_core.reply_language import mostly_tamil
import ollama_runtime

HOST, PORT = "127.0.0.1", 8765
PAGE = Path(__file__).with_name("voice_call.html")
STATIC = Path(__file__).with_name("static")
SERVICE_WORKER = STATIC / "sw.js"
LOCAL_TOKEN = state.ROOT / "local-hud-token"
LONG_TASK_SECONDS = 15
SESSION_SECONDS = 12 * 3600
MAX_AUDIO_SECONDS = 30
APPROVAL_SECONDS = 120
class _SessionStore:
    """Web sign-ins (cookie token -> expiry, and the paired device that opened it, if any), kept on disk so
    restarting the server doesn't sign the phone out. Only SHA-256 hashes of the tokens are stored. Re-read when the
    file changes, so `--new-pin` (another process) signs everything out of a running server too (v2 2.8)."""

    def __init__(self, path):
        self.path, self._data, self._mtime, self._lock = path, None, None, threading.Lock()

    @staticmethod
    def _key(token):
        import hashlib

        return hashlib.sha256(str(token).encode("utf-8")).hexdigest()

    def _load(self):
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            mtime = None
        if self._data is None or mtime != self._mtime:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                self._data = {key: value if isinstance(value, dict) else {"exp": float(value)}
                              for key, value in raw.items()}
            except (OSError, ValueError, AttributeError, TypeError):
                self._data = {}
            self._mtime = mtime
        return self._data

    def _save(self, data):
        self._data = data
        try:
            state.atomic_write(self.path, json.dumps(data))
            self._mtime = self.path.stat().st_mtime
        except OSError:
            pass  # still works for this run

    def get(self, token, default=None):
        """The session's expiry, or `default`."""
        entry = self.entry(token)
        return entry["exp"] if entry else default

    def entry(self, token):
        if not token:
            return None
        with self._lock:
            return self._load().get(self._key(token))

    def __setitem__(self, token, expiry):
        self.add(token, expiry)

    def add(self, token, expiry, device="", via=""):
        """`via` ("vpn") is kept in the entry only when set: a session made over the VPN works only over the VPN,
        and any entry without it never works there (web.session_entry)."""
        with self._lock:
            now = time.time()
            data = {key: value for key, value in self._load().items() if value.get("exp", 0) > now}
            data[self._key(token)] = {"exp": float(expiry), **({"device": device} if device else {}),
                                      **({"via": via} if via else {})}
            self._save(data)

    def drop_device(self, device_id):
        """End every web session a device opened (the device was removed)."""
        with self._lock:
            self._save({key: value for key, value in self._load().items() if value.get("device") != device_id})

    def clear(self):
        with self._lock:
            self._save({})


_sessions = _SessionStore(state.ROOT / "web-sessions.json")


def change_pin(pin):
    """A new pairing PIN signs out every paired device and every web session (v2 2.8, M3): whoever knew the old PIN,
    or holds a key or cookie made with it, has to sign in again."""
    from jarvis_core import app_devices

    state.save_settings({"call_pin": pin})
    app_devices.revoke_all()
    _sessions.clear()
    state.audit("voice_call", "pin_changed", {"signed_out": "all devices and web sessions"})


def new_pin():
    return f"{secrets.randbelow(10**8):08d}"


_login_guard = login_guard.LoginGuard()
_turn_lock = threading.Lock()
_ollama = {}
_ollama_lock = threading.Lock()

# ---------------------------------------------------------------- live activity and approvals
_live_lock = threading.Lock()
LIVE = {"busy": False, "request": "", "steps": deque(maxlen=40), "pending": None, "last_reply": "", "last_brain": {},
        # "hearing" while speech is being recognized; recent spoken turns from any device (the phone's "Hey Iris"
        # listener too), so every open window shows the conversation and its progress.
        "stage": "", "heard": "", "turns": deque(maxlen=10)}
_metrics = {"data": None, "time": 0.0, "wanted": 0.0}
_screen_watch = {}
_keep_awake = None


def keep_awake():
    global _keep_awake
    if _keep_awake is None:
        from jarvis_core.tools_system import KeepAwake

        _keep_awake = KeepAwake()
    return _keep_awake


def page_build():
    """Version of the HUD page (its file's change time), so open windows can reload themselves after an update."""
    try:
        return str(int(PAGE.stat().st_mtime))
    except OSError:
        return ""


def _has_key(name):
    from jarvis_core.secret_store import has_secret

    try:
        return has_secret(name)
    except Exception:  # noqa: BLE001
        return False


def _cloud_status(settings_now):
    from jarvis_core.runtime import MESSAGES_MODELS, brain_label, cloud_choice, messages_model_options

    provider, model = cloud_choice(settings_now)
    options = []  # what the HUD Brain button cycles through (after Local)
    if _has_key("groq"):
        options.append({"id": "groq", "label": "Groq", "vendor": "Groq"})
    if _has_key("anthropic"):
        options += [{"id": m, "label": MESSAGES_MODELS[m]["label"], "vendor": MESSAGES_MODELS[m]["vendor"]}
                    for m in messages_model_options(settings_now)]
    label, vendor = brain_label(provider, model)
    return {"on": bool(settings_now.get("cloud_brain")) and not settings_now.get("local_only_mode"),
            "local_only_mode": bool(settings_now.get("local_only_mode")), "provider": provider, "model": model, "label": label,
            "vendor": vendor, "current": "groq" if provider == "groq" else model, "options": options,
            "key": bool(options), "scope": settings_now.get("cloud_scope", "safe")}


CODEX = {"rows": [], "at": 0.0}


TASKS = None  # the task engine (jarvis_core/tasks.py), started with the server


def task_engine():
    """The server's task engine: handlers registered, tasks a previous run left behind recovered."""
    global TASKS
    if TASKS is None:
        from jarvis_core import claude_retry, tasks

        engine = tasks.Engine()
        engine.handle(claude_retry.KIND, claude_retry.run_task)

        def to_activity(task_id, kind, data):  # what tasks report shows in the HUD's activity feed
            if kind == "note" and data.get("text"):
                record_step("done" if data.get("ok") else "failed", data["text"])

        engine.listeners.append(to_activity)
        engine.listeners.append(tell_about_task)
        from jarvis_core.agent import wiring

        wiring.install(engine)  # Intelligence 2.0: registers the agent loop only while the agent_loop setting is on
        engine.recover()
        TASKS = engine
    return TASKS


def tell_about_task(task_id, kind, data):
    """A multi-step task needs the owner's OK, or ended: say so on the phone. Its chat shows the rest. Before 2026-12-29
    nobody was told, and a question no one saw counted as "no" after ten minutes."""
    if kind not in ("approval_asked", "done", "failed"):
        return
    from jarvis_core import tasks

    task = tasks.get(task_id) or {}
    if task.get("kind") != "agent_loop":
        return
    import jarvis_push

    title = str(task.get("title") or "your task")[:120]
    if kind == "approval_asked":
        jarvis_push.send("jarvis_tasks", f"{ASSISTANT_NAME} needs your approval", str(data.get("summary", "")).splitlines()[0][:200]
                         if data.get("summary") else title, tag="approval",
                         speak=f"{ASSISTANT_NAME} needs your approval. Open {ASSISTANT_NAME} to approve or deny.")
    else:
        done = kind == "done"
        jarvis_push.send("jarvis_tasks", f"{ASSISTANT_NAME} finished your task" if done else f"{ASSISTANT_NAME} couldn't finish your task",
                         title, tag="task-done")


def active_agent_task():
    """The multi-step task being worked on (or waiting for the owner), newest first, else "": Home and the chat follow it."""
    if state.load_settings().get("agent_loop") is not True:
        return ""
    from jarvis_core import tasks

    try:
        rows = tasks.listing(("running", "waiting_approval", "queued"), 10)
    except Exception:  # noqa: BLE001 - the status must never fail because of this
        return ""
    return next((row["id"] for row in rows if row.get("kind") == "agent_loop" and not (row.get("payload") or {}).get("paused")), "")


def gpu_loop():
    """Every 30 s: release optional speech models nobody used for 10 minutes (jarvis_core/gpu.py), and stop MCP
    servers that are idle, removed or re-approved (jarvis_core/mcp_client.py)."""
    from jarvis_core import gpu

    ticks = 0
    while True:
        time.sleep(30)
        try:
            gpu.sweep()
        except Exception as error:  # noqa: BLE001 - never stop the loop
            state.audit("gpu", "sweep_error", {"error": str(error)[:200]})
        try:
            from jarvis_core import mcp_client

            mcp_client.sweep()  # v2 7.2: idle, removed or re-approved MCP servers are stopped
        except Exception as error:  # noqa: BLE001
            state.audit("mcp", "sweep_error", {"error": str(error)[:200]})
        try:
            from jarvis_server import companion_personal

            companion_personal.tick()  # the Companion's scheduled briefings and monitoring rules (a no-op while it is off)
        except Exception as error:  # noqa: BLE001
            state.audit("companion", "tick_error", {"error": str(error)[:200]})
        ticks += 1
        if ticks % 20 == 0:  # every 10 minutes: indexed folders follow file changes (v2 7.3)
            try:
                from jarvis_core import memory

                if memory.path().exists() and memory.folders():
                    memory.reindex()
            except Exception as error:  # noqa: BLE001
                state.audit("memory", "reindex_error", {"error": str(error)[:200]})


def claude_retry_loop():
    """Every 5 s: Claude Code sessions stopped by an API error get a task each (jarvis_core/claude_retry.sync), and the
    task engine runs what is due (typing "continue" in the tab when due: checked on screen, capped, rate limits wait
    for their reset). Since v2 4.5 the engine keeps the retries' state, attempts and history."""
    from jarvis_core import claude_retry

    while True:
        time.sleep(5)
        try:
            engine = task_engine()
            claude_retry.sync(engine)
            engine.run_due()
        except Exception as error:  # noqa: BLE001 - never stop the loop
            state.audit_best_effort("claude_retry", "loop_error", {"error": str(error)[:200]})


def codex_loop():
    """Every 10 s: Codex sessions from this account and from every account whose Iris helper is connected."""
    from jarvis_core import codex_status, sessions

    hooked = set()  # accounts whose Codex already has the phone-approval hook (checked once per server run)

    def ensure_hook(session, install):
        if session in hooked:
            return
        try:
            result = install()
            hooked.add(session)
            if result.get("added"):
                state.audit("codex", "approval_hook_added", {"path": result.get("path")})
        except Exception as error:  # noqa: BLE001 - try again next round
            state.audit("codex", "approval_hook_failed", {"error": str(error)[:200]})

    while True:
        # Codex's settings are the user's: the hook is added only when they turned codex_approval_hook on.
        if state.load_settings().get("codex_approval_hook") is True:
            ensure_hook(sessions.own_session(), codex_status.install_approval_hook)
        rows = []
        try:
            rows += codex_status.sessions()
        except Exception as error:  # noqa: BLE001
            state.audit("codex", "read_failed", {"error": str(error)[:200]})
        for session in sessions.helper_sessions():
            if session == sessions.own_session():
                continue
            if state.load_settings().get("codex_approval_hook") is True:
                ensure_hook(session, lambda: sessions.call("codex_hook", {}, timeout=8, session=session) or {})
            try:
                rows += sessions.call("codex", {}, timeout=8, session=session) or []
            except Exception:  # noqa: BLE001 - that account's helper is busy or gone: skip it this round
                pass
        order = {"needs_you": 0, "working": 1, "quiet": 2, "idle": 3}
        rows.sort(key=lambda row: (order.get(row.get("state"), 4), row.get("seconds_ago", 1e9)))
        CODEX.update(rows=rows[:6], at=time.time())
        from jarvis_core import companion_sources  # the Companion feed (no-op while it is off)

        companion_sources.codex_rows(rows)
        companion_sources.agent_approvals(claude_approvals)
        time.sleep(10)


APPROVALS = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "JarvisShared" / "approvals"


def approval_file(request_id):
    """The waiting request's file: approvals/<account>/<id>.json, one folder per Windows account so no account can
    answer or forge another's prompts (v2 2.1, finding H3). None when it isn't waiting."""
    found = sorted(APPROVALS.glob(f"*/{request_id}.json")) if APPROVALS.is_dir() else []
    return found[0] if found else None


def sign_decision(pending, request_id, decision):
    """The answer for a waiting hook, signed with its account's secret so another account can't forge one (v2 2.1)."""
    from jarvis_core import sessions

    token = sessions.account_token(pending.parent.name)
    if not token:
        return decision  # secrets not set up: the hook accepts unsigned answers then
    body = {key: value for key, value in decision.items() if key != "sig"}
    signature = hmac.new(token.encode("utf-8"), f"{request_id}\n{json.dumps(body, sort_keys=True)}".encode("utf-8"),
                         "sha256").hexdigest()
    return {**body, "sig": signature}


def claude_approvals():
    """Claude Code permission requests waiting for a tap on the phone (written by claude_code_hook.py)."""
    from jarvis_core.tools_misc import claude_code_sessions, session_label

    states = None  # {session id: state}, read only when a prompt has been waiting for long
    items = []
    for path in sorted(APPROVALS.glob("*/*.json"), key=lambda item: item.name) if APPROVALS.is_dir() else []:
        try:
            age = time.time() - path.stat().st_mtime
            data = json.loads(path.read_text(encoding="utf-8"))
            if age > (900 if data.get("mode") == "screen" else 150):
                if data.get("mode") != "screen" or age > 12 * 3600:
                    continue  # the hook has given up on it
                # On the PC's screen it waits for as long as it takes, so it stays here while that session still waits.
                if states is None:
                    states = {row["session_id"]: row["state"] for row in claude_code_sessions()}
                if states.get(data.get("session")) != "needs_you":
                    continue
        except (OSError, ValueError):
            continue
        item = {key: data.get(key, "") for key in ("id", "agent", "project", "tool", "action", "created")}
        item["project"] = session_label(data.get("session", ""), item["project"])  # which session, not only which folder
        item["kind"] = data.get("kind") or "permission"
        # The same choices as the terminal's prompt (older hooks wrote none: Yes / No).
        item["options"] = data.get("options") or [{"id": "allow", "label": "Yes"}, {"id": "deny", "label": "No"}]
        if item["kind"] == "question":
            item["questions"] = data.get("questions") or []
        if item["kind"] == "plan":
            item["plan"] = data.get("plan", "")
        items.append(item)
    return items


def check_agent_answer(request, data):
    """The phone's answer to a Claude Code / Codex prompt, checked against what that prompt offered. Returns the
    decision to hand to the hook, or raises ValueError."""
    message = str(data.get("message", "") or "").strip()[:1000]
    if request.get("kind") == "question":
        answers = data.get("answers")
        if not isinstance(answers, dict) or not answers:
            raise ValueError("Pick an answer.")
        questions = {item.get("question"): item for item in request.get("questions") or []}
        checked, picks = {}, {}
        for question, value in answers.items():
            item = questions.get(question)
            if item is None:
                raise ValueError("That question isn't being asked.")
            labels = {option.get("label") for option in item.get("options") or []}
            chosen = value if isinstance(value, list) else [value]
            chosen = [str(pick).strip() for pick in chosen if str(pick).strip()]
            if not chosen or (len(chosen) > 1 and not item.get("multiSelect")):
                raise ValueError("Pick one answer for each question.")
            for pick in chosen:  # an offered option, or the user's own words ("Other"), like in the terminal
                if pick not in labels and len(pick) > 500:
                    raise ValueError("Keep your own answer under 500 characters.")
            checked[question] = ", ".join(chosen)  # multi-select: labels joined with commas (the documented form)
            picks[question] = chosen
        if set(checked) != set(questions):
            raise ValueError("Answer every question.")
        return {"answers": checked, "picks": picks}
    choice = str(data.get("decision", ""))
    offered = {option.get("id") for option in request.get("options") or []} or {"allow", "deny"}
    if choice not in offered:
        raise ValueError("That choice isn't offered.")
    return {"choice": choice, "message": message}


def screen_account():
    from jarvis_core import sessions

    return sessions.view()


# Sign-in at power-on (unlock_agent.py, the owner's opt-in): shown as a warning in Settings while on (v2 2.13, H6).
AUTO_SIGN_IN = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "JarvisUnlock" / "auto-sign-in"


def _unlock_ready():
    from jarvis_core import unlock

    return unlock.ready()


def _switch_info():
    """Accounts the phone can switch to (with a saved PIN) and the one on screen now."""
    import getpass

    from jarvis_core import sessions, unlock

    view = sessions.view()
    on_screen = (view.get("user") if view.get("remote") else getpass.getuser()) or ""
    return {"accounts": unlock.accounts() if unlock.available() else [], "on_screen": on_screen}


def pc_locked():
    from jarvis_core import sessions
    from jarvis_core.tools_system import is_locked

    other = sessions.view()
    if other["remote"]:  # another account is on screen: its helper knows whether that screen is locked
        return other["locked"]
    try:
        return is_locked()
    except OSError:
        return None


def _now():
    return datetime.now(state.IST).strftime("%H:%M:%S")


def record_step(event, name, details="", *, live_request=None):
    labels = {"allowed": "approved to run", "denied": "denied", "running": "running", "done": "done",
              "failed": "failed"}
    spoken = None
    with _live_lock:
        step = {"time": _now(), "tool": name, "event": labels.get(event, event),
                "details": str(details)[:200] if event in {"denied", "failed"} else ""}
        LIVE["steps"].append(step)
        if event == "running" and live_request is not None and not live_request.cancelled:
            summary = live_progress.progress_phrase(name, details)
            step["summary"] = summary
            live_request.live_steps.append(step)
            now = time.monotonic()
            if now >= live_request.next_progress:
                live_request.next_progress = now + 4.0
                spoken = summary
    if spoken is not None:
        live_request.on_text("progress", spoken)


def phone_confirm(summary):
    """Wait for a tap on the call page. Only one approval can be pending; it expires after two minutes."""
    request = {"id": secrets.token_urlsafe(12), "summary": summary, "event": threading.Event(), "answer": False}
    with _live_lock:
        if LIVE["pending"] is not None:
            return False
        LIVE["pending"] = request
        LIVE["steps"].append({"time": _now(), "tool": "", "event": "waiting for your approval on the phone",
                              "details": summary[:200]})
    asking = state.current_request()
    call = getattr(asking, "live_call", None)
    if call and callable(getattr(asking, "on_text", None)):
        # Iris Live (owner's request 2026-12-01): ask on the call itself; the caller answers yes or no aloud
        # (jarvis_server/live_voice.py) or taps Allow / Deny on the call screen.
        request["live"] = call
        asking.on_text("progress", f"I need your OK to: {summary.splitlines()[0][:160].rstrip('.')}. Shall I go ahead?")
    import jarvis_push

    jarvis_push.send("jarvis_tasks", f"{ASSISTANT_NAME} needs your approval", summary.splitlines()[0][:200], tag="approval",
                     speak=f"{ASSISTANT_NAME} needs your approval. Open {ASSISTANT_NAME} to approve or deny.")
    from jarvis_core import companion_sources

    companion_sources.jarvis_approval(request["id"], True)
    try:
        deadline = time.monotonic() + APPROVAL_SECONDS
        while time.monotonic() < deadline and not state.paused() and not state.turn_cancelled():
            if request["event"].wait(0.5):
                break
        answer = request["answer"] and not state.paused() and not state.turn_cancelled()
        state.audit("phone_approval", "approved" if answer else "declined_or_expired", {"summary": summary})
        return answer
    finally:
        with _live_lock:
            if LIVE["pending"] is request:
                LIVE["pending"] = None
        companion_sources.jarvis_approval(request["id"], False)


def metrics_loop():
    """Measure system status every few seconds, only while a phone is watching."""
    from jarvis_core import tools_desktop, tools_system

    while True:
        if time.monotonic() - _metrics["wanted"] < 30:
            data = {}
            try:
                data["system"] = tools_system.overview()
            except Exception as error:  # noqa: BLE001 - show the failure on the page
                data["system"] = {"error": str(error)[:200]}
            try:
                window = tools_desktop.active_window()
                data["active_window"] = {"title": window.get("title", ""), "app": window.get("process", "")}
            except Exception:  # noqa: BLE001
                data["active_window"] = None
            _metrics.update(data=data, time=time.monotonic())
        time.sleep(4)


# ---------------------------------------------------------------- local model and speech
def ensure_ollama():
    """Start the local model's listener if it isn't running (once, then left running: ollama_runtime.ensure_running). A PC without
    it still does quick commands, tells the time and uses a cloud brain, so a failure stops nothing here: a request that does need
    the local AI gets the plain reason from its engine (jarvis_core.models.NotReady)."""
    with _ollama_lock:
        try:
            process = ollama_runtime.ensure_running()
        except (OSError, RuntimeError) as error:
            state.audit("engine", "start_failed", {"error": str(error)[:120]})
            return
        if process is not None:
            _ollama["process"] = process


def stop_owned_ollama():
    """Only for the power-on background copy handing over at sign-in: the listener it started in that session goes,
    and the sign-in copy starts its own."""
    process = _ollama.pop("process", None)
    if process is not None and process.poll() is None:
        try:
            import psutil

            parent = psutil.Process(process.pid)
            for child in parent.children(recursive=True) + [parent]:
                child.kill()
        except Exception:  # noqa: BLE001 - best effort while exiting
            pass


def ensure_local_token():
    """Iris Desktop's sign-in token for this Windows account (it trades it at /api/v1/session). Made once when
    missing, so a fresh install works without the old dashboard (which used to be the only thing that made it);
    an existing token is never replaced. The folder is the user's own %LOCALAPPDATA%."""
    try:
        if LOCAL_TOKEN.read_text(encoding="utf-8").strip():
            return False
    except OSError:
        pass
    state.atomic_write(LOCAL_TOKEN, secrets.token_urlsafe(32))
    state.audit("api", "local_token_created", {})
    return True


def emergency_hotkey_probe():
    """Return the stop dispatcher while Desktop's main thread renews its registration report."""
    try:
        import psutil
    except ImportError:
        return None

    try:
        with (state.ROOT / "emergency-hotkey.json").open("rb") as source:
            raw = source.read(513)
        if len(raw) > 512:
            return None
        report = json.loads(raw)
        if not isinstance(report, dict) or report.get("ok") is not True:
            return None
        pid, at = report.get("pid"), report.get("at")
        now = time.time()
        if type(pid) is not int or not 0 < pid <= 0xffffffff:
            return None
        if type(at) not in (int, float) or not now - 15 <= at <= now:
            return None
        desktop = psutil.Process(pid)
        if (desktop.name().casefold() in ("iris-desktop.exe", "jarvis-desktop.exe")
                and desktop.create_time() <= at and desktop.is_running()):
            return assistant.emergency_stop
    except (OSError, ValueError, OverflowError, psutil.Error):
        pass
    return None


def settings():
    data = state.load_settings()
    if not data.get("call_pin"):
        data = state.save_settings({"call_pin": new_pin()})
    return data


def transcribe(pcm, language):
    from jarvis_core import speech

    audio = numpy.frombuffer(pcm, dtype="<i2").astype("float32") / 32768.0
    return speech.transcribe(audio, language)


def transcribe_for_ptt(pcm):
    """Hold-to-talk speech-to-text: the same local engine as voice requests. (text, language)."""
    return transcribe(pcm, "auto")


def submit_ptt_request(text, language):
    """A hold-to-talk transcript becomes one request on the voice channel (voice cannot approve consequential
    actions, jarvis_core/permissions.py). Not spoken back; the reply shows in the HUD like any other. Never logs the text."""
    if not _turn_lock.acquire(blocking=False):
        state.audit("ptt", "dropped", {"reason": "busy"})
        return
    try:
        info = {}
        with _live_lock:
            LIVE.update(busy=True, request=text)
        try:
            reply, trace, _ = assistant.run_request(text, assistant.MODELS[0], "voice", language="ta" if language == "ta" else "en",
                                                    info=info, spoken=True)
            with _live_lock:
                LIVE["last_reply"], LIVE["last_brain"] = (reply or "")[:500], info
        finally:
            with _live_lock:
                LIVE.update(busy=False, request="")
    except Exception as error:  # noqa: BLE001
        state.audit("ptt", "request_failed", {"error": str(error)[:200]})
    finally:
        _turn_lock.release()


def speak_wav(text, language):
    from jarvis_core import speech

    data = speech.synthesize(text, language)
    return base64.b64encode(data).decode("ascii") if data else ""


# Spoken replies start with their first sentence; the rest is made while that plays and fetched from
# /turn/audio. Gemini's voice needs ~4 s per request whatever the length; this PC's voice ~0.7 s per sentence,
# so long answers use this PC's voice (2026-11-25: a 358-character answer took 5.9 s with Gemini).
LONG_REPLY_CHARS = 150
SPEECH_JOBS = {}
_speech_jobs_lock = threading.Lock()


def split_for_speech(text):
    """(first part, rest): the first sentence, joined with the next while it's very short ("Sure. ...")."""
    sentences = [part for part in re.split(r"(?<=[.!?\u0964])\s+", (text or "").strip()) if part]
    if not sentences:
        return "", ""
    first = sentences.pop(0)
    while sentences and len(first) < 20:
        first += " " + sentences.pop(0)
    if len(first) > 60:  # one long sentence: start speaking at its first comma or colon instead
        pause = re.search(r"[,:;]\s", first[20:])
        if pause:
            cut = 20 + pause.start() + 1
            sentences.insert(0, first[cut:].strip())
            first = first[:cut]
    return first, " ".join(sentences)


def speak_reply(text, language):
    """(base64 WAV of the first part, token for the rest or "")."""
    from jarvis_core import speech

    # Long replies use this PC's voice (faster); so does every reply the cloud brain didn't write, because an online
    # voice (Gemini) would send it to Google (v2 2.11, M11).
    local = len(text or "") > LONG_REPLY_CHARS or (LIVE.get("last_brain") or {}).get("brain") != "cloud"
    first, rest = split_for_speech(text)
    data = speech.synthesize(first, language, local=local) if first else b""
    token = ""
    if rest:
        token = secrets.token_hex(8)
        job = {"event": threading.Event(), "audio": "", "made": time.monotonic()}
        with _speech_jobs_lock:
            for old in [key for key, value in SPEECH_JOBS.items() if time.monotonic() - value["made"] > 300]:
                SPEECH_JOBS.pop(old, None)
            SPEECH_JOBS[token] = job

        def make_rest():
            try:
                more = speech.synthesize(rest, language, local=local)
                job["audio"] = base64.b64encode(more).decode("ascii") if more else ""
            finally:
                job["event"].set()

        threading.Thread(target=make_rest, daemon=True, name="iris-speech-rest").start()
    return (base64.b64encode(data).decode("ascii") if data else ""), token


# Instant replies: no brain call, and their voice is made once and kept on disk (Gemini's voice takes ~4 s over the
# network and its free tier allows only a few requests a day). A greeting took 62 s on 2026-11-24.
QUICK_VOICE = state.ROOT / "quick-voice"
WAKE_REPLY = {"en": "Yes?", "ta": "ஆம்?"}
GREETING_REPLY = {"en": "Hello! What can I do for you?", "ta": "வணக்கம்! நான் என்ன செய்யட்டும்?"}
GREETING = re.compile(r"^\W*(?:hi|hello|hey|hai|hiya|yo|good (?:morning|afternoon|evening|night)|how are you(?: doing)?|"
                      r"what'?s up|வணக்கம்|ஹலோ|ஹாய்)(?:\W+(?:there|again|buddy|bro|today|iris|jarvis))*\W*$", re.I)


# Ends the phone's continued conversation (plain words only: "jarvis stop" and "stop everything" stay the
# emergency stop).
END_CONVERSATION = re.compile(r"^\W*(?:ok(?:ay)?\W+)?(?:stop|stop listening|that'?s all|that is all|that'?s it|"
                              r"bye(?:\W+bye)?|goodbye|good bye|thank you|thanks|no thanks|nothing|never ?mind|"
                              r"cancel|i'?m done|done|நன்றி|போதும்|சரி போதும்|அவ்வளவு தான்)\W*$", re.I)


def ends_conversation(command):
    return bool(END_CONVERSATION.match(command or ""))


def quick_reply(command, language):
    """A canned answer for a bare greeting, or None."""
    if GREETING.match(command or ""):
        return GREETING_REPLY["ta" if language == "ta" else "en"]
    return None


def _quick_voice_file(text, language):
    import hashlib

    settings = state.load_settings()
    voice = settings.get("tamil_voice" if language == "ta" else "english_voice", "")
    return QUICK_VOICE / (hashlib.sha256(f"{language}|{voice}|{text}".encode("utf-8")).hexdigest()[:24] + ".wav")


def speak_quick(text, language):
    """speak_wav for fixed short replies, cached on disk per voice."""
    path = _quick_voice_file(text, language)
    try:
        return base64.b64encode(path.read_bytes()).decode("ascii")
    except OSError:
        pass
    from jarvis_core import speech

    data = speech.synthesize(text, language)
    if data:
        try:
            QUICK_VOICE.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        except OSError:
            pass
    return base64.b64encode(data).decode("ascii") if data else ""


VOICE_DEBUG = state.ROOT / "voice-debug"
VOICE_DEBUG_KEEP = 30
VOICE_DEBUG_DAYS = 7


# The phone brain relay (/brain/v1/messages): fields PhoneBrain.kt sends, a token cap, and a per-device rate limit.
RELAY_FIELDS = {"model", "max_tokens", "system", "messages", "tools", "tool_choice", "output_config", "thinking",
                "metadata", "temperature", "stop_sequences"}
RELAY_MAX_TOKENS = 8192
RELAY_LIMIT, RELAY_WINDOW = 40, 300  # requests per device per 5 minutes (a phone task is up to 15 steps)
_relay_calls = {}

WAKE_SETS_KEPT = 3  # recording sets kept in wake-training (the newest)
_wake_training = {"process": None}

# Direct actions from the HUD / phone (v2 3.3, finding M7): not made by the model, so they don't pass the broker,
# but they still go through one server-side check. "confirm": the page showed exactly what happens and the user said
# yes (sent as confirmed: true; before, only the page's own dialog asked). "code": it makes a coding agent or the
# mouse and keyboard act on the PC, which safe mode doesn't allow.
def direct_action_refused(action, data, device=""):
    """Kept for callers outside the routes; the rules live in jarvis_core/permissions.py (v2 3.3)."""
    from jarvis_core import permissions

    return permissions.authorize(action, data, permissions.Caller("phone" if device else "web", device, False))


def allowed_while_paused(action, data):
    from jarvis_core import permissions

    return permissions.ACTIONS["control"].allowed_paused({**(data or {}), "action": action})


def save_voice_debug(pcm, language, result):
    """Keep the last few accepted voice turns (audio + what was heard + scores) on this PC, to tune recognition with
    real calls. Off by default; on with `iris-settings voice-debug on`. Rejected sound (other voices, background)
    is never kept, and turns older than VOICE_DEBUG_DAYS are deleted (v2 M12)."""
    if not state.load_settings().get("voice_debug", False):
        return
    if result.get("ignored") or not result.get("heard"):
        return
    import json
    import wave

    from jarvis_core import speech

    try:
        VOICE_DEBUG.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        with wave.open(str(VOICE_DEBUG / f"{stamp}.wav"), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(16000)
            out.writeframes(pcm)
        info = {key: result.get(key) for key in ("heard", "ignored", "speaker_score", "wake_score", "spoken_language",
                                                 "timing")}
        info.update(page_language=language, recognition=dict(speech.LAST_TURN), reply=(result.get("reply") or "")[:200])
        (VOICE_DEBUG / f"{stamp}.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
        cutoff = time.time() - VOICE_DEBUG_DAYS * 86400
        turns = sorted(VOICE_DEBUG.glob("*.wav"))
        for old in turns[:-VOICE_DEBUG_KEEP] + [path for path in turns[-VOICE_DEBUG_KEEP:]
                                                 if path.stat().st_mtime < cutoff]:
            old.unlink(missing_ok=True)
            old.with_suffix(".json").unlink(missing_ok=True)
    except OSError as error:
        state.audit("voice_call", "debug_save_failed", {"error": str(error)[:200]})


def preload_speech():
    """Load the recognizer and both voices in the background, so the first call turn isn't slow."""
    from jarvis_core import speech, voiceprint, wakeword

    def brain_libraries():  # ~15 s of imports that otherwise land on the first request after a restart
        import anthropic  # noqa: F401
        import openjarvis.agents  # noqa: F401

    def warm_voices():
        # The first sentence a voice speaks after loading is slow (6.9 s on the GPU for "It's 12:08 PM." on
        # 2026-11-25; the Tamil voice's first load is ~21 s): speak once here so no request pays for it.
        for language, text in (("en", f"{ASSISTANT_NAME} is ready."), ("ta", "தயார்.")):
            started = time.monotonic()
            speech.synthesize(text, language, local=True)
            state.audit("speech", "voice_warm", {"language": language, "seconds": round(time.monotonic() - started, 1)})

    def quick_voices():  # made once per voice, then read from disk
        for replies in (WAKE_REPLY, GREETING_REPLY):
            for language, text in replies.items():
                if not _quick_voice_file(text, language).is_file():
                    speak_quick(text, language)

    # What hearing needs first (a request can arrive right after a restart), then the brain, the voices and Tamil.
    # Tamil Whisper isn't preloaded: it loads when Tamil is first heard, on the GPU only if the local model still
    # fits (jarvis_core/gpu.py, v2 4.4).
    for load in (speech.recognizer, voiceprint._extractor, wakeword._model, brain_libraries, speech._kokoro,
                 quick_voices, speech._mms_tamil, warm_voices):
        try:
            load()
        except Exception as error:  # noqa: BLE001 - a missing model falls back at use time
            state.audit("speech", "preload_failed", {"model": load.__name__, "error": str(error)[:200]})


def answer(text, language, session, spoken=False, cancel=None, *, deep=False, local_only=False, pictures=None):
    """Run one request with the last two exchanges of this call as context."""
    # (Was named `spoken`, which overwrote the flag below: every typed request then used the voice-call model.)
    normalized = text.strip(" .!").casefold().replace(",", "")
    if normalized in {phrase.replace(",", "") for phrase in assistant.STOP_PHRASES} or "stop everything" in normalized:
        stopped = assistant.emergency_stop()
        record_step("done", "emergency stop")
        LIVE["last_brain"] = {"brain": "local", "model": "", "provider": ASSISTANT_NAME}
        return f"Emergency stop engaged. {ASSISTANT_NAME} is paused." + (f" Stopped {', '.join(stopped)}." if stopped else ""), []
    # Conversation memory (including what was tried and what failed) is shared across the phone, the PC HUD,
    # voice and the terminal; run_request adds it, and only cloud-handled exchanges ever go to the cloud.
    info = {}
    if pictures:  # photos or video stills in the chat: looked at locally, without tools
        from jarvis_core import chat_pictures

        reply = chat_pictures.answer(text, pictures, language=language, info=info)
        LIVE["last_brain"] = info
        return reply, []
    observer = record_step
    if getattr(cancel, "live_call", None):
        observer = partial(record_step, live_request=cancel)
    content, trace, _ = assistant.run_request(
        text, assistant.MODELS[0], "phone", language=language, confirmer=phone_confirm, observer=observer,
        info=info, spoken=spoken, cancel=cancel, **({"deep": True} if deep else {}),
        **({"local_only": local_only} if local_only else {}))
    LIVE["last_brain"] = info
    return content, [f"{item['name']} {'ok' if item['success'] else 'denied/failed'}" for item in trace]


def run_turn(text, reply_language, session, speak, spoken=False, on_text=None, on_request=None, *, deep=False,
             local_only=False, pictures=None):
    """One request. on_text(kind, piece) receives the reply as the local model writes it (see models.streamed_chat);
    on_request(token) receives this request's token, so that only this request can be stopped."""
    request = state.start_request("phone")  # the phone's Stop ends this request only (v2 2.9)
    if on_text is not None:
        request.on_text = on_text
    if on_request is not None:
        on_request(request)
    state.bind_request(request)
    with _live_lock:
        LIVE.update(busy=True, request=text)
        LIVE["steps"].append({"time": _now(), "tool": "", "event": "request", "details": text[:200]})
        LIVE["last_brain"] = {k: v for k, v in (LIVE["last_brain"] or {}).items() if k != "task"}  # never an earlier request's task
    started = time.monotonic()
    try:
        thinking = time.monotonic()
        reply, tools = answer(text, reply_language, session, spoken=spoken, cancel=request,
                              **({"deep": True} if deep else {}), **({"local_only": local_only} if local_only else {}),
                              **({"pictures": pictures} if pictures else {}))
        LIVE.setdefault("timing", {})["think"] = round(time.monotonic() - thinking, 1)
        if request.cancelled:  # Stop on the phone: nothing more is done or said for this request
            record_step("done", "stopped by you")
            return "Stopped.", tools, "", ""
        with _live_lock:
            LIVE["last_reply"] = reply[:500]
        if time.monotonic() - started > LONG_TASK_SECONDS:
            import jarvis_push

            jarvis_push.send("jarvis_tasks", f"{ASSISTANT_NAME} finished your task", f"{text[:80]} — {reply[:150]}",
                             tag="task-done", speak=f"Task finished. {reply[:300]}")
            from jarvis_core import companion_sources

            companion_sources.long_task_done()
        speaking = time.monotonic()
        # A typed Tamil request is answered in Tamil whatever the page's language is: the English voice can't read it.
        voice_language = "ta" if mostly_tamil(reply) else reply_language
        audio, more = speak_reply(reply, voice_language) if reply and speak else ("", "")
        LIVE.setdefault("timing", {})["speak"] = round(time.monotonic() - speaking, 1)
        return reply, tools, audio, more
    finally:
        state.finish_request(request)
        state.bind_request(None)
        with _live_lock:
            LIVE.update(busy=False, request="")


def build_app(*, manage_displays=False):
    """The web app: every route and its handler. Handlers live in jarvis_server/<area>.py (Iris 2.0 milestone
    3.7); this table is the one place that lists them all."""
    from starlette.applications import Starlette
    from starlette.routing import Mount, Route, WebSocketRoute
    from starlette.staticfiles import StaticFiles

    from jarvis_core.host_guard import HostGuard
    from starlette.middleware import Middleware
    from starlette.middleware.cors import CORSMiddleware

    from jarvis_server import agents, api_v1, control, files, help as help_routes, onboarding as onboarding_routes, helpers, live, mirror, model_manager, input_share, audio, mic, camera, speak, live_voice, live_page, live_relay, live_setup, pages, phone_app, push, screen, voice, web  # noqa: F401 - used in the table
    from jarvis_server import extended_display, other_pcs

    # Cross-origin calls only from Iris Desktop's own origins, with a bearer token, never with cookies (v2 6.1).
    cors = Middleware(CORSMiddleware, allow_origins=list(api_v1.ORIGINS), allow_methods=["GET", "POST"],
                      allow_headers=["Authorization", "Content-Type"], allow_credentials=False, max_age=600)
    return Starlette(middleware=[Middleware(HostGuard, port=PORT), cors], exception_handlers={web.BodyError: web.body_error_response}, lifespan=extended_display.lifespan if manage_displays else None, routes=[
        *api_v1.ROUTES, *help_routes.ROUTES, *onboarding_routes.ROUTES, *model_manager.ROUTES, *input_share.ROUTES, *extended_display.ROUTES,
        *live_voice.ROUTES, *live_setup.ROUTES, *live_page.ROUTES, *live_relay.ROUTES, *files.routes(), *mirror.routes(), *other_pcs.ROUTES,
        Route("/", pages.page), Route("/hud.js", pages.page_script), Route("/sw.js", pages.service_worker), Route("/manifest.webmanifest", pages.manifest),
        Route("/local-login", pages.local_login, methods=["POST"]), Mount("/static", StaticFiles(directory=STATIC), name="static"),
        Route("/push/key", push.push_key), Route("/push/subscribe", web.needs("assistant", push.push_subscribe), methods=["POST"]),
        Route("/push/unsubscribe", push.push_unsubscribe, methods=["POST"]),
        Route("/push/settings", web.needs("assistant", push.push_settings), methods=["POST"]), Route("/push/test", web.needs("assistant", push.push_test), methods=["POST"]),
        Route("/login", pages.login, methods=["POST"]), Route("/status", pages.status),
        Route("/live", live.live), Route("/approve", live.approve, methods=["POST"]), Route("/turn", voice.turn, methods=["POST"]),
        Route("/turn/preview", voice.turn_preview, methods=["POST"]), Route("/turn/audio", web.needs("assistant", voice.turn_audio)),
        Route("/helper/poll", helpers.helper_poll, methods=["POST"]),
        Route("/helper/result", helpers.helper_result, methods=["POST"]),
        Route("/voice", web.needs("assistant", voice.voice_status)), Route("/voice/enroll", voice.voice_enroll, methods=["POST"]),
        Route("/voice/save", voice.voice_save, methods=["POST"]), Route("/voice/lock", voice.voice_lock, methods=["POST"]),
        Route("/text", voice.text, methods=["POST"]), Route("/screen", screen.screen), Route("/screen/stream", screen.screen_stream),
        WebSocketRoute("/screen/ws", screen.screen_ws), WebSocketRoute("/screen/video", screen.screen_video),
        WebSocketRoute("/api/v1/connect/audio", audio.pc_audio),  # C13 PC sound on the phone (preview)
        Route("/api/v1/connect/audio/settings", audio.audio_settings, methods=["GET", "POST"]),
        WebSocketRoute("/api/v1/connect/mic", mic.pc_mic),  # PC microphone on the phone (preview, safeguarded)
        WebSocketRoute("/api/v1/connect/speak", speak.pc_speak),  # the phone's voice on the PC's speakers
        Route("/api/v1/connect/mic/settings", mic.mic_settings, methods=["GET", "POST"]),
        WebSocketRoute("/api/v1/connect/camera", camera.pc_camera),  # PC camera on the phone (safeguarded like the microphone)
        Route("/api/v1/connect/camera/settings", camera.cam_settings, methods=["GET", "POST"]),
        Route("/screen/input", screen.screen_input, methods=["POST"]), Route("/control", control.control, methods=["POST"]),
        Route("/hangup", pages.hangup, methods=["POST"]), Route("/stop", live.stop, methods=["POST"]),
        Route("/claude/send", agents.claude_send, methods=["POST"]),
        Route("/claude/approve", agents.claude_approve, methods=["POST"]),
        Route("/brain/v1/messages", phone_app.brain_relay, methods=["POST"]),
        Route("/app/google-key", phone_app.app_google_key, methods=["POST"]),
        Route("/wake/samples", phone_app.wake_samples, methods=["POST"]),
        Route("/wake/model", web.needs("assistant", phone_app.wake_model)),
        Route("/codex/send", agents.codex_send, methods=["POST"]),
        Route("/app/register", phone_app.app_register, methods=["POST"]), Route("/app/login", phone_app.app_login),
        Route("/app/devices", phone_app.app_devices_list), Route("/app/devices/revoke", phone_app.app_devices_revoke, methods=["POST"]),
        Route("/app/events", phone_app.app_events), Route("/app/status", phone_app.app_status, methods=["POST"]),
        Route("/app/identity", phone_app.app_identity, methods=["POST"]),
        Route("/app/connect-info", phone_app.app_connect_info),
        Route("/app/notifications", phone_app.app_notifications, methods=["POST"]),
        Route("/app/outbox/{token}", phone_app.outbox_download),
        Route("/app/calls", phone_app.app_calls, methods=["POST"]),
        Route("/connect/pair", phone_app.connect_pair, methods=["POST"]), Route("/connect/pair/begin", phone_app.connect_pair_begin, methods=["POST"]), Route("/app/download", phone_app.app_download), Route("/claude/start", agents.claude_start, methods=["POST"]),
    ])


def serve_with_lan(server):
    """Run the main server; the local-network listener (Iris Connect C2, off by default) runs in the same event
    loop when the owner turned it on. It can never take the main server down, and stops with it."""
    from uvicorn._compat import asyncio_run

    from jarvis_core import connect_lan, connect_vpn

    async def both():
        async def start_lan():
            try:
                while not server.started:
                    if server.should_exit:
                        return
                    await asyncio.sleep(.05)
                await connect_lan.apply(build_app)
            except Exception as error:  # noqa: BLE001
                state.audit("connect_lan", "failed", {"error": repr(error)[:200]})

        async def run_vpn():
            try:
                await connect_vpn.supervise(server, build_app)  # off by default: it only reads the settings
            except Exception as error:  # noqa: BLE001
                state.audit("connect_vpn", "failed", {"error": repr(error)[:200]})

        async def run_ddns():
            try:
                from jarvis_core import remote_alt

                await remote_alt.supervise()  # only acts when the owner turned the DuckDNS updater on
            except Exception:  # noqa: BLE001 - never the error text: it could hold the update address
                state.audit("remote_alt", "updater_failed", {})

        starting = asyncio.get_running_loop().create_task(start_lan())  # kept: a task nobody holds can vanish
        vpn = asyncio.get_running_loop().create_task(run_vpn())
        ddns = asyncio.get_running_loop().create_task(run_ddns())
        try:
            await server.serve()
        finally:
            if not starting.done():
                starting.cancel()
            await asyncio.gather(starting, return_exceptions=True)
            await connect_lan.stop()
            vpn.cancel()  # supervise stops its listener as it ends
            await asyncio.gather(vpn, return_exceptions=True)
            await connect_vpn.stop()
            ddns.cancel()
            await asyncio.gather(ddns, return_exceptions=True)

    asyncio_run(both(), loop_factory=server.config.get_loop_factory())


def make_icons():
    """Draw the app and notification icons once (original design: concentric holographic rings)."""
    from PIL import Image, ImageDraw, ImageFilter

    folder = STATIC / "icons"
    folder.mkdir(parents=True, exist_ok=True)
    for size in (192, 512):
        target = folder / f"icon-{size}.png"
        if target.exists():
            continue
        image = Image.new("RGBA", (size, size), (2, 6, 13, 255))
        glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(glow)
        center = size / 2
        for radius, width, alpha in ((0.40, 0.035, 255), (0.30, 0.02, 200), (0.20, 0.05, 255)):
            r = size * radius
            draw.ellipse((center - r, center - r, center + r, center + r), outline=(79, 216, 255, alpha),
                         width=max(2, int(size * width)))
        r = size * 0.09
        draw.ellipse((center - r, center - r, center + r, center + r), fill=(200, 245, 255, 255))
        image.alpha_composite(glow.filter(ImageFilter.GaussianBlur(size * 0.03)))
        image.alpha_composite(glow)
        image.save(target)
    badge = folder / "badge-96.png"
    if not badge.exists():
        image = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.ellipse((10, 10, 86, 86), outline=(255, 255, 255, 255), width=8)
        draw.ellipse((36, 36, 60, 60), fill=(255, 255, 255, 255))
        image.save(badge)


def full_speed():
    """Task Scheduler starts this server at below-normal priority, and Windows 11 then throttles it as a background
    process (EcoQoS): speech that takes 1-2 s took 14-100 s (measured 2026-11-22). Run at normal priority without
    power throttling instead. Never above normal."""
    import ctypes

    try:
        import psutil

        psutil.Process().nice(psutil.NORMAL_PRIORITY_CLASS)
    except Exception as error:  # noqa: BLE001
        state.audit("voice_call", "priority_failed", {"error": str(error)[:200]})

    class Throttling(ctypes.Structure):
        _fields_ = [("Version", ctypes.c_ulong), ("ControlMask", ctypes.c_ulong), ("StateMask", ctypes.c_ulong)]

    # PROCESS_POWER_THROTTLING_EXECUTION_SPEED controlled, state off = never run this process in efficiency mode.
    info = Throttling(1, 0x1, 0x0)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.SetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
    kernel32.SetProcessInformation(kernel32.GetCurrentProcess(), 4, ctypes.byref(info), ctypes.sizeof(info))


def hand_over_at_sign_in(server):
    """Background (power-on) copy: when this account signs in, stop, so its sign-in copy (task
    Iris-VoiceCallServer, which waits for the lock) takes over with a desktop. That copy can do everything;
    this one reaches screens only through each account's helper (browser and Claude-terminal control need it)."""
    import getpass

    from jarvis_core import sessions

    me = getpass.getuser()
    before = sessions.sessions_of(me)
    while not server.should_exit:
        time.sleep(5)
        new = sessions.sessions_of(me) - before
        if new:
            state.audit("voice_call", "handing_over", {"to_session": min(new)})
            server.should_exit = True
            time.sleep(10)  # the graceful stop normally finishes well before this
            stop_owned_ollama()
            os._exit(0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show-pin", action="store_true", help="Print the pairing PIN and exit.")
    parser.add_argument("--new-pin", action="store_true", help="Generate a new pairing PIN and exit.")
    parser.add_argument("--set-pin", metavar="DIGITS", help="Set your own pairing PIN (8 to 12 digits) and exit.")
    parser.add_argument("--allow-login", help="Only allow this Tailscale login (email). Use '' to clear.")
    parser.add_argument("--restrict-login", action="store_true",
                        help="Allow only this PC's own Tailscale login, unless one is set already (used by remote-call.ps1 Enable).")
    parser.add_argument("--background", action="store_true",
                        help="Started at power-on with no desktop of its own (task Iris-VoiceCallServer-Boot): "
                             "serve the phone until this account signs in, then hand over to the sign-in copy.")
    args = parser.parse_args()
    if args.new_pin:
        change_pin(new_pin())
    if args.set_pin is not None:
        if not (8 <= len(args.set_pin) <= 12 and args.set_pin.isascii() and args.set_pin.isdigit()):
            parser.error("The PIN must be 8 to 12 digits")
        change_pin(args.set_pin)
        args.show_pin = True
    if args.allow_login is not None:
        state.save_settings({"call_tailscale_login": args.allow_login.strip()})
    if args.restrict_login:
        from jarvis_core import remote_access

        try:
            login, changed = remote_access.restrict_login()
        except RuntimeError as error:
            print(error, file=sys.stderr)
            return 1
        print(json.dumps({"tailscale_login": login, "changed": changed}))
        return 0
    if args.new_pin or args.show_pin or args.allow_login is not None:
        data = settings()
        print(json.dumps({"pin": data["call_pin"], "tailscale_login": data.get("call_tailscale_login", "")}))
        return 0
    import msvcrt
    import uvicorn

    state.ROOT.mkdir(parents=True, exist_ok=True)
    # Under pythonw.exe there is no console: give logging real streams.
    if sys.stdout is None or sys.stderr is None:
        log = open(state.ROOT / "voice-call.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
        sys.stdout = sys.stdout or log
        sys.stderr = sys.stderr or log
    if args.background:
        import getpass

        from jarvis_core import sessions as _sessions

        if _sessions.sessions_of(getpass.getuser()):  # this account is signed in: its sign-in copy serves the phone
            return 0
    with (state.ROOT / "voice-call.lock").open("a+b") as lock:
        # The sign-in copy waits for a power-on (background) copy to hand over; the background copy never waits.
        deadline = time.monotonic() + (0 if args.background else 120)
        while True:
            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    print(f"The {ASSISTANT_NAME} voice-call server is already running.", file=sys.stderr)
                    return 2
                time.sleep(2)
        state.audit("voice_call", "server_started", {"mode": "background" if args.background else "signed_in"})
        try:
            from jarvis_core import migrations

            result = migrations.run()  # backs up first, idempotent, never raises; the server starts whatever it says
            if result["status"] not in ("nothing-to-do",):
                state.audit("migrations", result["status"], {"applied": result.get("applied", []), "failed": result.get("failed")})
        except Exception as error:  # noqa: BLE001
            state.audit("migrations", "start_failed", {"error": str(error)[:200]})
        try:
            from jarvis_core import privacy_mode

            privacy_mode.recover()  # Iris stopped while Privacy Mode was on: screens back, PC locked
        except Exception as error:  # noqa: BLE001
            state.audit("privacy_mode", "recover_failed", {"error": str(error)[:200]})
        try:
            from jarvis_core import connect_clipboard

            connect_clipboard.start_watch()  # only if some device gets the PC's copies by itself (C7)
        except Exception as error:  # noqa: BLE001
            state.audit("connect_clipboard", "watch_failed", {"error": str(error)[:200]})
        try:
            from jarvis_core import livekit_server

            livekit_server.supervisor.start()  # Iris Live: does nothing unless the owner turned it on
        except Exception as error:  # noqa: BLE001
            state.audit("jarvis_live", "start_failed", {"error": str(error)[:200]})
        from jarvis_server import input_share

        input_share.bind_emergency_hotkey(None if args.background else emergency_hotkey_probe)
        settings()
        ensure_local_token()
        make_icons()
        full_speed()
        from jarvis_core import sessions

        sessions.SERVER = True  # act in whichever Windows account is on screen (helpers check in here)
        try:
            sessions.sync_app()
        except OSError as error:
            state.audit("session_helper", "sync_failed", {"error": str(error)[:200]})
        import jarvis_push

        jarvis_push.public_key()
        threading.Thread(target=metrics_loop, daemon=True, name="iris-metrics").start()
        threading.Thread(target=codex_loop, daemon=True, name="iris-codex").start()
        threading.Thread(target=claude_retry_loop, daemon=True, name="iris-claude-retry").start()
        threading.Thread(target=gpu_loop, daemon=True, name="iris-gpu").start()
        threading.Thread(target=preload_speech, daemon=True, name="iris-speech-preload").start()
        threading.Thread(target=jarvis_push.Watcher().run_forever, daemon=True, name="iris-push-watch").start()
        try:  # one-time Drive consent marker (jarvis_core/act_modes.py): existing installs keep working, new ones ask
            from jarvis_core import act_modes

            act_modes.migrate()
        except Exception as error:  # noqa: BLE001 - never keep the server from starting
            print(f"Acting-mode migration skipped: {error}", file=sys.stderr)
        try:  # Esc twice / touching the keyboard or mouse stops what Iris is doing on the screen (input_watch.py)
            from jarvis_core import input_watch

            ptt_runtime = None
            try:  # hold-to-talk (flag `ptt`, off by default): shares the guard's keyboard hook; never blocks start-up
                from jarvis_core import ptt_wiring

                ptt_runtime = ptt_wiring.start(
                    state.load_settings(), stt=transcribe_for_ptt, submit=submit_ptt_request,
                    busy=lambda: state.active_requests() > 0 or _turn_lock.locked(), input_watch_start=input_watch.start)
            except Exception as error:  # noqa: BLE001
                state.audit("ptt", "start_failed", {"error": str(error)[:200]})
            if ptt_runtime is None:
                input_watch.start()
        except Exception as error:  # noqa: BLE001 - a missing guard must not keep the server from starting
            print(f"Input guard not started: {error}", file=sys.stderr)
        server = uvicorn.Server(uvicorn.Config(build_app(manage_displays=True), host=HOST, port=PORT, log_level="warning",
                                               proxy_headers=False, server_header=False, log_config=None,
                                               timeout_graceful_shutdown=3))
        if args.background:
            threading.Thread(target=hand_over_at_sign_in, args=(server,), daemon=True, name="iris-handover").start()
        try:
            serve_with_lan(server)
        finally:
            if args.background:
                stop_owned_ollama()  # the sign-in copy takes over; otherwise the listener keeps serving (v2 3.6)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
