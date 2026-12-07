"""Optional one-step setup of Jarvis Live (the LiveKit voice stack), with every download checked.

Nothing LiveKit-licensed ships with Jarvis: on the user's request this module downloads the official LiveKit server
(one pinned release asset, SHA-256 checked BEFORE anything is extracted), makes a separate Python environment for the
LiveKit packages (exact pins; the main Jarvis environment is never touched: it uses onnxruntime-gpu), writes the
server config through livekit_server.prepare, and checks that it all works. It can be removed again: only what setup
created (recorded in manifests) is deleted. Importing this module does nothing; one job runs at a time.
"""
import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from . import livekit_server, state
from .branding import ASSISTANT_NAME

VERSION = "1.13.11"
ZIP_URL = f"https://github.com/livekit/livekit/releases/download/v{VERSION}/livekit_{VERSION}_windows_amd64.zip"
ZIP_SIZE = 19691002
ZIP_SHA256 = "5d071ea43339f0140d24a66f0b2ff8a7bf6c4d0dceb19b30abca835670213667"
# The server inside that zip (computed from the real asset on 2026-12-04 after the zip digest above matched).
EXE_NAME = "livekit-server.exe"
EXE_SHA256 = "7c63b07e78121edab0c81554af97754cc7abbaac05313cdb91c81f51287e16c2"
EXE_SIZE = 57849856
DOWNLOAD_CAP = 25_000_000          # bytes actually read: more than the pinned size is refused
EXE_CAP = 80_000_000               # uncompressed size of the one extracted member
DOWNLOAD_SECONDS = 600
PIP_SECONDS = 1800
VERIFY_SECONDS = 120
MIN_FREE_BYTES = 1_500_000_000
PINS = (
    "livekit==1.2.1", "livekit-agents==1.9.0", "livekit-api==1.2.3", "livekit-blingfire==1.2.1",
    "livekit-local-inference==0.3.2", "livekit-plugins-silero==1.9.0", "livekit-protocol==1.1.32",
    "numpy==2.4.6", "onnxruntime==1.32.0", "aiohttp==3.14.5",
)
STEPS = (
    ("download", "Downloading the LiveKit server"),
    ("verify", "Checking the download's fingerprint"),
    ("extract", "Unpacking the server"),
    ("venv", "Creating the voice environment"),
    ("packages", "Installing the voice packages"),
    ("config", "Writing the server configuration"),
    ("check", "Testing that it works"),
)
LICENCES = (
    "LiveKit server: Apache-2.0",
    "LiveKit Python packages (livekit, livekit-api, livekit-protocol, livekit-agents, livekit-plugins-silero, "
    "livekit-blingfire): Apache-2.0",
    "livekit-local-inference: Apache-2.0 code plus the LiveKit Model License (its models may be used only with "
    f"LiveKit Agents; {ASSISTANT_NAME} does not use its models)",
    "numpy: BSD-3-Clause; onnxruntime: MIT; aiohttp: Apache-2.0",
)
_ENV_DROP = ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PYTHONSTARTUP")


class SetupError(Exception):
    """A plain-language failure shown to the user."""


class Cancelled(Exception):
    pass


# ---------- layout ----------

def _root(root):
    return Path(state.ROOT if root is None else root)


def exe_path(root=None):
    return _root(root) / "engines" / f"livekit-{VERSION}" / EXE_NAME


def _exe_manifest(root=None):
    return exe_path(root).with_name("livekit-server.setup.json")


def config_folder(root=None):
    return _root(root) / "livekit"


def venv_folder(root=None):
    return config_folder(root) / "venv"


def venv_python(root=None):
    return venv_folder(root) / "Scripts" / "python.exe"


def _manifest_path(root=None):
    return config_folder(root) / "setup-manifest.json"


def _read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".setup-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out, indent=1, sort_keys=True)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for chunk in iter(lambda: source.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def system_python():
    """The interpreter that runs Jarvis, as a console python.exe (the server may run under pythonw.exe). A venv made
    from it is based on the real Python install and does not inherit the main environment's packages."""
    current = Path(sys.executable)
    if current.name.lower() == "pythonw.exe" and (current.parent / "python.exe").is_file():
        return current.parent / "python.exe"
    return current


def _clean_env():
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in _ENV_DROP and not key.upper().startswith("PIP_")}
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    env["PYTHONUTF8"] = "1"
    return env


# ---------- status and plan ----------

_digest_cache = {}


def _exe_state(root=None):
    """missing | verified (digest matches the pinned one) | mismatch. `origin` says whether setup put it there."""
    exe = exe_path(root)
    if not exe.is_file():
        return {"state": "missing", "origin": None}
    manifest = _read_json(_exe_manifest(root))
    origin = "setup" if manifest.get("created_by_setup") is True else "other"
    try:
        info = exe.stat()
        key = (str(exe), info.st_size, info.st_mtime_ns)
        if key not in _digest_cache:
            _digest_cache.clear()
            _digest_cache[key] = _sha256_file(exe)
        digest = _digest_cache[key]
    except OSError:
        return {"state": "mismatch", "origin": origin}
    recorded = manifest.get("exe_sha256")
    ok = digest == EXE_SHA256 and recorded in (None, EXE_SHA256)
    return {"state": "verified" if ok else "mismatch", "origin": origin}


def components(root=None):
    manifest = _read_json(_manifest_path(root))
    config = config_folder(root) / "livekit.yaml"
    return {
        "server": _exe_state(root),
        "packages": {"state": "present" if venv_python(root).is_file() else "missing",
                     "origin": "setup" if manifest.get("venv_created") is True else
                     ("other" if venv_python(root).is_file() else None)},
        "config": {"state": "present" if config.is_file() else "missing",
                   "origin": "setup" if manifest.get("config_created") is True else
                   ("other" if config.is_file() else None)},
    }


def status(root=None):
    parts = components(root)
    ready = parts["server"]["state"] == "verified" and parts["packages"]["state"] == "present" \
        and parts["config"]["state"] == "present"
    return {"job": job_status(), "components": parts, "ready": ready, "enabled": livekit_server.enabled(),
            "removable": any(item["origin"] == "setup" for item in parts.values()), "optional": True,
            "plan": plan()}


def plan():
    return {
        "optional": True,
        "removable": True,
        "steps": [{"id": step, "label": label} for step, label in STEPS],
        "downloads": [
            {"what": "LiveKit server (official GitHub release, Windows x64)", "url": ZIP_URL, "bytes": ZIP_SIZE,
             "sha256": ZIP_SHA256, "checked_before_unpacking": True},
            {"what": "Python packages for the voice agent, exact versions, into their own environment",
             "from": "pypi.org", "packages": list(PINS), "approx_bytes": 350_000_000},
        ],
        "places": {"server": str(exe_path()), "config": str(config_folder() / "livekit.yaml"),
                   "packages": str(venv_folder())},
        "licences": list(LICENCES),
        "notes": [
            f"The server program is not code-signed by LiveKit (Windows may say so); {ASSISTANT_NAME} checks its SHA-256 "
            "fingerprint instead.",
            f"Nothing is bundled with {ASSISTANT_NAME}: it is all downloaded now, because you asked.",
            f"The main {ASSISTANT_NAME} Python environment is never changed.",
            "Windows may ask to allow network access while the test server runs. You can remove everything again.",
        ],
    }


# ---------- the job ----------

_lock = threading.Lock()
_thread = None
_cancel = threading.Event()
_job = {"phase": "idle", "step": "", "label": "", "percent": 0, "detail": "", "error": "", "steps": []}


def job_status():
    with _lock:
        return json.loads(json.dumps(_job))


def _set(**fields):
    with _lock:
        _job.update(fields)


def _step_state(step, value, detail=""):
    with _lock:
        for item in _job["steps"]:
            if item["id"] == step:
                item["state"] = value
                if detail:
                    item["detail"] = detail


def _audit(step, outcome, **details):
    try:
        state.audit("livekit_setup", outcome, {"step": step, **details})
    except OSError:
        pass


def start(root=None):
    """Begin setting up in a background thread. RuntimeError if a job is already running."""
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            raise RuntimeError(f"{ASSISTANT_NAME} Live setup is already running.")
        _cancel.clear()
        _job.update(phase="running", kind="setup", step="", label="", percent=0, detail="", error="",
                    steps=[{"id": step, "label": label, "state": "waiting"} for step, label in STEPS],
                    started=time.time(), finished=None)
        _thread = threading.Thread(target=_thread_main, args=(root,), name="livekit-setup", daemon=True)
        _thread.start()
    return job_status()


def cancel():
    with _lock:
        running = _thread is not None and _thread.is_alive()
    if not running:
        raise RuntimeError("Nothing is running.")
    _cancel.set()
    _audit("setup", "cancel_requested")
    return job_status()


def wait(timeout=None):
    thread = _thread
    if thread is not None:
        thread.join(timeout)


def _thread_main(root):
    def progress(step, percent, detail=""):
        _set(step=step, label=dict(STEPS).get(step, ""), percent=percent, detail=detail)

    try:
        run(progress, _cancel, root)
    except Cancelled:
        _set(phase="cancelled", detail="Cancelled. Nothing else was changed; you can set up again later.",
             finished=time.time())
        _audit("setup", "cancelled")
    except SetupError as error:
        _fail(str(error))
    except Exception:  # noqa: BLE001 - every exit path ends in a terminal status
        _fail("Setup stopped unexpectedly. Nothing was lost; you can try again.")
    else:
        _set(phase="done", percent=100, detail=f"{ASSISTANT_NAME} Live is set up and tested.", finished=time.time())
        _audit("setup", "done")


def _fail(message):
    with _lock:
        for item in _job["steps"]:
            if item["state"] == "running":
                item["state"] = "failed"
    _set(phase="error", error=message, finished=time.time())
    _audit("setup", "failed", why=message[:120])


def _check_cancel(cancel_event):
    if cancel_event.is_set():
        raise Cancelled()


# ---------- steps ----------

@contextmanager
def _stream(url):
    """One HTTPS GET without following redirects: yields (status, location, content_length, chunks)."""
    import httpx

    with httpx.Client(timeout=30, follow_redirects=False) as client:
        with client.stream("GET", url, headers={"User-Agent": "Jarvis-Live-Setup"}) as response:
            yield (response.status_code, response.headers.get("location"),
                   response.headers.get("content-length"), response.iter_bytes(1 << 16))


def download_zip(destination, progress, cancel_event, *, url=ZIP_URL):
    """Download to `destination` over HTTPS only (every redirect hop too), then check size and SHA-256."""
    deadline = time.monotonic() + DOWNLOAD_SECONDS
    current = url
    for _hop in range(6):
        if urlsplit(current).scheme != "https":
            raise SetupError(f"The download address is not HTTPS, so {ASSISTANT_NAME} refused it.")
        with _stream(current) as (code, location, length, chunks):
            if code in (301, 302, 303, 307, 308):
                if not location:
                    raise SetupError("The download server sent a broken redirect.")
                current = location if "://" in location else \
                    f"https://{urlsplit(current).netloc}{location}"
                continue
            if code != 200:
                raise SetupError(f"The download server answered {code}. Try again later.")
            if length and length.isdigit() and int(length) > DOWNLOAD_CAP:
                raise SetupError(f"The download is larger than expected, so {ASSISTANT_NAME} refused it.")
            digest = hashlib.sha256()
            total = 0
            with open(destination, "wb") as out:
                for chunk in chunks:
                    _check_cancel(cancel_event)
                    if time.monotonic() > deadline:
                        raise SetupError("The download took too long and was stopped. Try again.")
                    total += len(chunk)
                    if total > DOWNLOAD_CAP:
                        raise SetupError(f"The download is larger than expected, so {ASSISTANT_NAME} refused it.")
                    digest.update(chunk)
                    out.write(chunk)
                    progress("download", min(15, int(15 * total / ZIP_SIZE)), f"{total // 1_000_000} MB")
            return total, digest.hexdigest()
    raise SetupError("The download was redirected too many times.")


def verify_zip(total, digest):
    if total != ZIP_SIZE or digest != ZIP_SHA256:
        raise SetupError(f"The downloaded file does not match the fingerprint {ASSISTANT_NAME} expects, so it was thrown away "
                         "and nothing was installed.")


def extract_exe(zip_path, destination):
    """Extract only the member named exactly livekit-server.exe (never extractall), into a temp file, then replace."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(zip_path) as archive:
            matches = [item for item in archive.infolist() if item.filename == EXE_NAME]
            if len(matches) != 1 or matches[0].is_dir():
                raise SetupError("The download did not contain the LiveKit server.")
            member = matches[0]
            if member.file_size > EXE_CAP:
                raise SetupError(f"The unpacked server is larger than expected, so {ASSISTANT_NAME} refused it.")
            fd, temporary = tempfile.mkstemp(dir=destination.parent, prefix=".livekit-")
            digest = hashlib.sha256()
            written = 0
            try:
                with os.fdopen(fd, "wb") as out, archive.open(member) as source:
                    for chunk in iter(lambda: source.read(1 << 20), b""):
                        written += len(chunk)
                        if written > EXE_CAP:
                            raise SetupError(f"The unpacked server is larger than expected, so {ASSISTANT_NAME} refused it.")
                        digest.update(chunk)
                        out.write(chunk)
                os.replace(temporary, destination)
            finally:
                Path(temporary).unlink(missing_ok=True)
    except zipfile.BadZipFile as error:
        raise SetupError("The downloaded file is not a valid archive.") from error
    return digest.hexdigest()


def _run_cancellable(argv, timeout, cancel_event, *, cwd=None):
    """Run a command, polling for cancel and the wall-clock limit. Returns (returncode, last output)."""
    process = subprocess.Popen(argv, cwd=cwd, env=_clean_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    output = []
    reader = threading.Thread(target=lambda: output.extend(process.stdout), daemon=True)
    reader.start()
    deadline = time.monotonic() + timeout
    try:
        while process.poll() is None:
            if cancel_event.is_set():
                raise Cancelled()
            if time.monotonic() > deadline:
                raise SetupError("A step took too long and was stopped. Try again.")
            time.sleep(0.2)
    finally:
        if process.poll() is None:
            _kill_tree(process)
        reader.join(5)
    return process.returncode, "".join(output[-30:])


def _kill_tree(process):
    try:
        subprocess.run([str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"),
                        "/PID", str(process.pid), "/T", "/F"], capture_output=True, timeout=10,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        process.kill()
    except OSError:
        pass


def _free_port(kind=socket.SOCK_STREAM):
    with socket.socket(socket.AF_INET, kind) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _free_udp_range(count=10):
    for _attempt in range(50):
        base = _free_port(socket.SOCK_DGRAM)
        if base + count < 65535:
            socks = []
            try:
                for port in range(base, base + count):
                    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                    socks.append(sock)
                    sock.bind(("127.0.0.1", port))
                return base, base + count - 1
            except OSError:
                continue
            finally:
                for sock in socks:
                    sock.close()
    raise SetupError("Could not find free network ports for the test.")


def health_check(exe, cancel_event, *, seconds=25):
    """Start the server on free loopback ports with a throwaway config in a temp folder (the real config and ports
    are untouched), see it answer OK, and stop it on every path."""
    import http.client

    import yaml

    with tempfile.TemporaryDirectory(prefix="jarvis-live-check-") as folder:
        http_port, tcp_port = _free_port(), _free_port()
        udp_start, udp_end = _free_udp_range()
        config = {"port": http_port, "bind_addresses": ["127.0.0.1"], "keys": {"checkkey": "check" * 8},
                  "rtc": {"tcp_port": tcp_port, "port_range_start": udp_start, "port_range_end": udp_end,
                          "node_ip": "127.0.0.1", "use_external_ip": False}}
        path = Path(folder) / "check.yaml"
        path.write_text(yaml.safe_dump(config), encoding="utf-8")
        process = subprocess.Popen([str(exe), "--config", str(path)], cwd=folder, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                _check_cancel(cancel_event)
                if process.poll() is not None:
                    return False, "The LiveKit server stopped as soon as it started."
                conn = http.client.HTTPConnection("127.0.0.1", http_port, timeout=2)
                try:
                    conn.request("GET", "/")
                    response = conn.getresponse()
                    if response.status == 200 and response.read(64).strip() == b"OK":
                        return True, "The LiveKit server started and answered on a spare local port."
                except (OSError, http.client.HTTPException):
                    pass
                finally:
                    conn.close()
                time.sleep(0.3)
            return False, "The LiveKit server did not answer in time."
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(5)


def verify_install(root, cancel_event):
    """Plain results: can the voice environment import livekit.agents, and does the server start."""
    results = []
    code, output = _run_cancellable([str(venv_python(root)), "-I", "-c", "import livekit.agents"],
                                    VERIFY_SECONDS, cancel_event)
    results.append({"check": "Voice packages load", "ok": code == 0,
                    "detail": "" if code == 0 else output.strip()[-300:]})
    ok, detail = health_check(exe_path(root), cancel_event)
    results.append({"check": "LiveKit server starts", "ok": ok, "detail": detail})
    return results


def run(progress, cancel_event, root=None):
    """Execute the setup steps in order. Each step is safe to repeat: a verified server and an existing environment
    are kept. Raises SetupError (plain language), Cancelled, or returns on success."""
    base = _root(root)
    config_dir = config_folder(base)
    exe = exe_path(base)
    manifest = _read_json(_manifest_path(base))
    try:
        free = shutil.disk_usage(base if base.exists() else base.parent).free
    except OSError:
        free = MIN_FREE_BYTES
    if free < MIN_FREE_BYTES:
        raise SetupError("There is not enough free disk space (about 1.5 GB is needed).")
    _audit("setup", "started")

    # (a) the server
    server = _exe_state(base)
    if server["state"] == "verified":
        for step in ("download", "verify", "extract"):
            _step_state(step, "done", "already installed and verified")
        progress("extract", 20, "The server is already installed and verified.")
    else:
        if server["state"] == "mismatch" and server["origin"] != "setup":
            raise SetupError(f"A livekit-server.exe is already there but is not the expected version. {ASSISTANT_NAME} left it "
                             "alone. Move it away, then set up again.")
        with tempfile.TemporaryDirectory(prefix="jarvis-live-dl-") as scratch:
            archive = Path(scratch) / "livekit.zip"
            _step_state("download", "running")
            progress("download", 0, "")
            total, digest = download_zip(archive, progress, cancel_event)
            _step_state("download", "done")
            _check_cancel(cancel_event)
            _step_state("verify", "running")
            progress("verify", 16, "")
            verify_zip(total, digest)
            _step_state("verify", "done", "SHA-256 matches")
            _audit("verify", "ok")
            _step_state("extract", "running")
            progress("extract", 18, "")
            exe_digest = extract_exe(archive, exe)
        if exe_digest != EXE_SHA256:
            exe.unlink(missing_ok=True)
            raise SetupError("The unpacked server does not match the expected fingerprint, so it was removed.")
        _write_json(_exe_manifest(base), {"created_by_setup": True, "exe_sha256": exe_digest, "zip_sha256": ZIP_SHA256,
                                          "version": VERSION, "at": time.time()})
        _step_state("extract", "done")
        _audit("extract", "ok")
    _check_cancel(cancel_event)

    # (b) the separate voice environment: only ever this venv's python touches pip
    python = venv_python(base)
    if python.is_file() and manifest.get("venv_created") is not True:
        _step_state("venv", "done", "an existing voice environment was kept")
        _step_state("packages", "done", "an existing voice environment was kept")
        progress("packages", 80, "An existing voice environment is already there; it was left as it is.")
    else:
        _step_state("venv", "running")
        progress("venv", 22, "")
        manifest.update(venv_created=True, at=time.time())
        _write_json(_manifest_path(base), manifest)  # recorded first, so a crash can still be cleaned up
        if not python.is_file():
            code, output = _run_cancellable([str(system_python()), "-m", "venv", str(venv_folder(base))], 300,
                                            cancel_event)
            if code != 0 or not python.is_file():
                raise SetupError("Could not create the voice environment: " + _tail(output))
        _step_state("venv", "done")
        _audit("venv", "ok")
        _step_state("packages", "running")
        progress("packages", 25, "This is the long step (a few minutes).")
        code, output = _run_cancellable(
            [str(python), "-m", "pip", "install", "--no-input", "--only-binary=:all:", "--disable-pip-version-check",
             *PINS], PIP_SECONDS, cancel_event)
        if code != 0:
            raise SetupError("Installing the voice packages failed (is the internet connection working?): "
                             + _tail(output))
        _step_state("packages", "done")
        _audit("packages", "ok")
    _check_cancel(cancel_event)

    # (c) the config (livekit_server.prepare keeps an existing one's key)
    _step_state("config", "running")
    progress("config", 85, "")
    config_existed = (config_dir / "livekit.yaml").exists()
    token_existed = (config_dir / "agent-token").exists()
    manifest = _read_json(_manifest_path(base))
    try:
        livekit_server.prepare(config_dir)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        raise SetupError(f"Could not write the {ASSISTANT_NAME} Live configuration: " + _tail(str(error))) from error
    manifest = _read_json(_manifest_path(base))
    if not config_existed:
        manifest["config_created"] = True
    if not token_existed:
        manifest["token_created"] = True
    _write_json(_manifest_path(base), manifest)
    _step_state("config", "done")
    _audit("config", "ok")
    _check_cancel(cancel_event)

    # (d) verification
    _step_state("check", "running")
    progress("check", 90, "")
    results = verify_install(base, cancel_event)
    _set(checks=results)
    failed = [item for item in results if not item["ok"]]
    if failed:
        _step_state("check", "failed")
        raise SetupError("Setup finished but a check failed: " + "; ".join(
            f"{item['check']}" + (f" ({item['detail']})" if item["detail"] else "") for item in failed))
    _step_state("check", "done")
    _audit("check", "ok")


def _tail(text):
    return " ".join(str(text).split())[-240:] or "no details"


# ---------- remove ----------

def remove(root=None):
    """Delete only what setup created, per the manifests. Refuses while Jarvis Live is on or setup is running."""
    base = _root(root)
    with _lock:
        if _thread is not None and _thread.is_alive():
            raise RuntimeError(f"{ASSISTANT_NAME} Live setup is running. Cancel it first.")
    if livekit_server.enabled():
        raise RuntimeError(f"{ASSISTANT_NAME} Live is switched on. Turn it off first, then remove it.")
    manifest = _read_json(_manifest_path(base))
    removed, kept = [], []
    exe_manifest = _read_json(_exe_manifest(base))
    exe = exe_path(base)
    if exe_manifest.get("created_by_setup") is True:
        for item in (exe, _exe_manifest(base)):
            item.unlink(missing_ok=True)
        try:
            exe.parent.rmdir()
        except OSError:
            pass
        removed.append("LiveKit server")
    elif exe.exists():
        kept.append("LiveKit server (not installed by this setup)")
    folder = config_folder(base)
    if manifest.get("venv_created") is True and venv_folder(base).exists():
        shutil.rmtree(venv_folder(base))
        removed.append("voice packages")
    elif venv_folder(base).exists():
        kept.append("voice packages (not installed by this setup)")
    if manifest.get("config_created") is True:
        (folder / "livekit.yaml").unlink(missing_ok=True)
        removed.append("server configuration")
    elif (folder / "livekit.yaml").exists():
        kept.append("server configuration (not created by this setup)")
    if manifest.get("token_created") is True:
        (folder / "agent-token").unlink(missing_ok=True)
    _manifest_path(base).unlink(missing_ok=True)
    try:
        folder.rmdir()  # only if empty
    except OSError:
        pass
    _digest_cache.clear()
    _audit("remove", "done", removed=len(removed), kept=len(kept))
    _set(phase="idle", kind="", step="", percent=0, detail="", error="", steps=[])
    return {"removed": removed, "kept": kept}
