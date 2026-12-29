"""Bounded IPC for one PC-sound listener. The worker returns only the next live packet."""
import json
import os
from pathlib import Path
import struct
import subprocess

from .video_stream import console_python

RATE = 48000
SEQ = struct.Struct(">I")
LENGTH = struct.Struct(">I")
MAX_RECORD = 8192
MIC_LIMIT_SECONDS = None  # no time limit (owner decision 2026-12-20); a number of seconds would end the session after that long
# Packets in flight (20 ms each), including those decoded and scheduled for playback on the phone. 16 covers the
# phone's 120 ms playback cushion plus a ~100-200 ms round trip through the Tailscale relay: with 6 the worker
# discarded ~40% of the audio on the owner's phone (30 of 50 packets/s arrived, 2026-12-01) and it sounded unclear.
WINDOW = 16
# How long one step of a live stream (a permission check, one packet or picture to the phone, the next one from the worker) may
# take before the stream ends. It was 0.2 to 2 seconds, and one busy moment of the PC or the Wi-Fi ended the owner's microphone
# after 97 to 555 seconds (2026-12-26). Waiting is safe: nothing is sent without a check that has just passed, and the worker
# discards what nobody asked for, so no old sound is played afterwards.
PATIENCE_SECONDS = 10
ACK_SECONDS = 15      # no answer from the phone for this long: it is gone, and the next listener may start


def write_record(pipe, data):
    if len(data) > MAX_RECORD:
        raise ValueError("Oversized audio record")
    pipe.write(LENGTH.pack(len(data)) + data)
    pipe.flush()


def read_record(pipe):
    def exact(size):
        parts = bytearray()
        while len(parts) < size:
            part = pipe.read(size - len(parts))
            if not part:
                raise EOFError("PC sound worker stopped")
            parts.extend(part)
        return bytes(parts)

    size, = LENGTH.unpack(exact(LENGTH.size))
    if size > MAX_RECORD:
        raise ValueError("Oversized audio record")
    return exact(size)


NATIVE_PROTOCOL = 1  # jarvis-audio `info` must report this protocol and the "loopback" mode
NATIVE_LIMIT_SECONDS = None  # no time limit (owner decision 2026-12-20); the worker still ends with its parent process


def native_worker_path():
    """The native (Rust) audio worker exe, or None: <app>/bin/jarvis-audio.exe in the installed layout, else the development
    build at <project>/native/target/release/jarvis-audio.exe."""
    root = Path(__file__).resolve().parents[1]
    for candidate in (root / "bin" / "jarvis-audio.exe", root / "native" / "target" / "release" / "jarvis-audio.exe"):
        if candidate.is_file():
            return str(candidate)
    return None


_native_check = {}  # exe -> (stamp, verdict): re-checked when the file's size or modified time changes


def _installed_layout(exe):
    """True for an exe in a `bin` folder (what the installer lays down); the development build is native/target/release."""
    return Path(exe).parent.name.casefold() == "bin"


def _stamp(exe):
    """(size, mtime_ns) of the exe and its sidecar: a change in either means the earlier verdict no longer applies."""
    def one(path):
        try:
            info = os.stat(path)
            return (info.st_size, info.st_mtime_ns)
        except OSError:
            return None

    return (one(exe), one(str(exe) + ".sha256"))


def _hash_matches(exe):
    """An installed exe ships with a .sha256 sidecar and must match it (a swapped or damaged exe is never run). An installed
    exe WITHOUT that file is refused: nothing says what it should be. A development build has no such file and is checked
    only by its capability probe (same rule as the video worker)."""
    import hashlib

    sidecar = Path(str(exe) + ".sha256")
    if not sidecar.is_file():
        return not _installed_layout(exe)
    try:
        return hashlib.sha256(Path(exe).read_bytes()).hexdigest() == sidecar.read_text(encoding="ascii").strip().lower()
    except OSError:
        return False


def native_capable(exe):
    """Capability check per exe: integrity, it starts, and `info` reports this protocol, Opus and the loopback mode. The
    verdict is kept only while the exe's size and modified time are unchanged, so a file replaced later is checked again."""
    stamp = _stamp(exe)
    cached = _native_check.get(exe)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    verdict = False
    if _hash_matches(exe):
        try:
            done = subprocess.run([exe, "info"], capture_output=True, timeout=10, text=True,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            info = json.loads(done.stdout) if done.returncode == 0 else None
            verdict = bool(isinstance(info, dict) and info.get("protocol") == NATIVE_PROTOCOL
                           and info.get("codec") == "opus" and "loopback" in info.get("modes", [])
                           and (info.get("sampleRate"), info.get("channels"), info.get("samples")) == (RATE, 2, 960))
        except (OSError, ValueError, TypeError, subprocess.SubprocessError):
            verdict = False
    _native_check[exe] = (stamp, verdict)
    return verdict


def choose_engine():
    """(backend, exe, reason) for a new PC-sound session. Python unless the owner chose the native worker and its checks
    pass. `auto` also needs the owner's acceptance flag. Only PC sound can use it: the microphone and Talk through PC
    stay on the Python workers (notice, echo cancellation)."""
    try:
        from . import state

        settings = state.load_settings()
        engine = settings.get("audio_engine", "python")
        accepted = bool(settings.get("audio_engine_native_accepted", False))
    except Exception:  # noqa: BLE001 - unreadable settings: the default engine
        return "python", None, ""
    if engine not in ("rust", "auto"):
        return "python", None, ""
    exe = native_worker_path()
    if exe is None:
        return "python", None, "the native audio worker is not installed"
    if engine == "auto" and not accepted:
        return "python", None, "the native audio worker is not yet accepted by the owner"
    if not native_capable(exe):
        return "python", None, "the native audio worker failed its capability check"
    return "rust", exe, ""


def engine_status():
    """What Settings shows: the chosen engine, the acceptance flag, whether the exe is there and passes its checks, and
    which worker a new PC-sound session would really use."""
    from . import state

    settings = state.load_settings()
    exe = native_worker_path()
    backend, _, why = choose_engine()
    return {"engine": settings.get("audio_engine", "python"),
            "accepted": bool(settings.get("audio_engine_native_accepted", False)),
            "installed": exe is not None, "capable": bool(exe and native_capable(exe)),
            "using": backend, "reason": why}


class AudioSession:
    def __init__(self, *, microphone=None):
        self.microphone = microphone
        self.fell_back = False
        # Whoever creates a session has already authorised it (grant, visible notice, session limit are the caller's job);
        # the engine only decides which process captures and encodes. The microphone is always the Python worker.
        self.backend, exe, self.reason = ("python", None, "") if microphone is not None else choose_engine()
        self.process = self._start(self.backend, exe)

    def _start(self, backend, exe):
        cwd = Path(__file__).resolve().parents[1]
        if backend == "rust":
            argv = [exe, "worker", "loopback", "--parent-pid", str(os.getpid())]
            if NATIVE_LIMIT_SECONDS is not None:
                argv += ["--limit-seconds", str(NATIVE_LIMIT_SECONDS)]
        else:
            worker = (["jarvis_core.audio_worker"] if self.microphone is None else ["jarvis_core.mic_worker", self.microphone])
            argv = [console_python(), "-m", *worker]
        return subprocess.Popen(argv, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def _fall_back(self, kind, reason):
        """Replace a native worker that failed before delivering its hello with the Python worker (once per session). Nothing
        is weakened: the caller's authorisation and limits are unchanged, and the audit records why (never content)."""
        try:
            from . import state

            state.audit("audio_engine", "native_fallback", {"kind": kind, "reason": str(reason)[:160]})
        except Exception:  # noqa: BLE001 - the audit must never break the stream
            pass
        self.close()
        self.fell_back, self.backend = True, "python"
        self.process = self._start("python", None)

    def hello(self):
        if self.backend != "rust":
            return json.loads(read_record(self.process.stdout))
        try:
            hello = json.loads(read_record(self.process.stdout))
            if not isinstance(hello, dict) or "error" in hello or hello.get("codec") != "opus":
                raise ValueError(hello.get("error", "unexpected hello") if isinstance(hello, dict) else "unexpected hello")
        except (EOFError, ValueError, OSError) as error:
            self._fall_back("start", error)
            return json.loads(read_record(self.process.stdout))
        return hello

    def next(self):
        self.process.stdin.write(b"N")
        self.process.stdin.flush()
        return read_record(self.process.stdout)

    def close(self):
        proc = self.process
        try:
            proc.stdin.close()  # Also stops a worker waiting for the next request.
        except OSError:
            pass
        try:
            proc.wait(timeout=0.4)
        except subprocess.TimeoutExpired:
            # Windows venv executables can launch a second interpreter.
            import psutil

            try:
                for child in reversed(psutil.Process(proc.pid).children(recursive=True)):
                    try:
                        child.kill()
                    except psutil.NoSuchProcess:
                        pass
            except psutil.NoSuchProcess:
                pass
            finally:
                proc.kill()
                proc.wait(timeout=2)
        finally:
            proc.stdout.close()
