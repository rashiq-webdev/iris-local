"""One button for "let my phone reach this PC" over the owner's own Tailscale: install, sign in, allow only their login, publish
to their tailnet, wait until the address answers. The owner starts it (this PC only, confirmed); the same steps by hand are
`scripts/remote-call.ps1 Install | Enable`.

What it never does: Funnel (the internet), signing in for the owner (Tailscale's own page asks them), or replacing another
program's page on this PC's Tailscale address. One run at a time; the state is in memory. A link is only ever Tailscale's own.
"""
import logging
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser

from . import remote_access, state
from .branding import ASSISTANT_NAME

LINK = re.compile(r"https://login\.tailscale\.com/[A-Za-z0-9/_?=&.%-]{1,300}")
MAC = sys.platform == "darwin"
DOWNLOAD = "https://tailscale.com/download/" + ("linux" if remote_access.LINUX else "mac" if MAC else "windows")
TAILSCALE_MENU = "menu bar" if MAC else "Windows tray"
WAIT_SECONDS = 600       # the owner is reading Tailscale's page
CERT_SECONDS = 90        # the first certificate for a name is made on the first request
STEPS = ("install", "sign_in", "publish", "check")

_lock = threading.Lock()
_job = {}
_process = None


class SetupStopped(Exception):
    """A sentence for the owner. `link`: a page that helps."""

    def __init__(self, message, link=""):
        super().__init__(message)
        self.link = link


def view():
    with _lock:
        return {"running": False, "step": "", "message": "", "link": "", "error": "", "done": False,
                **{key: value for key, value in _job.items() if key != "cancel"}}


def _say(job, **changes):
    with _lock:
        job.update(changes)


def start():
    """Begin (or carry on) in the background. False when a run is already going."""
    global _job
    with _lock:
        if _job.get("running"):
            return False
        job = _job = {"running": True, "step": "", "message": "Looking at this PC.", "link": "", "error": "", "done": False,
                      "cancel": threading.Event()}
    state.audit("phone_access", "setup_started", {})
    threading.Thread(target=_work, args=(job,), name="phone-access", daemon=True).start()
    return True


def cancel():
    with _lock:
        if not _job.get("running"):
            return False
        _job["cancel"].set()
        process = _process
    if process is not None:
        try:
            process.kill()
        except OSError:
            pass
    return True


def _work(job):
    try:
        for step, action in zip(STEPS, (_install, _sign_in, _publish, _check)):
            _say(job, step=step, link="")
            action(job)
        _say(job, done=True, link="", message="Your phone can reach this PC now.")
        state.audit("phone_access", "ready", {})
    except SetupStopped as stop:
        _say(job, error=str(stop), link=stop.link)
        if stop.link:
            _open(stop.link)        # the sentence speaks of "the page that opens"
        state.audit("phone_access", "stopped", {"step": job["step"], "why": str(stop)[:160]})
    except RuntimeError as error:    # remote_access already says it in a sentence (no user login, Tailscale does not answer)
        _say(job, error=str(error)[:300])
    except Exception as error:  # noqa: BLE001 - shown to the owner; the app must not wait for a dead thread
        logging.exception("phone access set-up failed")
        _say(job, error=f"Something went wrong: {str(error)[:200] or type(error).__name__}")
    finally:
        _say(job, running=False)


def _stopped(job):
    if job["cancel"].is_set():
        raise SetupStopped("Stopped. You can start again at any time.")


def _run(job, arguments, seconds, on_link=None):
    """Run a command, reading its output line by line. (exit code, text). Each new Tailscale link in it goes to on_link (signing in
    can need two: the sign-in page, then an administrator's approval of this PC)."""
    global _process
    _stopped(job)
    process = subprocess.Popen(arguments, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                               encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    with _lock:
        _process = process
    late = threading.Event()

    def too_late():
        late.set()
        process.kill()

    timer = threading.Timer(seconds, too_late)
    timer.daemon = True
    timer.start()
    lines, seen = [], set()
    try:
        if job["cancel"].is_set():       # pressed Stop just before _process was set
            process.kill()
        for line in process.stdout:
            lines.append(line)
            found = LINK.search(line) if on_link else None
            if found and found.group(0) not in seen:
                seen.add(found.group(0))
                on_link(found.group(0))
        code = process.wait()
    finally:
        timer.cancel()
        with _lock:
            _process = None
    _stopped(job)
    if late.is_set():
        raise SetupStopped("That took too long, so I stopped waiting. Press Continue to go on from here.")
    return code, "".join(lines).strip()


def _open(link):
    try:
        webbrowser.open(link)
    except Exception:  # noqa: BLE001 - the link is shown in the app too
        pass


def _last_line(text):
    return next((line.strip()[:200] for line in reversed(text.splitlines()) if line.strip()), "no reason given")


# ------------------------------------------------------------------------------------------------------- the steps

def _install(job):
    if remote_access._tailscale():
        return
    winget = None if MAC else shutil.which("winget")
    by_hand = "Install Tailscale from its own page, then press Continue."
    if not winget:
        raise SetupStopped(by_hand if not MAC else
                           "Download Tailscale for Mac from the page that opens, install it, open it once and allow what macOS asks. "
                           "Then press Continue.", DOWNLOAD)
    _say(job, message="Installing Tailscale. Windows asks for your permission: choose Yes.")
    code, text = _run(job, [winget, "install", "--id", "Tailscale.Tailscale", "--exact", "--source", "winget", "--silent",
                            "--accept-package-agreements", "--accept-source-agreements", "--disable-interactivity"], WAIT_SECONDS)
    if not remote_access._tailscale():
        raise SetupStopped(f"Tailscale was not installed ({_last_line(text) if code else 'it is not where it should be'}). {by_hand}",
                           DOWNLOAD)


def _backend():
    return remote_access._json(remote_access._tailscale(), "status")


def _sign_in(job):
    if MAC:
        from . import macos_system

        macos_system.open_tailscale()   # its command line only answers while the app runs
    for _ in range(15):          # right after installing, its service needs a moment
        _stopped(job)
        try:
            found = _backend().get("BackendState")
        except (OSError, subprocess.SubprocessError, ValueError, RuntimeError):
            found = ""
        if found and found not in ("NoState", "Starting"):
            break
        time.sleep(2)
    if found == "Running":
        return
    _say(job, message="Connecting to Tailscale.")

    def page(link):
        _say(job, link=link, message="Your Tailscale network asks its administrator to approve this PC. Approve it on the page in your "
             "browser." if "/admin" in link else
             "Sign in on the Tailscale page in your browser. Use the same account on your phone.")
        _open(link)

    code, text = _run(job, [remote_access._tailscale(), "up"], WAIT_SECONDS, page)
    if code or _backend().get("BackendState") != "Running":
        if remote_access.LINUX:
            raise SetupStopped(f"Tailscale is not signed in yet. In a terminal, run: {remote_access.TAILSCALE_UP}  "
                               "Sign in on the page it names, then press Continue.")
        raise SetupStopped(f"Tailscale is not signed in yet ({_last_line(text)}). Open Tailscale from the {TAILSCALE_MENU}, sign in, "
                           "then press Continue.")


def _blocks_incoming(exe):
    """Whether "Allow incoming connections" is off in Tailscale: this PC would still reach its own address, and no phone would.
    False when this version of Tailscale can't say."""
    try:
        return remote_access._json(exe, "get").get("shields-up") is True
    except (OSError, subprocess.SubprocessError, ValueError, RuntimeError, AttributeError):
        return False


def _publish(job):
    # Before anything is published: only this login may reach the sign-in page.
    login, _ = remote_access.restrict_login(follow_pc=True)
    exe = remote_access._tailscale()
    if _blocks_incoming(exe):
        if remote_access.LINUX:
            raise SetupStopped("Tailscale on this PC blocks connections from your other devices. In a terminal, run: "
                               "sudo tailscale set --shields-up=false  Then press Continue.")
        raise SetupStopped("Tailscale on this PC blocks connections from your other devices. Click the Tailscale icon near the clock, open "
                           "Preferences and turn on \"Allow incoming connections\". Then press Continue.")
    host = str((_backend().get("Self") or {}).get("DNSName") or "").rstrip(".").lower()
    if not host:
        raise SetupStopped("This PC has no Tailscale name yet. Turn on MagicDNS on the page that opens, then press Continue.",
                           "https://login.tailscale.com/admin/dns")
    serve = remote_access._json(exe, "serve", "status")
    if remote_access.serves_jarvis(serve, host):
        return
    if (((serve or {}).get("Web") or {}).get(f"{host}:443") or (serve.get("TCP") or {}).get("443")):
        raise SetupStopped("Another program on this PC already uses its Tailscale address, so I changed nothing. To replace it, run: "
                           f"{'sudo ' if remote_access.LINUX else ''}tailscale serve --https=443 off")
    _say(job, message=f"Letting your own devices ({login}) reach {ASSISTANT_NAME}.")

    def page(link):
        _say(job, link=link, message="Tailscale asks you to allow HTTPS for your devices. Allow it on the page in your browser.")
        _open(link)

    code, text = _run(job, [exe, "serve", "--bg", "--https=443", remote_access.SERVER], WAIT_SECONDS, page)
    if code or not remote_access.serves_jarvis(remote_access._json(exe, "serve", "status"), host):
        if remote_access.LINUX and "denied" in text.casefold():      # Tailscale on Linux obeys only root
            raise SetupStopped(f"Tailscale needs your password for this. In a terminal, run: sudo tailscale serve --bg --https=443 "
                               f"{remote_access.SERVER}  Then press Continue.")
        raise SetupStopped(f"Tailscale did not turn it on ({_last_line(text)}). Turn on HTTPS Certificates on the page that opens, then "
                           "press Continue.", "https://login.tailscale.com/admin/dns")


def _check(job):
    from . import phone_addresses

    _say(job, message="Checking the address. The first time takes up to a minute.")
    host, result, until = remote_access.status()["address"].removeprefix("https://"), "", time.monotonic() + CERT_SECONDS
    while host:
        result = phone_addresses.fetch_health(host, 443, timeout=20)
        if result == "ok":
            return
        _stopped(job)
        if time.monotonic() > until:
            break
        time.sleep(3)
    raise SetupStopped(f"It is turned on, but the address does not answer yet ({result or 'no address'}). Wait a minute, then press "
                       "Continue. If it stays like this, check that HTTPS Certificates is on.", "https://login.tailscale.com/admin/dns")
