"""Phone access over the user's own Tailscale network: what is set up, and this PC's address for the phone's setup.

Read-only. Nothing here installs Tailscale, signs in or publishes the server: those stay explicit steps the user runs
(`scripts/remote-call.ps1 Install | Enable`), because they open this PC to the user's other devices. Jarvis ships no
tailnet of its own; every value comes from the user's Tailscale at the time of the check.
"""
import json
import os
import shutil
import subprocess
from .branding import ASSISTANT_NAME

SERVER = "http://127.0.0.1:8765"
STEPS = {
    "install": "Install Tailscale on this PC: .\\scripts\\remote-call.ps1 Install",
    "sign_in": "Sign in to Tailscale on this PC (run: tailscale up), with the same account you use on your phone.",
    "certificates": "Turn on HTTPS certificates for your tailnet in the Tailscale admin console (DNS > HTTPS Certificates).",
    "serve": f"Let your phone reach {ASSISTANT_NAME} (your tailnet only, never the internet): .\\scripts\\remote-call.ps1 Enable",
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
    return json.loads(result.stdout or "{}")


def serves_jarvis(serve, host):
    """True when `tailscale serve` sends https://<host>/ to this server."""
    handlers = ((serve or {}).get("Web") or {}).get(f"{host}:443", {}).get("Handlers") or {}
    return str((handlers.get("/") or {}).get("Proxy", "")).rstrip("/") == SERVER


def status():
    """{"installed", "running", "address", "certificates", "serving", "next": [step texts], "error"?}"""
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
        steps.append(STEPS["phone"])
    return {**found, "next": steps}
