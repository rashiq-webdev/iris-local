"""Phone access over the user's own Tailscale network: what is set up, and this PC's address for the phone's setup.

Read-only. Nothing here installs Tailscale, signs in or publishes the server: those stay explicit steps the user runs
(`scripts/remote-call.ps1 Install | Enable`), because they open this PC to the user's other devices. Jarvis ships no
tailnet of its own; every value comes from the user's Tailscale at the time of the check.
"""
import json
import os
import shutil
import subprocess
import sys
from . import state as settings_store
from .branding import ASSISTANT_NAME

SERVER = "http://127.0.0.1:8765"
LINUX = sys.platform.startswith("linux")


def by_hand(action):
    """The full command for a step: from any folder, and also where Windows does not allow scripts (its default)."""
    scripts = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
    if LINUX:       # iris.py pair lets in only the owner's login, then names the sudo command that is still missing
        return "https://tailscale.com/download/linux" if action == "Install" else f'"{scripts}/linux/iris.py" pair'
    if sys.platform == "darwin":
        server = os.path.join(os.path.dirname(scripts), "voice_call_server.py")
        command = f'"{sys.executable}" "{server}"'
        if action == "Install":
            return "https://tailscale.com/download/mac"
        if action == "Enable":      # like remote-call.ps1: only the owner's login may reach the page, before it is published
            return f"{command} --restrict-login && tailscale serve --bg --https=443 {SERVER}"
        return f'{command} --allow-login {action.partition(" -Login ")[2]}'
    script = os.path.join(scripts, "remote-call.ps1")
    return f'powershell -ExecutionPolicy Bypass -File "{script}" {action}'


TAILSCALE_UP = "sudo tailscale up" if LINUX else "tailscale up"
STEPS = {
    "install": "Install Tailscale on this PC: " + by_hand("Install"),
    "sign_in": f"Sign in to Tailscale on this PC (run: {TAILSCALE_UP}), with the same account you use on your phone.",
    "certificates": "Turn on HTTPS certificates for your tailnet in the Tailscale admin console (DNS > HTTPS Certificates).",
    "serve": f"Let your phone reach {ASSISTANT_NAME} (your tailnet only, never the internet): " + by_hand("Enable"),
    "restrict": f"Let only your own Tailscale login reach {ASSISTANT_NAME} (now anyone on your tailnet can open the sign-in page): "
                + by_hand("AllowLogin -Login you@example.com"),
    "phone": f"On the phone: install Tailscale with the same account, then enter this address in {ASSISTANT_NAME}'s setup.",
}


def _tailscale():
    if sys.platform == "darwin":
        from . import macos_system

        return macos_system.tailscale()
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
        raise RuntimeError(f"Tailscale is not signed in on this PC. Run: {TAILSCALE_UP}")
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


def served_hosts():
    """The Host values under which `tailscale serve` sends requests to this server: "<name>" on port 443, "<name>:<port>"
    otherwise. Empty when nothing is published. Raises when Tailscale can't be asked."""
    exe = _tailscale()
    if not exe:
        return set()
    mine = str((_json(exe, "status").get("Self") or {}).get("DNSName") or "").rstrip(".").lower()
    found = set()
    for address, site in (_json(exe, "serve", "status").get("Web") or {}).items():
        name, _, port = str(address).lower().rpartition(":")
        proxies = [str((handler or {}).get("Proxy", "")).rstrip("/") for handler in ((site or {}).get("Handlers") or {}).values()]
        if mine and name == mine and SERVER in proxies:
            found |= {name, f"{name}:443"} if port == "443" else {f"{name}:{port}"}
    return found


def serves_jarvis(serve, host):
    """True when `tailscale serve` sends https://<host>/ to this server."""
    handlers = ((serve or {}).get("Web") or {}).get(f"{host}:443", {}).get("Handlers") or {}
    return str((handlers.get("/") or {}).get("Proxy", "")).rstrip("/") == SERVER


def status():
    """{"installed", "running", "address", "certificates", "serving", "next": [step texts], "error"?, "other_login"?,
    "open_to_tailnet"?}. other_login: the only login that gets in is not the one this PC uses now, so the owner's phone is
    refused. open_to_tailnet: published, but no login was chosen yet, so every account on the tailnet reaches the sign-in page."""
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
            found["open_to_tailnet"] = True     # the app shows a warning and a button for this, not only the command
            steps.append(STEPS["restrict"])
        elif mine and mine.casefold() != allowed.casefold():
            found["other_login"] = allowed
        steps.append(STEPS["phone"])
    return {**found, "next": steps}
