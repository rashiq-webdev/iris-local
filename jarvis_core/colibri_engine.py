"""Start and stop Jarvis's optional local Colibri server."""

import ctypes
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from . import models, state

_process = None
_LOG_ERROR = r"Colibri did not become healthy. See engines\colibri-serve.log."


def engine_dir(settings):
    configured = settings.get("colibri_dir")
    if configured:
        return Path(configured).expanduser().resolve()

    def version(app):
        match = re.match(r"colibri-v(\d+(?:\.\d+)*)(.*)", app.parent.name)
        return (tuple(map(int, match[1].split("."))), not match[2], match[2]) if match else ((), False, "")

    apps = (state.ROOT / "engines").glob("colibri-v*/app")
    return max((app for app in apps if (app / "coli").is_file()), key=version, default=None)


def model_dir(settings):
    configured = settings.get("colibri_model_dir")
    path = Path(configured).expanduser().resolve() if configured else None
    return path if path is not None and path.is_dir() else None


def command(settings):
    url = models.colibri_url(settings)
    if not url:
        raise RuntimeError("Set the Colibri URL before starting the deep brain.")
    try:
        port = urlsplit(url).port or 80
    except ValueError:
        raise RuntimeError("The Colibri URL has an invalid port.") from None
    engine = engine_dir(settings)
    if engine is None or not (engine / "coli").is_file():
        raise RuntimeError("The Colibri engine folder must contain the coli launcher.")
    model = model_dir(settings)
    if model is None:
        raise RuntimeError("Set the Colibri model folder to an existing directory.")
    model_id = settings.get("colibri_model")
    if not model_id:
        raise RuntimeError("Set the Colibri model ID before starting the deep brain.")
    return [
        sys.executable, str(engine / "coli"), "serve", "--model", str(model),
        "--host", "127.0.0.1", "--port", str(port), "--gpu", "auto",
        "--vram", str(settings.get("colibri_vram_gb", 5)), "--auto-tier", "--kv-slots", "1", "--model-id", model_id,
    ]


def running(settings):
    url = models.colibri_url(settings)
    if not url:
        return False
    try:
        return httpx.get(f"{url}/health", timeout=2, trust_env=False).status_code == 200
    except httpx.HTTPError:
        return False


def _owner_file():
    return state.ROOT / "engines" / "colibri-owner.json"


def _creation_time(pid):
    """Identify a Windows process across separate jarvis-settings invocations."""
    if os.name != "nt":
        return None
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    kernel.GetProcessTimes.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        times = [wintypes.FILETIME() for _ in range(4)]
        if kernel.GetProcessTimes(handle, *(ctypes.byref(value) for value in times)):
            return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
        return None
    finally:
        kernel.CloseHandle(handle)


def start(settings, timeout=600):
    global _process
    try:
        argv = command(settings)
        if running(settings):
            return None
    except (RuntimeError, ValueError, OSError):
        state.audit("deep_brain", "start_failed", {"reason": "invalid configuration"})
        raise

    log = state.ROOT / "engines" / "colibri-serve.log"
    process = None
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("ab") as output:
            env = {**os.environ, "COLI_API_KEY": models.colibri_key(create=True)}
            process = subprocess.Popen(
                argv, cwd=str(Path(argv[1]).parent), env=env, stdin=subprocess.DEVNULL,
                stdout=output, stderr=output,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
            )
        _process = process
        stamp = _creation_time(process.pid)
        if stamp is not None:
            _owner_file().write_text(json.dumps([process.pid, stamp]), encoding="utf-8")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if process.poll() is not None:
                break
            if running(settings) and process.poll() is None:
                state.audit("deep_brain", "started", {"pid": process.pid})
                return process
            time.sleep(min(1, max(0, deadline - time.monotonic())))
    except Exception as error:  # noqa: BLE001 - the message can contain sensitive details; record only its type
        failure = type(error).__name__
    else:
        failure = ""

    try:
        if process is not None:
            stop()
    except OSError:
        pass
    finally:
        state.audit("deep_brain", "start_failed",
                    {"reason": "server did not become healthy", **({"error": failure} if failure else {})})
    raise RuntimeError(_LOG_ERROR)


def stop():
    global _process
    owner = _owner_file()
    if _process is not None:
        pid = _process.pid
    else:
        try:
            pid, stamp = json.loads(owner.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (ValueError, TypeError):
            owner.unlink(missing_ok=True)
            return
        if type(pid) is not int or type(stamp) is not int or _creation_time(pid) != stamp:
            owner.unlink(missing_ok=True)
            return
    subprocess.run(
        ["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    _process = None
    owner.unlink(missing_ok=True)
    state.audit("deep_brain", "stopped", {"pid": pid})
