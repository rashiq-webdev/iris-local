"""Start the dedicated local Ollama listener with one managed model."""
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
import os
import shutil
import subprocess
import sys
import time

HOST = "127.0.0.1"
PORT = 11436
SETTINGS = {
    "OLLAMA_HOST": f"{HOST}:{PORT}",
    "OLLAMA_NO_CLOUD": "1",
    "OLLAMA_NOPRUNE": "1",
    "OLLAMA_DEBUG_LOG_REQUESTS": "0",
    "OLLAMA_CONTEXT_LENGTH": "4096",
    "OLLAMA_NUM_PARALLEL": "1",
    "OLLAMA_MAX_LOADED_MODELS": "1",
    "OLLAMA_KEEP_ALIVE": os.environ.get("OLLAMA_KEEP_ALIVE") or "5m",
    # Flash attention + an 8-bit context cache: about half the GPU memory per token of context, so the model keeps
    # more of the conversation and tool results in view without spilling off the GPU next to the speech models.
    "OLLAMA_FLASH_ATTENTION": "1",
    "OLLAMA_KV_CACHE_TYPE": "q8_0",
    # Ollama's model server (llama.cpp) keeps earlier prompts in ordinary RAM, up to 8 GB by default. Qwen 3.5 stores 50 MB
    # checkpoints with each, so one agent prompt costs 100 to 370 MB and a long task fills the PC. Four practice tasks with
    # qwen3.5:4b (2026-12-24): 3.2 GB of RAM by default, 1.7 GB with this limit, same time, same results. Its own option, MiB.
    "LLAMA_ARG_CACHE_RAM": "512",
}
BATTERY_KEEP_ALIVE = "2m"


def request_keep_alive():
    """Ollama accepts numeric seconds or a duration string in a chat request."""
    from jarvis_core import power

    if power.on_battery():
        return BATTERY_KEEP_ALIVE

    value = SETTINGS["OLLAMA_KEEP_ALIVE"]
    try:
        return int(value)
    except ValueError:
        return value


def _installed_executable():
    """Where Ollama's own installer puts it. A server started before Ollama was installed (or by the Task Scheduler,
    whose PATH is a snapshot from sign-in) doesn't see the PATH entry the installer adds, so look here too."""
    if sys.platform == "darwin":
        from jarvis_core import macos_system

        return macos_system.ollama()
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    candidate = os.path.join(local, "Programs", "Ollama", "ollama.exe")
    return candidate if os.path.isfile(candidate) else None


def installed():
    """Ollama is on this PC (it may not be running)."""
    return bool(shutil.which("ollama") or _installed_executable())


def command():
    executable = shutil.which("ollama") or _installed_executable()
    if not executable:
        raise RuntimeError("Ollama executable is missing")
    return [executable, "serve"]


def listening():
    connection = HTTPConnection(HOST, PORT, timeout=1)
    try:
        connection.request("GET", "/api/version")
        response = connection.getresponse()
        return response.status == 200
    except (OSError, HTTPException):
        return False
    finally:
        connection.close()


def ensure_running(timeout=30.0):
    """Start the dedicated listener if it isn't running, and leave it running (v2 3.6, finding B8).

    Whoever needs the local model calls this: the voice server, the HUD, the classic dashboard. Nobody stops the
    listener when they close (the dashboard used to, under the server's feet); Ollama unloads the model from the GPU
    by itself after OLLAMA_KEEP_ALIVE. Returns the process it started, or None when one was already listening."""
    if listening():
        return None
    # Not our own folder: a running program keeps its working folder open, and the installer could not replace it.
    process = subprocess.Popen(command(), cwd=os.path.expanduser("~"), env={**os.environ, **SETTINGS}, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    deadline = time.monotonic() + timeout
    while not listening():
        if process.poll() is not None:
            if listening():  # another caller started it at the same moment: theirs is serving
                return None
            raise RuntimeError("Dedicated Ollama failed to start on 127.0.0.1:11436")
        if time.monotonic() >= deadline:
            raise RuntimeError("Dedicated Ollama didn't answer on 127.0.0.1:11436 in time")
        time.sleep(0.25)
    return process


@contextmanager
def managed_server():
    """Kept for the dashboards: make sure the listener runs while they are open (it stays running after)."""
    ensure_running()
    yield


if __name__ == "__main__":
    # Run from serve-local-ollama.ps1 in its own console on purpose, so no CREATE_NO_WINDOW here.
    raise SystemExit(subprocess.call(command(), env={**os.environ, **SETTINGS}, creationflags=0))
