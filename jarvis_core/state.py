"""Runtime state shared by every Jarvis entry point.

Everything lives under %LOCALAPPDATA%/OpenJarvisLocal, outside the source tree.
Only trusted user interfaces (dashboard, terminal, settings CLI) write the
settings file; no model-facing tool can change mode, roots or grants.
"""
from .data_root import data_root
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time

ROOT = data_root()
SETTINGS = ROOT / "settings.json"
AUDIT = ROOT / "audit.jsonl"
IST = timezone(timedelta(hours=5, minutes=30), "IST")
MODES = ("safe", "assistant", "advanced")
# Consequential tools a user may pre-approve. Calls, messages, shell, deletion,
# power actions and installs are deliberately absent and always ask.
GRANTABLE = ("file_write_overwrite", "android_input", "desktop_click_sensitive", "desktop_input", "screen_capture",
             "dev_execute", "android_files", "connect_send", "connect_ring", "connect_media", "drive_mode")
DEFAULTS = {
    "mode": "assistant",
    "approved_roots": [],
    "grants": [],
    "emergency_hotkey": "ctrl+alt+shift+j",
    # Esc twice, or touching the keyboard or mouse while Iris is acting on the screen, stops the running request.
    "input_guard": True,
    # PC hold-to-talk (jarvis_core/ptt.py, docs/voice/HOLD_TO_TALK.md). Experimental; off by default. ptt_hotkey is the
    # chord (default Ctrl+Space, see the doc for the IME conflict); ptt_early_stt starts transcribing in a 250 ms pause
    # (only with speech-to-text that stays on this PC).
    "ptt": False,
    "ptt_hotkey": "ctrl+space",
    "ptt_early_stt": False,
    # Dry run for every request: Iris checks and plans as usual but does nothing and asks nobody ("would do X").
    # Say "dry run: <request>" to do it for one request only.
    "dry_run": False,
    # Per-application notes the user asked Iris to keep (jarvis_core/app_notes.py); the notes for the app in front
    # join local desktop/screen plans. Off by default.
    "app_memory": False,
    # Memory and context intelligence (jarvis_core/memory_v2.py, jarvis_core/agent/context.py): a token-budgeted prompt
    # context with a rolling summary, scoped (user / project / app) memory with offline retrieval, and the memory
    # inspection routes. Off: the prompt context is built exactly as before.
    "memory_v2": False,
    # Fast local decision model for risk (an extra signal that can only raise a call to "ask") and step-done
    # (jarvis_core/decision.py). Off: offline rules only. Experimental.
    "decision_model": False,
    "decision_model_name": "",
    # Run planner output line by line while the model is still writing (jarvis_core/stream_actions.py). Experimental.
    "stream_actions": False,
    # The autonomous agent loop for complex multi-step requests (jarvis_core/agent/loop.py, docs/intelligence/AGENT_EVENTS.md).
    # Off: requests run exactly as before. On: only "complex" requests, and only once the loop has been wired.
    "agent_loop": False,
    # Hybrid tool selection (jarvis_core/tool_index.py): the keyword groups stay the first layer and a local capability
    # index (English, Tamil, Tanglish) adds tools the keywords missed. Off: tool selection is exactly the keyword router.
    "tool_index": False,
    # Let a model break ties when neither layer is sure (needs tool_index on and an injected picker; none is wired by
    # default, so this does nothing yet). Off.
    "tool_select_model": False,
    # Brain roles (jarvis_core/agent/orchestrator.py, docs/intelligence/BRAIN_ROLES.md): fast, chat, deep, coder, vision
    # and verifier models chosen for this PC's memory. Off: model choice works exactly as before. brain_external is ""
    # (off) or "claude_code"/"codex", used for coding tasks only with consent on record and nothing private in the request.
    "brain_roles": False,
    "brain_external": "",
    "brain_external_consent": {},
    "brain_kv_cache_type": "f16",
    # Iris as an MCP server for Claude Code and Codex (jarvis_core/mcp_server.py, docs/connect/MCP_SERVER.md). Off: the
    # server refuses to start. On: read-only tools run; action tools only plan ("would do X") unless
    # mcp_server_live_actions is also on, and nothing that needs approval ever runs (an MCP client cannot approve).
    "mcp_server": False,
    "mcp_server_live_actions": False,
    # Guide mode: Iris shows where to look (ring, arrow, highlight) and never acts; every acting tool is refused.
    "guide_mode": False,
    # The acting mode (jarvis_core/act_modes.py, docs/product/ACT_MODES.md): drive (real mouse and keyboard, today's
    # behaviour), background (UI Automation patterns only, pointer and focus untouched), guide, dry_run. The legacy
    # dry_run and guide_mode settings above still work; the strictest of the three wins.
    "act_mode": "drive",
    # "" = not migrated yet (Drive needs no grant); "required" once act_modes.migrate() ran: Drive then needs the
    # standing grant drive_mode (existing installs get it automatically, new installs ask).
    "drive_consent": "",
    # The floating overlay window (companion dot and guide drawings) in the desktop app. Experimental; off by default.
    "overlay_companion": False,
    # Confirmation pill (jarvis_core/confirm_pill.py, docs/product/ACT_MODES.md): on the Iris desktop app of this PC, an
    # approval shows as a small non-modal pill with a countdown (Now / Cancel) instead of the modal box. Experimental; off.
    # Running out of time denies (consequential and advanced); only a routine action goes ahead. 3 to 15 seconds.
    "confirm_pill": False,
    "confirm_pill_seconds": 5,
    "performance_profile": "balanced",
    "speech_rate": 0,
    # Strict local-only mode (docs/intelligence/LOCAL_ONLY.md): nothing goes to a cloud AI or speech service. Off by default.
    "local_only_mode": False,
    # Keep every chat exchange on this PC so it can be read and continued later (jarvis_core/chat_sessions.py).
    "chat_history": True,
    # The optional Jarvis Companion (floating assistant on the phone; docs/companion/EVENT_SYSTEM.md). Off: nothing is
    # recorded and the event routes answer enabled:false. Private events (reminder text) keep their text off the feed
    # unless the owner turns companion_private_bodies on.
    "companion_enabled": False,
    "companion_private_bodies": False,
    "cloud_brain": False,  # optional Groq brain; off unless the user turns it on
    "cloud_model": "openai/gpt-oss-120b",
    "cloud_provider": "groq",  # groq | claude (Claude Haiku 5.5) | an OpenAI-compatible provider added by key (cloud_compat.py)
    "cloud_models": {},  # provider -> the model chosen for it (OpenAI-compatible providers added by key)
    "custom_endpoint": {},  # {"base_url", "model", "tools"}: the user's own https OpenAI-compatible endpoint (its key is in Credential Manager)
    "claude_base_url": "",  # empty = api.anthropic.com; or a local Anthropic-compatible proxy
    "claude_model": "claude-haiku-5-5",
    # The local brain: "ollama" (default) or "llamacpp" (a llama.cpp server on this PC, v2 5.3).
    "local_provider": "ollama",
    "llamacpp_url": "",
    "llamacpp_model": "",
    # The optional deep brain (launch brief B1): "off" (default) or "colibri" (a Colibri server on this PC, for
    # large Mixture-of-Experts models). Off until benchmarked on the PC; never a fallback for anything.
    "deep_brain": "off",
    "colibri_url": "http://127.0.0.1:11437",
    # Jarvis Live (self-hosted LiveKit voice calls, proof of concept): off until the owner turns it on.
    "jarvis_live": False,
    "colibri_model": "",
    "colibri_dir": "",
    "colibri_model_dir": "",
    "colibri_vram_gb": 5,
    "tamil_voice": "local",
    "english_voice": "local",
    "voice_lock": False,
    # "safe": only requests with no personal data go to the cloud brain (privacy guard). "all": the cloud brain handles
    # everything, files/screen/desktop included (the user's choice, 2026-11-24).
    "cloud_scope": "safe",
    # The user's consent to "all" (v2 2.11): {"scope", "provider", "since"}; only conversation from "since" goes to the
    # cloud. Empty = no consent recorded.
    "cloud_consent": {},
    # Add Jarvis's phone-approval hook to Codex's own settings (~/.codex/hooks.json): only when the user turns it on
    # (public launch: Jarvis writes nothing outside its own folder unasked). An already added hook keeps working.
    "codex_approval_hook": False,
    "wake_word": False,  # call page: answer only sentences that start with "Hey Iris" (the Android app always does)
    "voice_claude_model": "",
    # Keep recent accepted voice turns (audio + transcript) on this PC to tune recognition. Off by default (v2 M12):
    # it records speech; turn on with `iris-settings voice-debug on`.
    "voice_debug": False,
    # Brain profiles (jarvis_core/brain_profiles.py): the user's changes per profile, and which one is active.
    "brain_profiles": {},
    "active_brain_profile": "auto",
    # Remote-desktop video worker (docs/performance/NATIVE_ARCHITECTURE.md): "python" (default), "rust" (the native
    # worker when its exe exists, else Python) or "auto" (native only after the owner accepted it below).
    # A browser signed in with the call PIN from another device (not this PC, no paired device): what it may do
    # (permissions.REMOTE_WEB_CHOICES), and whether that sign-in works at all. Changed only from this PC.
    "remote_web_grants": ["assistant"],
    "remote_pin_sign_in": True,
    "secure_screen_control": False,  # tap and type on the lock screen from an enrolled phone (needs the view switch too)
    "secure_screen_view": False,  # see the lock screen / Windows prompts on a paired device (view only; owner's opt-in)
    "video_engine": "python",
    "video_engine_native_accepted": False,  # the owner's acceptance flag: "auto" stays on Python until it is true
    # PC-sound worker (docs/performance/AUDIO_ENGINE.md): same values and rules as video_engine; the microphone and Talk through
    # PC always use the Python workers.
    "audio_engine": "python",
    "audio_engine_native_accepted": False,
    # Jarvis Companion (the optional floating assistant on a paired phone): off until the owner turns it on at this PC.
    "companion_enabled": False,
    # Experimental Linux desktop backends (jarvis_core/desktop_platform/, docs/linux/PLATFORM_LAYER.md). Off: they refuse with a clear
    # message. On: still refuse until a real X11/Wayland backend exists.
    "linux_capture": False,
    "linux_input": False,
    "linux_a11y": False,
    "macos_clipboard": False,  # a paired phone may read and write this Mac's clipboard (macos_system.py); not tried on a real Mac
    "linux_wayland": False,  # with linux_capture / linux_input: use the xdg-desktop-portal paths on a Wayland session
    # Model-facing screen frames and pixel-grounded clicks (jarvis_core/frame_stream.py, tools_screen_stream.py,
    # docs/intelligence/SCREEN_STREAM.md). Experimental; off. screen_stream adds screen_look (local vision, asks);
    # visual_grounding (also needs screen_stream) adds screen_point_click (always asks). Private mode: set
    # screen_stream_private_app to a program name (for example "chrome.exe") and only that app's window is ever shown.
    "screen_stream": False,
    "visual_grounding": False,
    "screen_stream_private_app": "",
    "screen_stream_fps": 2.0,
    "screen_stream_max_minutes": 10.0,
    "screen_stream_background": False,
}
_lock = threading.Lock()


def paused():
    return (ROOT / "paused").exists()


def pause():
    ROOT.mkdir(parents=True, exist_ok=True)
    (ROOT / "paused").touch()


def resume():
    (ROOT / "paused").unlink(missing_ok=True)


# Stopping one request (the phone card's Stop / ✕): unlike pause, Jarvis keeps listening after it. Each request has
# its own CancelToken (v2 2.9; before, one process-wide flag stopped whatever ran and was cleared by the next turn).
# The token travels explicitly (assistant.run_request -> Broker), and each thread that works for a request marks
# itself with it (bind_request), so tools on worker threads can check their own request.
class CancelToken:
    def __init__(self, channel=""):
        self.channel = channel
        self.desktop_pc = False  # True: typed in the Iris desktop app on this PC (the only origin a confirmation pill serves)
        self._event = threading.Event()

    def cancel(self):
        self._event.set()

    @property
    def cancelled(self):
        return self._event.is_set()


_requests = set()
_requests_lock = threading.Lock()
_thread = threading.local()


def start_request(channel=""):
    """A new request's token, registered so Stop can reach it."""
    token = CancelToken(channel)
    with _requests_lock:
        _requests.add(token)
    return token


def finish_request(token):
    with _requests_lock:
        _requests.discard(token)


def bind_request(token):
    """This thread now works for that request (None: for no request)."""
    _thread.request = token


def current_request():
    return getattr(_thread, "request", None)


def active_requests():
    """How many requests are running right now."""
    with _requests_lock:
        return len(_requests)


def cancel_requests(channel=None):
    """Stop the running requests (of one channel, or all). Returns how many were stopped."""
    with _requests_lock:
        chosen = [token for token in _requests if channel is None or token.channel == channel]
    for token in chosen:
        token.cancel()
    return len(chosen)


def turn_cancelled():
    """Whether the request this thread works for was stopped."""
    token = current_request()
    return bool(token and token.cancelled)


def microphone_muted():
    return (ROOT / "microphone-muted").exists()


def atomic_write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp") as stream:
        stream.write(text)
        staged = Path(stream.name)
    try:
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def load_settings():
    from . import storage  # SQLite since v2 3.2 (settings.json is only a mirror now)

    data = storage.read_settings()
    settings = {**DEFAULTS, **(data if isinstance(data, dict) else {})}
    if settings["mode"] not in MODES:
        settings["mode"] = "safe"
    settings["grants"] = [item for item in settings.get("grants", []) if item in GRANTABLE]
    if settings.get("act_mode") not in ("drive", "background", "guide", "dry_run"):
        settings["act_mode"] = "drive"
    settings["approved_roots"] = [str(item) for item in settings.get("approved_roots", []) if isinstance(item, str)]
    return settings


def save_settings(settings):
    """Change only the given settings: a change made meanwhile by another process to other settings is kept (v2 3.2;
    the JSON file used to be read, changed and written back whole, losing one of two concurrent changes)."""
    from . import storage

    storage.write_settings(settings)
    audit("settings", "changed", {key: "***" if "pin" in key else settings[key] for key in settings})
    return load_settings()


def set_mode(mode):
    if mode not in MODES:
        raise ValueError(f"Mode must be one of {', '.join(MODES)}")
    return save_settings({"mode": mode})


_PHONE = re.compile(r"\+?\d[\d ()-]{7,}\d")
# Audit redaction (v2 M2). Values under these keys are what the user typed, ran or wrote: logged as length plus a
# short fingerprint (enough to correlate entries, not to read them).
CONTENT_KEYS = {"command", "text", "content", "message", "body", "task", "prompt", "script", "code", "summary",
                "reply", "heard", "data", "value", "note", "instructions", "args_text"}
# Values under these keys are logged as <redacted> only: low-entropy secrets (a PIN) must not even be fingerprinted.
SECRET_KEYS = re.compile(r"^(pin|password|passwd|passphrase|token|secret|api_?key|auth|authorization|cookie|"
                         r"credential|.*_(token|secret|password|pin))$", re.I)
# Known key formats anywhere in a string: GitHub, OpenAI/Anthropic, AWS, Slack, JWT, Google, bearer tokens.
SECRET_VALUE = re.compile(r"(gh[pousr]_\w{20,}|sk-[A-Za-z0-9_-]{16,}|AKIA[A-Z0-9]{16}|xox[baprs]-[\w-]{10,}|"
                          r"eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,}|AIza[\w-]{30,}|(?i:bearer)\s+[\w.~+/=-]{16,})")


def redact(value, key=""):
    """A copy of audit details with typed/run/written content and secrets removed."""
    if isinstance(value, dict):
        return {name: redact(item, str(name)) for name, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item, key) for item in value]
    if key and SECRET_KEYS.match(key):
        return "<redacted>"
    if isinstance(value, str):
        if key.casefold() in CONTENT_KEYS:
            digest = hashlib.sha256(value.encode("utf-8", "replace")).hexdigest()[:8]
            return f"<redacted {len(value)} chars #{digest}>"
        return SECRET_VALUE.sub("<secret redacted>", value)
    return value


def mask(value):
    value = redact(value) if not isinstance(value, str) else SECRET_VALUE.sub("<secret redacted>", value)
    text = json.dumps(value, ensure_ascii=True, default=str) if not isinstance(value, str) else value
    return _PHONE.sub(lambda match: "***" + re.sub(r"\D", "", match.group())[-4:], text)[:2000]


_quiet = threading.local()


@contextmanager
def audit_quiet():
    """While active on this thread, audit() keeps only kind and outcome (an empty details dict). The AI Security Lab
    uses it so text a model proposed (recipients, messages, paths) never reaches the real audit log."""
    depth = getattr(_quiet, "depth", 0)
    _quiet.depth = depth + 1
    try:
        yield
    finally:
        _quiet.depth = depth


def audit_best_effort(kind, outcome, details=None):
    """audit() for error handlers and supervisors: a full disk or a locked log must never end the loop that is
    reporting the error (2026-12-18: a full disk killed the VPN supervisor and two other loops for good)."""
    try:
        audit(kind, outcome, details)
    except Exception:  # noqa: BLE001
        pass


def audit(kind, outcome, details=None):
    ROOT.mkdir(parents=True, exist_ok=True)
    if getattr(_quiet, "depth", 0):
        details = {}
    entry = {"time": datetime.now(IST).isoformat(timespec="seconds"), "kind": kind,
             "outcome": outcome, "details": mask(details or {})}
    with _lock:
        if AUDIT.exists() and AUDIT.stat().st_size > 1_000_000:
            AUDIT.replace(AUDIT.with_suffix(".1.jsonl"))
        with AUDIT.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(entry, ensure_ascii=True) + "\n")
    try:  # the Companion's security / pairing / link events come from these entries (no-op while it is off)
        from . import companion_sources

        companion_sources.on_audit(kind, outcome, details)
    except Exception:  # noqa: BLE001 - never break the audit
        pass


AUDIT_CAP = 20  # entries a minute for one repeated refusal
_capped = {}  # (kind, outcome, why) -> [window start, entries in it, left out]


def audit_capped(kind, outcome, details=None):
    """audit() for refusals anyone on the network can cause as fast as they like: at most AUDIT_CAP entries a minute for
    the same kind, outcome and reason, so a flood can't push older entries out of the log. The next entry after a busy
    minute says how many were left out."""
    details = dict(details or {})
    now, key = time.monotonic(), (kind, outcome, str(details.get("why") or details.get("reason") or "")[:80])
    with _lock:
        if len(_capped) > 500:
            _capped.clear()
        window = _capped.setdefault(key, [now, 0, 0])
        if now - window[0] > 60:
            if window[2]:
                details["left_out"] = window[2]
            window[:] = [now, 0, 0]
        window[1] += 1
        if window[1] > AUDIT_CAP:
            window[2] += 1
            return
    audit(kind, outcome, details)


def recent_audit(limit=50):
    try:
        lines = AUDIT.read_text(encoding="utf-8").splitlines()[-limit:]
    except FileNotFoundError:
        return []
    return [json.loads(line) for line in lines if line.strip()]
