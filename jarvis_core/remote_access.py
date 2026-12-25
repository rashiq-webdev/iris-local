"""Phone access over the user's own Tailscale network: what is set up, and this PC's address for the phone's setup.

Read-only. Nothing here installs Tailscale, signs in or publishes the server: those stay explicit steps the user runs
(`scripts/remote-call.ps1 Install | Enable`), because they open this PC to the user's other devices. Jarvis ships no
tailnet of its own; every value comes from the user's Tailscale at the time of the check.
"""
import json
import os
import shutil
import subprocess
from . import state as settings_store
from .branding import ASSISTANT_NAME

SERVER = "http://127.0.0.1:8765"


def by_hand(action):
    """The full command for a step: from any folder, and also where Windows does not allow scripts (its default)."""
    script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "remote-call.ps1")
    return f'powershell -ExecutionPolicy Bypass -File "{script}" {action}'


STEPS = {
    "install": "Install Tailscale on this PC: " + by_hand("Install"),
    "sign_in": "Sign in to Tailscale on this PC (run: tailscale up), with the same account you use on your phone.",
    "certificates": "Turn on HTTPS certificates for your tailnet in the Tailscale admin console (DNS > HTTPS Certificates).",
    "serve": f"Let your phone reach {ASSISTANT_NAME} (your tailnet only, never the internet): " + by_hand("Enable"),
    "restrict": f"Let only your own Tailscale login reach {ASSISTANT_NAME} (now anyone on your tailnet can open the sign-in page): "
                + by_hand("AllowLogin -Login you@example.com"),
    "phone": f"On the phone: install Tailscale with the same account, then enter this address in {ASSISTANT_NAME}'s setup.",
}


def _tailscale():
    found = shutil.which("tailscale")
    if found:
        return found
    default = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Tailscale", "tailscale.exe")
    return default if os.path.isfile(default) else None


def _json(exe, *args):
    result = subprocess.run([exe, *args, "--json"], capture_output=True, text=True, encoding="utf-8", errors="replace",
                            timeout=8, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip()[:200] or "tailscale failed")
    return json.loads(result.stdout or "{}") or {}      # "null": older versions say that when nothing was ever published


def _login_of(status):
    """The login this PC is signed in with, from `tailscale status --json`; "" for a tagged device, which belongs to no user."""
    me = status.get("Self") or {}
    user = (status.get("User") or {}).get(str(me.get("UserID"))) or {}
    login = str(user.get("LoginName") or "").strip()
    return "" if me.get("Tags") or login == "tagged-devices" else login


def owner_login():
    """The Tailscale login this PC is signed in with, for "only my own login gets in". RuntimeError when it is not clear
    who that is (not signed in, or a tagged device): the caller must not publish then."""
    exe = _tailscale()
    if not exe:
        raise RuntimeError("Tailscale is not installed.")
    try:
        found = _json(exe, "status")
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        raise RuntimeError(f"Tailscale did not answer: {str(error)[:200]}") from None
    if found.get("BackendState") != "Running":
        raise RuntimeError("Tailscale is not signed in on this PC. Run: tailscale up")
    login = _login_of(found)
    if not login:
        raise RuntimeError("This PC's Tailscale has no user login (a tagged device).")
    return login


def restrict_login(follow_pc=False):
    """Before anything is published: only one Tailscale login may reach the sign-in page. (login, whether it was set now).
    RuntimeError when this PC's login is not clear. follow_pc: the owner just asked to let in "my own account", so a login
    saved for another account (this PC was signed in with that one before) is replaced by the one it uses now."""
    saved = settings_store.load_settings().get("call_tailscale_login") or ""
    if saved and not follow_pc:
        return saved, False
    try:
        login = owner_login()
    except RuntimeError:
        if saved:
            return saved, False     # a tagged PC whose owner chose the login by hand
        raise
    if login.casefold() == saved.casefold():
        return saved, False
    settings_store.save_settings({"call_tailscale_login": login})
    settings_store.audit("voice_call", "login_restricted", {"tailscale_login": login})
    return login, True


def serves_jarvis(serve, host):
    """True when `tailscale serve` sends https://<host>/ to this server."""
    handlers = ((serve or {}).get("Web") or {}).get(f"{host}:443", {}).get("Handlers") or {}
    return str((handlers.get("/") or {}).get("Proxy", "")).rstrip("/") == SERVER


def status():
    """{"installed", "running", "address", "certificates", "serving", "next": [step texts], "error"?, "other_login"?}.
    other_login: the only login that gets in is not the one this PC uses now, so the owner's phone is refused."""
    found = {"installed": False, "running": False, "address": "", "certificates": False, "serving": False}
    exe = _tailscale()
    if not exe:
        return {**found, "next": [STEPS["install"], STEPS["sign_in"], STEPS["certificates"], STEPS["serve"]]}
    found["installed"] = True
    try:
        state = _json(exe, "status")
        found["running"] = state.get("BackendState") == "Running"
        host = str((state.get("Self") or {}).get("DNSName") or "").rstrip(".").lower()
        found["certificates"] = bool(host) and host in [str(name).rstrip(".").lower()
                                                        for name in state.get("CertDomains") or []]
        if found["running"] and host:
            found["serving"] = serves_jarvis(_json(exe, "serve", "status"), host)
            if found["serving"]:
                found["address"] = f"https://{host}"
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError) as error:
        found["error"] = str(error)[:200]
    steps = []
    if not found["running"]:
        steps.append(STEPS["sign_in"])
    elif not found["certificates"]:
        steps.append(STEPS["certificates"])
    if not found["serving"]:
        steps.append(STEPS["serve"])
    if found["serving"]:
        allowed, mine = settings_store.load_settings().get("call_tailscale_login") or "", _login_of(state)
        if not allowed:
            steps.append(STEPS["restrict"])
        elif mine and mine.casefold() != allowed.casefold():
            found["other_login"] = allowed
        steps.append(STEPS["phone"])
    return {**found, "next": steps}
