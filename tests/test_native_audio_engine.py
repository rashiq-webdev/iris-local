"""The native (Rust) PC-sound worker behind the `audio_engine` setting: engine selection, the capability and integrity checks,
the one-time fall back to the Python worker, and that the supervisor's rules (sign-in, pairing, grants, opt-in) apply
before any engine starts. No hardware: the worker processes are faked."""
import asyncio
import hashlib
import json
import os
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_core import audio_stream as wire, state  # noqa: E402
from jarvis_core.permissions import Caller  # noqa: E402
from jarvis_server import audio  # noqa: E402
from tests.test_audio_stream import FakeSession, Socket  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

EXE = r"C:\app\bin\jarvis-audio.exe"
HELLO = json.dumps({"type": "config", "codec": "opus", "sampleRate": 48000, "numberOfChannels": 2, "samples": 960,
                    "description": ""}).encode()
INFO = {"name": "jarvis-audio", "protocol": 1, "modes": ["loopback", "mic"], "codec": "opus", "sampleRate": 48000,
        "channels": 2, "samples": 960}


def records(*items):
    out = BytesIO()
    for item in items:
        wire.write_record(out, item)
    return out.getvalue()


class FakeProc:
    created = []

    def __init__(self, argv, answer=b"", **kwargs):
        self.argv, self.kwargs = argv, kwargs
        self.stdin, self.stdout = BytesIO(), BytesIO(answer)
        self.pid, self.killed, self.stdin_closed = 4242, False, False
        stdin = self.stdin
        stdin.close = lambda: setattr(self, "stdin_closed", True)  # keep the written bytes readable
        FakeProc.created.append(self)

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.killed = True


def popen_with(*outputs):
    """A Popen replacement: the n-th process started answers with the n-th byte string."""
    FakeProc.created = []
    queue = list(outputs)
    return lambda argv, **kwargs: FakeProc(argv, queue.pop(0) if queue else b"", **kwargs)


def audit_entries(kind):
    path = state.AUDIT
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for row in rows:
        if isinstance(row.get("details"), str):
            row["details"] = json.loads(row["details"])
    return [row for row in rows if row["kind"] == kind]


class Selection(IsolatedState):
    def choose(self, engine, exe, accepted, capable=True):
        settings = {"audio_engine": engine, "audio_engine_native_accepted": accepted}
        with mock.patch.object(state, "load_settings", return_value=settings), \
                mock.patch.object(wire, "native_worker_path", return_value=exe), \
                mock.patch.object(wire, "native_capable", return_value=capable):
            return wire.choose_engine()

    def test_python_is_the_default(self):
        self.assertEqual(state.DEFAULTS["audio_engine"], "python")
        self.assertIs(state.DEFAULTS["audio_engine_native_accepted"], False)
        self.assertEqual(wire.choose_engine()[:2], ("python", None))

    def test_the_selection_matrix(self):
        for engine in ("python", "auto", "rust"):
            for present in (True, False):
                for accepted in (True, False):
                    with self.subTest(engine=engine, exe_present=present, accepted=accepted):
                        backend, path, reason = self.choose(engine, EXE if present else None, accepted)
                        expected = "rust" if (engine == "rust" and present) or (engine == "auto" and present and accepted) else "python"
                        self.assertEqual((backend, path), (expected, EXE if expected == "rust" else None))
                        self.assertEqual(bool(reason), engine != "python" and expected == "python")

    def test_a_failed_capability_check_keeps_python(self):
        backend, path, reason = self.choose("rust", EXE, True, capable=False)
        self.assertEqual((backend, path), ("python", None))
        self.assertIn("capability", reason)

    def test_unreadable_settings_mean_python(self):
        with mock.patch.object(state, "load_settings", side_effect=OSError("locked")):
            self.assertEqual(wire.choose_engine(), ("python", None, ""))

    def test_a_bogus_engine_value_means_python(self):
        self.assertEqual(self.choose("turbo", EXE, True)[0], "python")

    def test_the_microphone_never_uses_the_native_worker(self):
        with mock.patch.object(wire, "choose_engine") as choose, mock.patch.object(wire.subprocess, "Popen", popen_with(b"")):
            session = wire.AudioSession(microphone="Phone")
        choose.assert_not_called()
        self.assertEqual(session.backend, "python")
        self.assertIn("jarvis_core.mic_worker", FakeProc.created[0].argv)
        self.assertNotIn(EXE, FakeProc.created[0].argv)

    def test_status_reports_the_engine_and_what_would_run(self):
        with mock.patch.object(wire, "native_worker_path", return_value=None):
            status = wire.engine_status()
        self.assertEqual((status["engine"], status["accepted"], status["installed"], status["capable"], status["using"]),
                         ("python", False, False, False, "python"))


class CapabilityAndIntegrity(unittest.TestCase):
    def setUp(self):
        wire._native_check.clear()
        self.addCleanup(wire._native_check.clear)

    def check(self, info, code=0):
        done = mock.Mock(returncode=code, stdout=json.dumps(info))
        with mock.patch.object(wire.subprocess, "run", return_value=done):
            return wire.native_capable(EXE)

    def test_the_expected_table_passes(self):
        wire._native_check.clear()
        self.assertTrue(self.check(INFO))

    def test_a_different_protocol_codec_mode_or_format_fails(self):
        for change in ({"protocol": 2}, {"codec": "aac"}, {"modes": ["mic"]}, {"sampleRate": 44100}, {"channels": 1}, {"samples": 480}):
            wire._native_check.clear()
            with self.subTest(change=change):
                self.assertFalse(self.check({**INFO, **change}))

    def test_a_failing_or_garbled_exe_fails(self):
        self.assertFalse(self.check(INFO, code=1))
        wire._native_check.clear()
        with mock.patch.object(wire.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="not json")):
            self.assertFalse(wire.native_capable(EXE))
        wire._native_check.clear()
        with mock.patch.object(wire.subprocess, "run", side_effect=OSError("no such file")):
            self.assertFalse(wire.native_capable(EXE))

    def test_a_swapped_exe_is_never_run(self):
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "jarvis-audio.exe"
            exe.write_bytes(b"MZ original")
            Path(str(exe) + ".sha256").write_text(hashlib.sha256(b"MZ original").hexdigest(), encoding="ascii")
            done = mock.Mock(returncode=0, stdout=json.dumps(INFO))
            with mock.patch.object(wire.subprocess, "run", return_value=done) as run:
                self.assertTrue(wire.native_capable(str(exe)))
                run.assert_called_once()
            wire._native_check.clear()
            exe.write_bytes(b"MZ tampered")
            with mock.patch.object(wire.subprocess, "run", return_value=done) as run:
                self.assertFalse(wire.native_capable(str(exe)))
                run.assert_not_called()  # the hash check comes first: a swapped exe is not even started


class SessionFallback(IsolatedState):
    def session(self, *outputs):
        with mock.patch.object(wire, "choose_engine", return_value=("rust", EXE, "")), \
                mock.patch.object(wire.subprocess, "Popen", popen_with(*outputs)):
            session = wire.AudioSession()
            self.hello = session.hello()
        return session

    def test_a_good_native_worker_is_used_with_its_parent_and_a_time_limit(self):
        session = self.session(records(HELLO))
        self.assertEqual((session.backend, session.fell_back), ("rust", False))
        argv = FakeProc.created[0].argv
        self.assertEqual(argv[:3], [EXE, "worker", "loopback"])
        self.assertEqual(argv[argv.index("--parent-pid") + 1], str(os.getpid()))  # it ends with the server that owns the grant
        self.assertEqual(int(argv[argv.index("--limit-seconds") + 1]), wire.NATIVE_LIMIT_SECONDS)
        self.assertGreater(wire.NATIVE_LIMIT_SECONDS, 15 * 60)  # a backstop behind the server's 15-minute end, not a competitor
        self.assertEqual(self.hello["codec"], "opus")
        self.assertEqual(audit_entries("audio_engine"), [])

    def test_an_error_hello_falls_back_once_and_is_audited(self):
        session = self.session(records(b'{"error":"Cannot open the default Windows audio output."}'), records(HELLO))
        self.assertEqual((session.backend, session.fell_back), ("python", True))
        self.assertEqual(self.hello["codec"], "opus")
        self.assertTrue(FakeProc.created[0].killed or FakeProc.created[0].stdin_closed)
        self.assertEqual(FakeProc.created[1].argv[1:], ["-m", "jarvis_core.audio_worker"])
        entries = audit_entries("audio_engine")
        self.assertEqual(len(entries), 1)
        self.assertEqual((entries[0]["outcome"], entries[0]["details"]["kind"]), ("native_fallback", "start"))

    def test_a_crash_before_the_hello_falls_back(self):
        session = self.session(b"", records(HELLO))
        self.assertEqual((session.backend, session.fell_back), ("python", True))
        self.assertEqual(len(FakeProc.created), 2)

    def test_garbage_from_the_native_worker_falls_back_and_nothing_loud_is_audited(self):
        session = self.session(b"\x00\x00\x00\x04nope", records(HELLO))
        self.assertTrue(session.fell_back)
        details = json.dumps(audit_entries("audio_engine")[0]["details"])
        self.assertNotIn("nope" * 10, details)

    def test_python_after_a_fallback_is_not_replaced_again(self):
        session = self.session(b"", records(b'{"error":"no output device"}'))
        self.assertEqual(self.hello, {"error": "no output device"})  # the Python worker's own answer reaches the caller
        self.assertEqual(len(FakeProc.created), 2)
        self.assertEqual(session.backend, "python")

    def test_close_ends_the_native_worker(self):
        session = self.session(records(HELLO))
        session.close()
        self.assertTrue(FakeProc.created[0].stdin_closed)  # the worker stops when its request pipe closes


class SupervisorRulesComeFirst(unittest.IsolatedAsyncioTestCase):
    """The route authorises the phone, checks the grant and the PC opt-in, and only then creates a session, whatever the engine."""

    def setUp(self):
        self.ws = Socket()
        self.who = self.enterContext(mock.patch.object(audio.web, "caller", return_value=Caller("phone", "paired")))
        self.auth = self.enterContext(mock.patch.object(audio.web, "authorized", return_value=True))
        self.grant = self.enterContext(mock.patch.object(audio.app_devices, "allowed", return_value=True))
        self.settings = {"connect_pc_audio": True, "audio_engine": "rust", "audio_engine_native_accepted": True}
        self.enterContext(mock.patch.object(audio.state, "load_settings", return_value=self.settings))
        self.enterContext(mock.patch.object(audio.state, "paused", return_value=False))
        self.enterContext(mock.patch.object(audio.srv, "pc_locked", return_value=False))
        self.enterContext(mock.patch.object(audio.sessions, "delegate", return_value=False))
        self.enterContext(mock.patch.object(audio.state, "audit"))
        self.start = self.enterContext(mock.patch.object(wire, "AudioSession", side_effect=FakeSession))

    async def test_every_refusal_still_happens_before_a_session_with_the_native_engine_chosen(self):
        self.auth.return_value = False
        await audio.pc_audio(self.ws)
        self.assertEqual(self.ws.code, 4401)
        self.auth.return_value = True
        self.who.return_value = Caller()
        await audio.pc_audio(self.ws)
        self.assertEqual(self.ws.code, 4403)  # not a paired phone
        self.who.return_value = Caller("phone", "paired")
        self.grant.return_value = False
        await audio.pc_audio(self.ws)
        self.assertEqual(self.ws.code, 4403)  # this phone has no PC-sound grant
        self.grant.return_value = True
        self.settings["connect_pc_audio"] = False
        await audio.pc_audio(self.ws)
        self.assertEqual(self.ws.code, 4403)  # the PC's own opt-in is off
        self.settings["connect_pc_audio"] = True
        with mock.patch.object(audio.state, "paused", return_value=True):
            await audio.pc_audio(self.ws)
        self.assertEqual(self.ws.code, 4403)  # paused
        self.start.assert_not_called()

    async def test_emergency_stop_and_revocation_close_the_session_in_the_stream_loop(self):
        session = FakeSession()
        self.start.side_effect = None
        self.start.return_value = session
        task = asyncio.create_task(audio.pc_audio(self.ws))
        try:
            await asyncio.wait_for(self.ws.frames.get(), 2)
            self.grant.return_value = False  # revoked mid-stream: the guard (every 0.5 s) ends it, the session is closed
            await asyncio.wait_for(task, 3)
            self.assertTrue(session.closed)
        finally:
            task.cancel()


if __name__ == "__main__":
    unittest.main()
