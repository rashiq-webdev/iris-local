"""Supervise the owner's native LiveKit server. Importing this module starts no process."""
import csv
import http.client
import ipaddress
import hmac
import json
import logging
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import livekit_tokens, permissions, power, state
from .branding import ASSISTANT_NAME


def enabled():
    return state.load_settings().get("jarvis_live") is True


def _run(command, **kwargs):
    return subprocess.run(command, check=True, capture_output=True, text=True, timeout=5,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), **kwargs)


def node_ip():
    """Ask Tailscale for this node's IPv4 address when configuring the server."""
    exe = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tailscale" / "tailscale.exe"
    if sys.platform == "darwin":
        from . import macos_system

        exe = macos_system.tailscale() or exe
    try:
        result = _run([str(exe), "ip", "-4"])
        ip = ipaddress.IPv4Address(result.stdout.strip())
        if ip in ipaddress.IPv4Network("100.64.0.0/10"):
            return str(ip)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return "127.0.0.1"


def live_address():
    """The optional extra address LiveKit also listens on and advertises (setting live_address, e.g. this PC's private
    VPN address, for phones that reach Jarvis over the VPN instead of Tailscale). "" unless it is a private IPv4
    address (never 0.0.0.0 or loopback)."""
    from . import connect_vpn

    value = state.load_settings().get("live_address")
    return connect_vpn.private_ipv4(value) if value else ""


def _owner_sid():
    if sys.platform != "win32":
        return None  # Linux: the files are mode 0600 instead (see _private_write)
    system = Path(os.environ["SystemRoot"]) / "System32"
    row = _run([str(system / "whoami.exe"), "/user", "/fo", "csv", "/nh"]).stdout
    sid = next(csv.reader([row.strip()]))[-1]
    if not re.fullmatch(r"S-1-(?:\d+-)*\d+", sid):
        raise RuntimeError("Cannot identify the LiveKit file owner.")
    return sid


def _private_write(path, value, sid):
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".livekit-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
            if sys.platform == "win32":
                icacls = str(Path(os.environ["SystemRoot"]) / "System32" / "icacls.exe")
                _run([icacls, temporary, "/reset"])
                _run([icacls, temporary, "/inheritance:r", "/grant:r", "*" + sid + ":F"])
            else:
                os.chmod(temporary, 0o600)  # owner only (mkstemp already makes it so; stated so it cannot drift)
            out.write(value)
            out.flush()
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


@dataclass(frozen=True, repr=False)
class Config:
    address: str
    key: str
    secret: str
    agent: str


def prepare(folder):
    import yaml  # already required by the main venv's huggingface-hub

    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "livekit.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    if not isinstance(data, dict):
        raise ValueError("Invalid LiveKit configuration.")
    keys = data.get("keys")
    if keys is None or keys == {}:
        keys = {secrets.token_urlsafe(18): secrets.token_urlsafe(48)}
    if not isinstance(keys, dict) or len(keys) != 1:
        raise ValueError("Expected one LiveKit API key.")
    key, secret = next(iter(keys.items()))
    if not all(isinstance(item, str) and item.strip() for item in (key, secret)):
        raise ValueError("Invalid LiveKit credentials.")
    address = node_ip()
    extra = live_address()
    if extra and address == "127.0.0.1":
        address = extra  # no Tailscale: the VPN address is the one phones are given
    data.update(port=7880, keys=keys, bind_addresses=list(dict.fromkeys(("127.0.0.1", address, extra or address))))
    rtc = data.setdefault("rtc", {})
    if not isinstance(rtc, dict):
        raise ValueError("Invalid LiveKit RTC configuration.")
    rtc.update(node_ip=address, use_external_ip=False, tcp_port=7881, port_range_start=50100, port_range_end=50200)
    if extra:
        # LiveKit's node_ip is one address. To advertise Tailscale's AND the VPN's, name no node_ip and let LiveKit
        # offer its own interfaces' addresses, limited to the ones wanted (127.0.0.1 for Jarvis Desktop).
        rtc.pop("node_ip", None)
        rtc["ips"] = {"includes": [f"{item}/32" for item in dict.fromkeys(("127.0.0.1", address, extra))]}
    agent_path = folder / "agent-token"
    agent = agent_path.read_text(encoding="ascii").strip() if agent_path.exists() else secrets.token_urlsafe(32)
    if not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", agent):
        raise ValueError("Invalid local LiveKit agent token.")
    sid = _owner_sid()
    _private_write(path, yaml.safe_dump(data, sort_keys=False), sid)
    _private_write(agent_path, agent + "\n", sid)
    return Config(address, key, secret, agent)


def _http(method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", 7880, timeout=2)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        return response.status, response.read(65536)
    finally:
        conn.close()


def healthy():
    try:
        status, body = _http("GET", "/")
        return status == 200 and body.strip() == b"OK"
    except (OSError, http.client.HTTPException):
        return False


AGENT_NAME = "jarvis-live"  # jarvis_live/agent.py registers this name


@dataclass(frozen=True, repr=False)
class _Room:
    config: Config
    sid: str
    identity: str
    caller: permissions.Caller
    proof: str
    expires: float


_rooms = {}
_rooms_lock = threading.Lock()
_ROOM_LIFETIME = 2 * 60 * 60
# A room LiveKit confirmed (same SID, caller present) is trusted for this long before asking again: the two lookups
# cost ~100 ms per request, paid for STT, the chat and every spoken sentence (2026-11-30). The caller's grant is
# still checked on every request (live_voice._access); only "the room still exists" may lag by up to this long.
_ROOM_RECHECK = 3.0
_confirmed = {}  # room name -> monotonic time LiveKit last confirmed it


def room_caller(config, name, proof):
    """Resolve a dispatch to its admitted caller, including after silence or a worker crash."""
    with _rooms_lock:
        room = _rooms.get(name)
        if room is None or room.config is not config:
            return None
        if time.monotonic() >= room.expires:
            del _rooms[name]
            _confirmed.pop(name, None)
            return None
        if not hmac.compare_digest(proof.encode(), room.proof.encode()):
            return None
        if time.monotonic() - _confirmed.get(name, float("-inf")) < _ROOM_RECHECK:
            return room.caller

    # LiveKit owns the empty/departure timers. Check the SID as a join token can
    # recreate a room with the same name. Also check that the original caller is there.
    def query(method, data, token):
        return _http("POST", "/twirp/livekit.RoomService/" + method, json.dumps(data).encode(),
                     {"Content-Type": "application/json", "Authorization": "Bearer " + token})

    try:
        listing = livekit_tokens._sign(config.key, config.secret, 30, video={"roomList": True})
        status, body = query("ListRooms", {"names": [name]}, listing)
        if status != 200:
            return None
        present = any(item.get("sid") == room.sid and item.get("name") == name
                      for item in json.loads(body).get("rooms", []))
        if present:
            admin = livekit_tokens.dispatch_token(config.key, config.secret, name)
            status, _ = query("GetParticipant", {"room": name, "identity": room.identity}, admin)
            if status not in (200, 404):
                return None
            if status == 404:
                # The caller isn't in the room right now (e.g. the phone is reconnecting): refuse this request but
                # keep the room, so the call can carry on when they're back (security review, 2026-12-01).
                return None
    except (OSError, http.client.HTTPException, ValueError, TypeError, AttributeError):
        return None

    with _rooms_lock:
        if _rooms.get(name) is not room:
            return None
        if not present or time.monotonic() >= room.expires:
            del _rooms[name]
            _confirmed.pop(name, None)
            return None
        _confirmed[name] = time.monotonic()
        return room.caller


def _owner(caller):
    return (caller.channel, caller.device)


def _close_room(config, name):
    """Best effort: ask LiveKit to close a room (its agent job ends with it)."""
    try:
        admin = livekit_tokens.creation_token(config.key, config.secret)
        _http("POST", "/twirp/livekit.RoomService/DeleteRoom", json.dumps({"room": name}).encode(),
              {"Content-Type": "application/json", "Authorization": "Bearer " + admin})
    except (OSError, http.client.HTTPException, ValueError):
        pass


def create_session(config, identity, phone):
    if phone and config.address == "127.0.0.1":
        raise ValueError("Tailscale is unavailable.")
    kind, separator, subject = identity.partition(":")
    if not separator or not subject or kind != ("phone" if phone else "desktop"):
        raise ValueError("Invalid room participant.")
    caller = permissions.Caller(kind, subject if phone else "", not phone)
    room = "jarvis-live-" + secrets.token_hex(16)
    expires = time.monotonic() + _ROOM_LIFETIME
    body = json.dumps({"name": room, "empty_timeout": 60, "max_participants": 2}).encode()
    admin = livekit_tokens.creation_token(config.key, config.secret)
    status, created = _http("POST", "/twirp/livekit.RoomService/CreateRoom", body,
                            {"Content-Type": "application/json", "Authorization": "Bearer " + admin})
    if status != 200:
        raise RuntimeError("LiveKit could not create the room.")
    sid = json.loads(created).get("sid")
    if not isinstance(sid, str) or not sid:
        raise RuntimeError("LiveKit did not return a room SID.")
    # Only the dispatched job receives this value. The room name is also known to the participant.
    proof = secrets.token_urlsafe(32)
    # Registered before the dispatch, so the agent's first request finds it. One open room per caller (each phone,
    # or this PC's Desktop): a new call closes that caller's previous room, so repeated session requests can't pile up
    # rooms and agent jobs (security review, 2026-12-01).
    with _rooms_lock:
        now = time.monotonic()
        replaced = [name for name, binding in _rooms.items()
                    if binding.expires <= now or _owner(binding.caller) == _owner(caller)]
        for name in replaced:
            del _rooms[name]
            _confirmed.pop(name, None)
        _rooms[room] = _Room(config, sid, identity, caller, proof, expires)
    for name in replaced:
        _close_room(config, name)
    dispatch = json.dumps({"agent_name": AGENT_NAME, "room": room, "metadata": proof}).encode()
    status, _ = _http("POST", "/twirp/livekit.AgentDispatchService/CreateDispatch", dispatch,
                      {"Content-Type": "application/json",
                       "Authorization": "Bearer " + livekit_tokens.dispatch_token(config.key, config.secret, room)})
    if status != 200:
        with _rooms_lock:
            _rooms.pop(room, None)
        _close_room(config, room)
        raise RuntimeError(f"LiveKit could not dispatch the {ASSISTANT_NAME} Live agent.")
    token = livekit_tokens.room_token(config.key, config.secret, room, identity, "Phone" if phone else "Desktop")
    address = config.address if phone else "127.0.0.1"
    return {"url": f"ws://{address}:7880", "token": token}


# A windowless parent cannot directly send Ctrl+C to a child in a different console.
_SIGNAL_CHILD = (
    "import ctypes, sys, time\n"
    "k = ctypes.windll.kernel32\n"
    "k.FreeConsole()\n"
    "if not k.AttachConsole(int(sys.argv[1])): sys.exit(1)\n"
    "if not k.SetConsoleCtrlHandler(None, True): sys.exit(1)\n"
    "if not k.GenerateConsoleCtrlEvent(0, 0): sys.exit(1)\n"
    "time.sleep(0.1)\n"
)


def _stop_child(child):
    if child.poll() is not None:
        return
    if sys.platform != "win32":  # no consoles to attach to: SIGTERM, then SIGKILL
        child.terminate()
        try:
            child.wait(timeout=8)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
        return
    try:
        _run([sys.executable, "-I", "-c", _SIGNAL_CHILD, str(child.pid)])
        child.wait(timeout=8)
    except (OSError, subprocess.SubprocessError):
        if child.poll() is None:
            child.terminate()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def _copy_log(pipe, handler):
    try:
        with pipe:
            for line in pipe:
                record = logging.LogRecord("livekit", logging.INFO, "", 0, line.rstrip(), (), None)
                handler.emit(record)
    finally:
        handler.close()


class _Job:
    """A Windows job that kills LiveKit's children when Jarvis exits, however it exits (2026-11-30: a force-killed
    Jarvis left livekit-server.exe and the agent running; the next Jarvis saw a healthy listener it didn't own and
    never offered Jarvis Live). Only the children join it, never Jarvis itself (apps Jarvis opens must survive)."""

    _CREATE_SUSPENDED = 0x4
    _KILL_ON_JOB_CLOSE = 0x2000
    _EXTENDED_LIMIT_INFORMATION = 9

    def __init__(self):
        import ctypes
        from ctypes import wintypes

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Counters(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in ("Reads", "Writes", "Others", "ReadBytes",
                                                             "WriteBytes", "OtherBytes")]

        class Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", Counters),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        self._ctypes = ctypes
        kernel = self._kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
        kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        self._ntdll = ctypes.WinDLL("ntdll")
        self._ntdll.NtResumeProcess.argtypes = (wintypes.HANDLE,)
        self._ntdll.NtResumeProcess.restype = ctypes.c_long
        self.handle = kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        info = Extended()
        info.BasicLimitInformation.LimitFlags = self._KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(self.handle, self._EXTENDED_LIMIT_INFORMATION,
                                              ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())

    def adopt(self, process):
        """Put a child started suspended into the job, then let it run (so anything it starts is in the job too).
        It is always resumed; if it can't be, it is killed rather than left frozen."""
        assigned = bool(self._kernel.AssignProcessToJobObject(self.handle, int(process._handle)))
        if self._ntdll.NtResumeProcess(int(process._handle)) != 0:
            process.kill()
            raise OSError("could not resume a LiveKit child")
        return assigned


_job_lock = threading.Lock()
_job_state = {}


def _children_job():
    """The kill-on-close job for LiveKit's children, or None when Windows won't give one (then children are only
    stopped by the supervisor, as before)."""
    with _job_lock:
        if "job" not in _job_state:
            if sys.platform != "win32":
                _job_state["job"] = None  # a Windows job object; nothing to create elsewhere
                return None
            try:
                _job_state["job"] = _Job()
            except Exception:  # noqa: BLE001 - containment is best effort
                _job_state["job"] = None
                state.audit("livekit", "job_unavailable", {})
        return _job_state["job"]


class _LoggedChild:
    def __init__(self, command, cwd, log_path, *, console=False):
        job = _children_job()
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | (_Job._CREATE_SUSPENDED if job else 0)
        startupinfo = None
        if console and sys.platform == "win32":
            # Windows gives CREATE_NEW_CONSOLE precedence over CREATE_NO_WINDOW.
            # Hide the private console so _stop_child can deliver Ctrl+C.
            flags |= getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = subprocess.SW_HIDE
        handler = RotatingFileHandler(log_path, maxBytes=2**20, backupCount=3,
                                      encoding="utf-8")
        try:
            self.process = subprocess.Popen(command, creationflags=flags, startupinfo=startupinfo,
                                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                            errors="replace", cwd=cwd)
        except BaseException:
            handler.close()
            raise
        if job:
            try:
                job.adopt(self.process)
            except BaseException:
                self.process.stdout.close()
                handler.close()
                raise
        self._reader = threading.Thread(target=_copy_log, args=(self.process.stdout, handler),
                                        daemon=True)
        try:
            self._reader.start()
        except BaseException:
            try:
                _stop_child(self.process)
            finally:
                self.process.stdout.close()
                handler.close()
            raise

    def stop(self):
        try:
            _stop_child(self.process)
        finally:
            self._reader.join()


class Supervisor:
    def __init__(self, root=None):
        self.root = state.ROOT if root is None else root
        self._thread = None
        self._stop = threading.Event()
        self._lifecycle = threading.Lock()
        self._ready_lock = threading.Lock()
        self._config = None

    def snapshot(self):
        with self._ready_lock:
            return self._config

    def _agent_python(self):
        return self.root / "livekit" / "venv" / "Scripts" / "python.exe"

    def agent_status(self):
        """Return the voice environment setup message when setup is required."""
        if enabled() and not self._agent_python().is_file():
            return f"{ASSISTANT_NAME} Live needs its voice environment"
        return None

    def _publish(self, config):
        with self._ready_lock:
            self._config = config

    def start(self):
        with self._lifecycle:
            if not enabled() or (self._thread and self._thread.is_alive()):
                return
            self._stop.clear()
            self._thread = threading.Thread(target=self._watch, name="livekit-supervisor", daemon=True)
            self._thread.start()

    def stop(self):
        with self._lifecycle:
            self._stop.set()
            if self._thread:
                self._thread.join()
                self._thread = None

    def _serve(self):
        folder = self.root / "livekit"
        exe = self.root / "engines" / "livekit-1.13.11" / "livekit-server.exe"
        if self._stop.is_set() or not enabled():
            return False
        if healthy():  # a listener already there belongs to someone else: say so once, don't adopt it
            if not getattr(self, "_reported_foreign", False):
                self._reported_foreign = True
                state.audit("livekit", "port_in_use", {})
            return False
        config = prepare(folder)
        server = _LoggedChild([str(exe), "--config", str(folder / "livekit.yaml")], folder, folder / "server.log")
        agent_python = self._agent_python()
        code_folder = Path(__file__).resolve().parent.parent
        worker = None
        worker_started = 0
        worker_retry = 0
        worker_delay = 1
        started = time.monotonic()
        try:
            while not self._stop.is_set() and enabled() and server.process.poll() is None:
                if healthy():
                    self._publish(config)
                    self._warm_once()
                    now = time.monotonic()
                    if worker is not None and worker.process.poll() is not None:
                        worker.stop()
                        worker = None
                        if now - worker_started >= 30:
                            worker_delay = 1
                        worker_retry = now + worker_delay
                        worker_delay = min(worker_delay * 2, 30)
                    if worker is None and now >= worker_retry and agent_python.is_file():
                        try:
                            worker = _LoggedChild(
                                [str(agent_python), "-m", "jarvis_live.agent", "start"],
                                code_folder, folder / "agent.log", console=True,
                            )
                        except OSError:
                            state.audit("livekit", "agent_unavailable", {})
                            worker_retry = now + worker_delay
                            worker_delay = min(worker_delay * 2, 30)
                        else:
                            worker_started = now
                elif self.snapshot() is not None or time.monotonic() - started >= 15:
                    break
                self._stop.wait(1)
        finally:
            self._publish(None)
            try:
                if worker is not None:
                    worker.stop()
            finally:
                server.stop()
        return time.monotonic() - started >= 30

    def _warm_once(self):
        """Warm the voice models once per supervisor run, in the background (never blocks the server)."""
        if getattr(self, "_warmed", False):
            return
        self._warmed = True
        threading.Thread(target=warm_up, name="jarvis-live-warmup", daemon=True).start()

    def _watch(self):
        delay = 1
        while not self._stop.is_set() and enabled():
            try:
                stable = self._serve()
            except Exception:
                stable = False
                state.audit_best_effort("livekit", "server_unavailable", {})
            if stable:
                delay = 1
            if self._stop.wait(delay):
                break
            delay = min(delay * 2, 30)


# Run after the speech models are warm (jarvis_server.live_voice adds its fixed-phrase audio here; core code never
# imports the server).
warm_hooks = []


def warm_up():
    """Right after a restart the first Jarvis Live call waited ~38 s for STT and ~30 s for TTS while the models
    loaded (2026-11-30). Load them now: one short transcription, one short synthesis, and the everyday local brain.
    Each step is optional and timed in the audit (no content); a failure only skips that step."""
    timings = {}

    def step(name, work):
        started = time.monotonic()
        try:
            work()
            timings[name] = round(time.monotonic() - started, 2)
        except Exception as error:  # noqa: BLE001 - warming is best effort
            timings[name] = "skipped: " + type(error).__name__

    def stt():
        import numpy

        from . import speech

        with speech._hear_lock:  # the same lock live speech-to-text holds
            segments, _ = speech.recognizer().transcribe(numpy.zeros(16000, dtype="float32"), language="en",
                                                         beam_size=1, vad_filter=False)
            list(segments)

    def tts():
        from . import speech

        with speech._lock:
            speech.english_wav("Ready.")
        for hook in list(warm_hooks):
            hook()

    def brain():
        import urllib.request

        from . import brain_profiles, models

        # The model a spoken turn will use: the voice profile (the everyday model unless it was changed).
        settings = state.load_settings()
        chosen = brain_profiles.resolve(settings=settings, spoken=True)
        body = json.dumps({"model": chosen.model or brain_profiles.default_model("balanced", settings),
                           "prompt": "", "stream": False, "keep_alive": chosen.keep_alive or "10m"}).encode()
        request = urllib.request.Request(models.ENDPOINT + "/api/generate", data=body, method="POST",
                                         headers={"Content-Type": "application/json"})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=120) as reply:
            reply.read()

    def turn():
        # The first model turn after a restart spent ~8 s in Python before reaching Ollama (2026-11-30): importing the
        # agent libraries (~3.5 s idle, more while the speech models load) and building the local engine.
        import openjarvis.agents  # noqa: F401

        from . import models, runtime

        models.make_engine(runtime.MODELS[0], state.load_settings().get("performance_profile", "balanced"))

    # The brain first: the speech models place themselves on the GPU (jarvis_core/gpu.py place) by the memory left.
    if power.on_battery():
        timings["brain"] = "skipped: on battery"
    else:
        step("brain", brain)
    for name, work in (("turn", turn), ("stt", stt), ("tts", tts)):
        step(name, work)
    state.audit("jarvis_live", "warmed", timings)
    return timings


_call_warm = {"at": float("-inf")}
_call_warm_lock = threading.Lock()
CALL_WARM_EVERY = 120.0


def warm_for_call():
    """A call is starting: warm the voice models again in the background (at most every 2 minutes). Overnight Ollama
    unloads the model, and the first phone call waited 22 s while speech was placed on the CPU (2026-12-01)."""
    with _call_warm_lock:
        now = time.monotonic()
        if now - _call_warm["at"] < CALL_WARM_EVERY:
            return False
        _call_warm["at"] = now
    threading.Thread(target=warm_up, name="jarvis-live-call-warmup", daemon=True).start()
    return True


supervisor = Supervisor()
