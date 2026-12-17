"""Jarvis's helper for one Windows account: does screen and desktop work in the session it runs in.

Started at sign-in for every account (and by the "Jarvis (shared)" launcher). It connects out to the Jarvis
server on 127.0.0.1 and waits for work; it never listens on a port. It only runs the desktop tools in
jarvis_core.sessions.SESSION_TOOLS, and only calls the server sends (which the server's broker already approved).

Run from %ProgramData%\\JarvisShared with its own Python, so accounts that can't read the main install can use it:
    pythonw.exe session_agent.py [--open-hud]
"""
import argparse
import base64
import ctypes
import getpass
import json
from pathlib import Path
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent))

from jarvis_core import sessions  # noqa: E402
from jarvis_core.branding import ASSISTANT_NAME  # noqa: E402

SERVER = "http://127.0.0.1:8765"
HUD_URL = SERVER + "/"
MUTEX_NAME = "Local\\JarvisSessionHelper"  # Local\ = one per Windows session
EDGE = [Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe")]
# This account's own log folder (only it and the Jarvis account may write there; scripts/secure-shared.ps1), so
# problems in any account can be diagnosed from the main one.
LOG = sessions.SHARED / "logs" / getpass.getuser() / "helper.log"


def log(message):
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as handle:
            handle.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n")
    except OSError:
        pass


def already_running():
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    already_running.handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)  # kept open for the process lifetime
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


def open_hud():
    edge = next((path for path in EDGE if path.exists()), None)
    command = [str(edge), f"--app={HUD_URL}"] if edge else ["cmd", "/c", "start", "", HUD_URL]
    subprocess.Popen(command, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class Tools:
    """The session tools, loaded once from the shared copy of Jarvis's code."""

    def __init__(self):
        from jarvis_core import tools_calls, tools_desktop, tools_misc, tools_system

        everything = [*tools_misc.tools(None), *tools_system.TOOLS, *tools_desktop.TOOLS, *tools_calls.TOOLS]
        self.by_name = {tool.name: tool for tool in everything if tool.name in sessions.SESSION_TOOLS}

    def handle(self, kind, payload):
        if kind == sessions.SCREEN:
            from jarvis_core import tools_misc

            image = tools_misc.grab_screen()
            data = tools_misc._encode(image, int(payload.get("max_side", 1600)), payload.get("kind", "jpeg"),
                                      int(payload.get("quality", 82)))
            return base64.b64encode(data).decode("ascii")
        if kind == "remote_frame":  # the phone's live view of this account's screen (pointer drawn, unchanged = None)
            from jarvis_core import remote_screen

            data = remote_screen.frame(int(payload.get("max_side", 1280)), int(payload.get("quality", 60)),
                                       bool(payload.get("only_if_changed")))
            return base64.b64encode(data).decode("ascii") if data else ""
        if kind == "remote_input":  # a tap, scroll or typing from the phone's live view, on this account's screen
            from jarvis_core import remote_screen

            return remote_screen.do_input(payload.get("action", ""), payload.get("x"), payload.get("y"),
                                          payload.get("text", ""), payload.get("key", ""), payload.get("amount", 0),
                                          payload.get("dx", 0.0), payload.get("dy", 0.0))
        if kind == "codex_send":  # the user's message (sent from the phone page) for one of this account's sessions
            from jarvis_core import codex_status

            return codex_status.send(payload.get("thread"), payload.get("message"))
        if kind == "codex_hook":  # add the phone-approval hook to this account's Codex settings
            from jarvis_core import codex_status

            return codex_status.install_approval_hook()
        if kind == "codex":  # this account's Codex sessions (read-only summaries)
            from jarvis_core import codex_status

            return codex_status.sessions()
        if kind == "ping":
            return {"user": getpass.getuser()}
        tool = self.by_name.get(payload.get("tool"))
        if tool is None:
            raise ValueError(f"Not a session tool: {payload.get('tool')}")
        args = payload.get("args") or {}
        if kind == "assess":
            result = tool.assess(args)
            return {"risk": result.risk, "summary": result.summary, "grant": result.grant}
        if kind == "run":
            from jarvis_core import act_modes

            # The server's decision; an older server sends none, which keeps today's behaviour (Drive).
            with act_modes.scope(payload.get("act_mode") or "drive"):
                return tool.handler(**args)
        raise ValueError(f"Unknown command: {kind}")


class NotTheServer(Exception):
    """A reply without the server's signature: something else is listening on Jarvis's port."""


def post(path, body, token, timeout):
    """Signed request to the Jarvis server; the reply is used only if the server signed it (v2 2.2, finding H2)."""
    user = getpass.getuser()
    data = json.dumps(body, default=str).encode("utf-8")
    headers = {"Content-Type": "application/json", **sessions.request_headers(user, token, data)}
    request = urllib.request.Request(SERVER + path, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        reply = response.read() or b"{}"
        signature = response.headers.get("X-Jarvis-Server-Sig", "")
    import hmac

    expected = sessions.reply_signature(token, headers["X-Jarvis-Helper-Nonce"], reply)
    if not hmac.compare_digest(signature, expected):
        raise NotTheServer(f"reply not signed by the {ASSISTANT_NAME} server")
    return json.loads(reply)


def is_locked():
    from jarvis_core.tools_system import is_locked as locked

    try:
        return bool(locked())
    except OSError:
        return None


def install_startup():
    """Start this helper whenever the current account signs in (its own Startup folder; no admin needed)."""
    import os

    import win32com.client

    folder = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
    (folder / "Jarvis helper.lnk").unlink(missing_ok=True)   # the name before the 2026-12 rename
    link = win32com.client.Dispatch("WScript.Shell").CreateShortcut(str(folder / "Iris helper.lnk"))
    link.TargetPath = str(Path(sys.executable).with_name("pythonw.exe"))
    link.Arguments = f'"{Path(__file__).resolve()}"'
    link.WorkingDirectory = str(Path(__file__).resolve().parent)
    link.Description = f"Lets {ASSISTANT_NAME} see and control this account's screen when it is in front"
    link.Save()
    log(f"startup entry created in {folder}")


APP_DIR = Path(__file__).resolve().parent


def code_version():
    """Newest modification time of the helper's code: changes whenever the server syncs new code."""
    newest = 0.0
    for path in [*APP_DIR.glob("*.py"), *APP_DIR.glob("jarvis_core/*.py")]:
        try:
            newest = max(newest, path.stat().st_mtime)
        except OSError:
            pass
    return newest


def restart(reason):
    """Start a fresh copy of this helper and exit (the running one keeps the code it started with)."""
    log(f"restarting: {reason}")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    if getattr(already_running, "handle", None):
        kernel32.CloseHandle(already_running.handle)  # let the new copy take the one-per-session lock
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    subprocess.Popen([str(pythonw if pythonw.exists() else sys.executable), str(Path(__file__).resolve())],
                     cwd=str(APP_DIR), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    raise SystemExit(0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--open-hud", action="store_true", help=f"Also open the {ASSISTANT_NAME} HUD in an app window.")
    parser.add_argument("--install", action="store_true", help="Also start this helper at every sign-in.")
    args = parser.parse_args()
    log(f"start {sys.argv[1:]} as {getpass.getuser()} in session {sessions.own_session()}")
    if args.install:
        try:
            install_startup()
        except Exception:  # noqa: BLE001 - the helper still runs now even if the startup entry fails
            log(f"startup entry failed: {traceback.format_exc(limit=5)}")
    if args.open_hud:
        open_hud()
    if already_running():
        return 0
    session, user = sessions.own_session(), getpass.getuser()
    log(f"helper started in session {session} for {user}")
    tools, token, backoff = None, None, 2
    loaded = code_version()
    while True:
        if code_version() != loaded:  # Jarvis copied new code here: restart so the new code is used
            restart(f"new {ASSISTANT_NAME} code")
        try:
            token = token or sessions.account_token(user)
            if not token:
                raise OSError(f"no helper secret for {user} yet (run scripts/secure-shared.ps1 as administrator)")
            command = post("/helper/poll", {"session": session, "user": user, "locked": is_locked()}, token,
                           timeout=sessions.POLL_SECONDS + 15).get("command")
            backoff = 2
            if not command:
                continue
            if command.get("kind") == "restart":
                post("/helper/result", {"id": command["id"], "ok": True, "value": "restarting"}, token, timeout=30)
                restart(f"asked by the {ASSISTANT_NAME} server")
            try:
                tools = tools or Tools()
                value = tools.handle(command["kind"], command.get("payload") or {})
                # A tool's own {"ok": False, ...} result is passed back as-is, like a local result would be.
                reply = {"id": command["id"], "ok": True, "value": value}
            except Exception as error:  # noqa: BLE001 - report every failure back to the server
                log(f"command {command.get('kind')} failed: {traceback.format_exc(limit=3)}")
                reply = {"id": command["id"], "ok": False, "error": f"{type(error).__name__}: {error}"}
            post("/helper/result", reply, token, timeout=30)
        except urllib.error.HTTPError as error:
            if error.code == 403:
                token = None  # the server made a new token: read it again
            time.sleep(backoff)
            backoff = min(backoff * 2, 30)
        except (OSError, ValueError) as error:  # server not running yet, restarting, or token missing
            if backoff >= 30:
                log(f"waiting for the {ASSISTANT_NAME} server: {error}")
            time.sleep(backoff)
            backoff = min(backoff * 2, 30)
        except Exception:  # noqa: BLE001 - never die: log it and keep trying
            log(f"unexpected error: {traceback.format_exc(limit=5)}")
            time.sleep(backoff)
            backoff = min(backoff * 2, 30)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except BaseException:  # noqa: BLE001 - pythonw has no console: leave a trace
        log(f"helper stopped: {traceback.format_exc(limit=8)}")
        raise
