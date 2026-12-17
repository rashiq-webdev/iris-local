"""Act on the Windows account the user is looking at, not only the one Jarvis runs in.

Jarvis's server runs in one Windows session (the account it is installed in). When the user switches to another
account, that session is disconnected: its screen is no longer shown and input sent there goes nowhere, so Jarvis
looked "locked"/offline. A small helper (session_agent.py) runs inside every signed-in account. The server asks
Windows which session is on the console, and when that isn't its own, it sends screen and desktop work to that
session's helper.

Approval is unchanged: the broker approves each call in the server first; the helper only runs calls the server
sends, for the tools listed in SESSION_TOOLS. The helper connects out to the server over 127.0.0.1 and signs every
request with its own account's secret; the server signs every reply and checks that the session a helper claims
really belongs to that account (Jarvis 2.0 milestone 2.2; before, one token readable by every account was used).
"""
import ctypes
import os
from pathlib import Path
import secrets
import shutil
import sys
import threading
import time
import uuid

from . import state
from .branding import ASSISTANT_NAME

SHARED = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "JarvisShared"
APP = SHARED / "app"
TOKENS = SHARED / "tokens"  # <account>.token, one secret per account (scripts/secure-shared.ps1)
PROJECT = Path(__file__).resolve().parents[1]

# Tools whose effect depends on which desktop is on screen.
SESSION_TOOLS = {
    # desktop: windows, apps, typing and clicking
    "list_windows", "active_window", "window_action", "minimize_all_windows", "list_installed_apps", "open_app",
    "open_path", "read_window", "type_text", "click_element", "press_shortcut", "scroll_window",
    "screen_elements", "screen_act",
    # things that open on, or act on, the visible desktop
    "open_website", "media_key", "open_windows_settings", "lock_computer",
    "whatsapp_phone_call", "whatsapp_pc_call", "join_meeting", "teams_call",
}
SCREEN = "screen"
POLL_SECONDS = 20
CALL_TIMEOUT = 60
AGENT_STALE = POLL_SECONDS + 15  # no poll for this long: the helper is gone

SERVER = False  # True only inside the voice-call server, which owns the helper registry

_cond = threading.Condition()
_agents = {}  # session id -> {"user", "seen", "locked", "queue": [commands]}
_results = {}  # command id -> {"ok", "value", "error"}
_issued = {}  # command id -> session it was sent to (only that session's helper may answer it)

WINDOWS = sys.platform == "win32"
if WINDOWS:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.WTSGetActiveConsoleSessionId.restype = ctypes.c_ulong
# Off Windows there is one session (id 0) and no multi-account helper: the Windows session functions below answer for it.
NO_SESSION = 0xFFFFFFFF


def own_session():
    if not WINDOWS:
        return 0
    session = ctypes.c_ulong()
    kernel32.ProcessIdToSessionId(os.getpid(), ctypes.byref(session))
    return session.value


def active_session():
    """The session on the physical console (what the screen shows), or None while switching."""
    if not WINDOWS:
        return 0
    session = kernel32.WTSGetActiveConsoleSessionId()
    return None if session == NO_SESSION else session


def session_user(session):
    """The Windows account signed in to a session ("" for the sign-in screen or an unknown session)."""
    if not WINDOWS:
        return ""
    wts = ctypes.windll.wtsapi32
    wts.WTSQuerySessionInformationW.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int,
                                                ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_ulong)]
    wts.WTSFreeMemory.argtypes = [ctypes.c_void_p]
    buffer, size = ctypes.c_void_p(), ctypes.c_ulong()
    if not wts.WTSQuerySessionInformationW(None, session, 5, ctypes.byref(buffer), ctypes.byref(size)):  # WTSUserName
        return ""
    try:
        return ctypes.wstring_at(buffer.value) if buffer.value else ""
    finally:
        wts.WTSFreeMemory(buffer)


def sessions_of(user):
    """Ids of the Windows sessions (signed in, on screen or in the background) belonging to `user`."""

    if not WINDOWS:
        return set()

    class SessionInfo(ctypes.Structure):
        _fields_ = [("SessionId", ctypes.c_ulong), ("WinStationName", ctypes.c_wchar_p), ("State", ctypes.c_int)]

    wts = ctypes.windll.wtsapi32
    wts.WTSEnumerateSessionsW.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
                                          ctypes.POINTER(ctypes.POINTER(SessionInfo)), ctypes.POINTER(ctypes.c_ulong)]
    wts.WTSFreeMemory.argtypes = [ctypes.c_void_p]
    array, count = ctypes.POINTER(SessionInfo)(), ctypes.c_ulong()
    if not wts.WTSEnumerateSessionsW(None, 0, 1, ctypes.byref(array), ctypes.byref(count)):
        return set()
    try:
        ids = [array[index].SessionId for index in range(count.value)]
    finally:
        wts.WTSFreeMemory(array)
    return {session for session in ids if session and session_user(session).casefold() == str(user).casefold()}


# ------------------------------------------------------------------ helper authentication (v2 2.2, finding H2) ---
# Each account has its own secret in tokens\<account>.token, readable only by that account and the Jarvis account
# (scripts/secure-shared.ps1). Helpers never send it: they sign each request (user, time, nonce, body) and the server
# signs each reply, so a process in another account can neither pose as a helper nor as the server.
SIGN_WINDOW = 60  # seconds a signed request stays valid
_seen_nonces = {}  # nonce -> time, against replays
_nonce_lock = threading.Lock()


def account_token(user):
    """The account's helper secret, or None when it can't be read (not set up, or not this account's)."""
    name = str(user or "").strip()
    if not name or any(char in name for char in '\\/:*?"<>|') or name in (".", ".."):
        return None
    try:
        value = (TOKENS / f"{name}.token").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return value or None


def _digest(body):
    import hashlib

    return hashlib.sha256(body or b"").hexdigest()


def sign(token, *parts):
    import hashlib
    import hmac

    return hmac.new(token.encode("utf-8"), "\n".join(str(part) for part in parts).encode("utf-8"),
                    hashlib.sha256).hexdigest()


def request_headers(user, token, body):
    """Headers for a helper -> server request (the helper side)."""
    stamp, nonce = str(int(time.time())), secrets.token_hex(12)
    return {"X-Jarvis-Helper-User": user, "X-Jarvis-Helper-Time": stamp, "X-Jarvis-Helper-Nonce": nonce,
            "X-Jarvis-Helper-Sig": sign(token, "helper", user, stamp, nonce, _digest(body))}


def verify_request(headers, body, now=None):
    """(user, token, nonce) when the request is signed by that account's helper, else None (the server side)."""
    import hmac

    now = time.time() if now is None else now
    user = headers.get("x-jarvis-helper-user", "")
    stamp, nonce, signature = (headers.get(f"x-jarvis-helper-{name}", "") for name in ("time", "nonce", "sig"))
    token = account_token(user)
    if not token or not nonce or len(nonce) > 64:
        return None
    try:
        if abs(now - int(stamp)) > SIGN_WINDOW:
            return None
    except ValueError:
        return None
    if not hmac.compare_digest(signature, sign(token, "helper", user, stamp, nonce, _digest(body))):
        return None
    with _nonce_lock:
        for old, seen in list(_seen_nonces.items()):
            if now - seen > 2 * SIGN_WINDOW:
                del _seen_nonces[old]
        if nonce in _seen_nonces:
            return None  # replayed
        _seen_nonces[nonce] = now
    return user, token, nonce


def reply_signature(token, nonce, body):
    """The server's signature on its reply to a helper request (the helper checks it before acting)."""
    return sign(token, "server", nonce, _digest(body))


def _agent(session):
    agent = _agents.get(session)
    if agent and time.monotonic() - agent["seen"] < AGENT_STALE:
        return agent
    return None


def remote_session():
    """The session to act in instead of our own, or None to act locally."""
    if not SERVER:
        return None
    active = active_session()
    if active is None or active == own_session():
        return None
    return active


def delegate(name):
    return name in SESSION_TOOLS | {SCREEN} and remote_session() is not None


def helper_sessions():
    """Sessions whose helper is connected right now."""
    with _cond:
        return [session for session in _agents if _agent(session) is not None]


def session_of_user(user):
    """The session whose connected helper runs as this Windows user, or None."""
    with _cond:
        for session in _agents:
            agent = _agent(session)
            if agent and agent["user"].casefold() == str(user).casefold():
                return session
    return None


def call(kind, payload, timeout=CALL_TIMEOUT, session=None):
    """Run one command in a helper (by default the on-screen session's) and return its value (RuntimeError if
    impossible)."""
    session = remote_session() if session is None else session
    if session is None:
        raise RuntimeError("No other account is on screen")
    command = {"id": uuid.uuid4().hex, "kind": kind, "payload": payload}
    with _cond:
        agent = _agent(session)
        if agent is None:
            raise RuntimeError(f"{ASSISTANT_NAME}'s helper isn't running in the Windows account that's on screen. In that "
                               "account, open 'Iris (shared)' from the desktop once (it also starts at sign-in).")
        agent["queue"].append(command)
        _issued[command["id"]] = session
        _cond.notify_all()
        deadline = time.monotonic() + timeout
        while command["id"] not in _results:
            left = deadline - time.monotonic()
            if left <= 0:
                if command in agent["queue"]:
                    agent["queue"].remove(command)
                _issued.pop(command["id"], None)  # a late answer is then ignored, not kept forever
                raise TimeoutError(f"The helper in {agent['user']}'s account didn't answer in time")
            _cond.wait(left)
        result = _results.pop(command["id"])
        _issued.pop(command["id"], None)
    if not result.get("ok"):
        raise RuntimeError(result.get("error") or "The helper couldn't do that")
    return result.get("value")


def assess(tool, args):
    """The tool's risk, judged in the session where it will run (it may inspect that desktop's windows)."""
    from .tooling import Assessment

    try:
        data = call("assess", {"tool": tool.name, "args": args}, timeout=20)
        return Assessment(data["risk"], data["summary"], data.get("grant"))
    except (RuntimeError, TimeoutError, KeyError, TypeError):
        return None  # judged locally instead; running it will report why the helper is unavailable


def run(tool, args):
    from . import act_modes

    # The helper may run in another Windows account with its own settings: carry the mode the broker decided.
    return call("run", {"tool": tool.name, "args": args, "act_mode": act_modes.current()}, timeout=max(CALL_TIMEOUT, tool.timeout + 10))


def remote_frame(max_side=1280, quality=60, only_if_changed=False):
    """The live view's frame from the session that owns the screen (b"" when nothing changed)."""
    import base64

    data = call("remote_frame", {"max_side": max_side, "quality": quality, "only_if_changed": only_if_changed})
    return base64.b64decode(data) if data else b""


def remote_input(payload):
    return call("remote_input", payload)


def screen_bytes(kind="jpeg", max_side=1600, quality=82):
    import base64

    return base64.b64decode(call(SCREEN, {"kind": kind, "max_side": max_side, "quality": quality}))


# ------------------------------------------------------------------ server side of the helper protocol ----------

def poll(session, user, locked, timeout=POLL_SECONDS):
    """A helper checks in; returns its next command, or None after `timeout` seconds."""
    with _cond:
        agent = _agents.setdefault(session, {"user": user, "seen": 0.0, "locked": None, "queue": []})
        if not agent["seen"] or time.monotonic() - agent["seen"] > AGENT_STALE:
            state.audit("session_helper", "connected", {"session": session, "user": user})
        agent.update(user=user, locked=locked, seen=time.monotonic())
        deadline = time.monotonic() + timeout
        while not agent["queue"]:
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            _cond.wait(left)
            agent["seen"] = time.monotonic()
        return agent["queue"].pop(0)


def deliver(command_id, ok, value=None, error=None, user=None):
    """A helper's answer. Accepted only for a command sent to that helper's session (False otherwise)."""
    with _cond:
        session = _issued.get(command_id)
        agent = _agents.get(session) if session is not None else None
        if agent is None or (user is not None and agent["user"].casefold() != str(user).casefold()):
            return False
        _results[command_id] = {"ok": bool(ok), "value": value, "error": error}
        _cond.notify_all()
        return True


def view():
    """For the HUD: which account is on screen and whether Jarvis can act there."""
    remote = remote_session()
    if remote is None:
        return {"remote": False}
    with _cond:
        agent = _agent(remote)
        if agent is None and not session_user(remote):
            # Nobody signed in on screen (the sign-in screen after power-on): treat it as locked, so the phone offers
            # its Switch/sign-in buttons. (Jarvis then runs in the background; see voice_call_server --background.)
            return {"remote": True, "session": remote, "helper": False, "user": None, "locked": True,
                    "signin": True}
        return {"remote": True, "session": remote, "helper": agent is not None,
                "user": agent["user"] if agent else None, "locked": agent["locked"] if agent else None}


# ------------------------------------------------------------------ shared copy of the code for the helper -------

def multi_account_ready():
    """The other-account helper is set up on this PC (its shared Python exists: scripts/desktop-shortcut.ps1 -Shared
    and secure-shared.ps1). A fresh install isn't, and then nothing is written to %ProgramData%."""
    return (SHARED / "python" / "pythonw.exe").is_file()


def sync_app():
    """Copy Jarvis's Python code to %ProgramData%\\JarvisShared\\app, where every account's helper can read it.
    Only where the other-account helper is set up (multi_account_ready); returns how many files were copied."""
    if not multi_account_ready():
        return 0
    sources = [*PROJECT.glob("*.py"), *PROJECT.glob("jarvis_core/*.py"), *PROJECT.glob("skills/*/scripts/*.py")]
    copied = 0
    for source in sources:
        target = APP / source.relative_to(PROJECT)
        if target.exists() and target.stat().st_size == source.stat().st_size \
                and target.stat().st_mtime >= source.stat().st_mtime:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        copied += 1
    return copied
