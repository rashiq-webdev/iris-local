"""The native (Rust) video worker behind the `video_engine` setting: engine selection, the one-time fallback to the
Python worker, and (where the exe, Desktop Duplication and a hardware encoder exist) protocol conformance of the real
exe through VideoSession. Nothing here touches the owner's real data (IsolatedState) or restarts anything."""
import sys as _sys
import unittest as _unittest

if _sys.platform != "win32":
    raise _unittest.SkipTest("Windows-only feature: not available on Linux yet (see docs/linux/LINUX_SUPPORT.md)")
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import state, video_stream  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402
from tests.test_video_stream import decode_from  # noqa: E402

FAKE_EXE = r'''
import json, struct, sys
mode = sys.argv[1]
def send(header, payload=b""):
    header = {**header, "size": len(payload)}
    data = json.dumps(header).encode()
    sys.stdout.buffer.write(struct.pack(">I", len(data)) + data + payload); sys.stdout.buffer.flush()
if mode == "die":
    sys.exit(3)
served = 0
for line in sys.stdin:
    request = json.loads(line)
    if request["op"] == "stop":
        break
    if request["op"] != "next":
        continue
    served += 1
    if mode == "error":
        send({"type": "error", "message": "cannot establish the identity of monitor 0"})
    elif mode == "idle-then-error":
        send({"type": "idle", "reopen": True} if served == 1 else {"type": "error", "message": "late"})
    elif mode == "frame-then-error":
        send({"type": "frame", "key": True, "codec": "avc1.640028", "w": 2, "h": 2, "encoder": "fake", "capture": "dxgi"}, b"x") if served == 1 else send({"type": "error", "message": "after a frame"})
    elif mode.startswith("frame-then-") and served == 1:
        send({"type": "frame", "key": True, "codec": "avc1.640028", "w": 2, "h": 2, "encoder": "fake", "capture": "dxgi"}, b"x")
    elif mode == "frame-then-die":
        sys.exit(5)
    elif mode == "frame-then-huge":                      # a length no worker would send
        sys.stdout.buffer.write(b"\xff\xff\xff\xff"); sys.stdout.buffer.flush()
    elif mode == "frame-then-notjson":
        sys.stdout.buffer.write(struct.pack(">I", 3) + b"xyz"); sys.stdout.buffer.flush()
    elif mode == "frame-then-badsize":
        data = json.dumps({"type": "frame", "size": 99999999999}).encode()
        sys.stdout.buffer.write(struct.pack(">I", len(data)) + data); sys.stdout.buffer.flush()
    elif mode == "frame-then-truncated":                 # the header promises 100 bytes, 3 arrive, then the pipe ends
        data = json.dumps({"type": "frame", "size": 100}).encode()
        sys.stdout.buffer.write(struct.pack(">I", len(data)) + data + b"abc"); sys.stdout.buffer.flush()
        sys.exit(0)
    elif mode == "frame-then-hang":
        import time
        time.sleep(120)
'''


class NativeIsolated(IsolatedState):
    """IsolatedState plus a clean native-failure circuit breaker (it is module state: fallbacks in one test must never
    trip the breaker for the next)."""

    def setUp(self):
        super().setUp()
        video_stream._native_failures.clear()  # noqa: SLF001
        self.addCleanup(video_stream._native_failures.clear)  # noqa: SLF001


def audit_entries(kind):
    path = state.AUDIT
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for row in rows:  # details are stored as a JSON string (state.mask)
        if isinstance(row.get("details"), str):
            row["details"] = json.loads(row["details"])
    return [row for row in rows if row["kind"] == kind]


class EngineSelection(NativeIsolated):
    def choose(self, engine, exe, accepted, capable=True, **kwargs):
        settings = {"video_engine": engine, "video_engine_native_accepted": accepted}
        with mock.patch.object(state, "load_settings", return_value=settings), \
                mock.patch.object(video_stream, "native_worker_path", return_value=exe), \
                mock.patch.object(video_stream, "native_capable", return_value=capable):
            return video_stream.choose_engine(**kwargs)

    def test_the_selection_matrix(self):
        exe = r"C:\app\bin\jarvis-video.exe"
        for engine in ("python", "auto", "rust"):
            for present in (True, False):
                for accepted in (True, False):
                    with self.subTest(engine=engine, exe_present=present, accepted=accepted):
                        backend, path, reason = self.choose(engine, exe if present else None, accepted)
                        expected = "rust" if (engine == "rust" and present) or (engine == "auto" and present and accepted) else "python"
                        self.assertEqual(backend, expected)
                        self.assertEqual(path, exe if expected == "rust" else None)
                        if engine == "python":
                            self.assertEqual(reason, "")           # the default engine needs no explanation
                        elif expected == "python":
                            self.assertTrue(reason)                # wanted but not used: there is a reason to log
        self.assertIn("not installed", self.choose("rust", None, True)[2])
        self.assertIn("not yet accepted", self.choose("auto", "x.exe", False)[2])

    def test_a_failed_capability_check_means_python(self):
        for engine in ("rust", "auto"):
            backend, _, reason = self.choose(engine, "x.exe", True, capable=False)
            self.assertEqual(backend, "python")
            self.assertIn("capability", reason)

    def test_synthetic_and_extra_arguments_force_python_without_reading_settings(self):
        with mock.patch.object(state, "load_settings", side_effect=AssertionError("settings read")):
            self.assertEqual(video_stream.choose_engine(synthetic=True)[0], "python")
            self.assertEqual(video_stream.choose_engine(extra=("--stall",))[0], "python")

    def test_unreadable_settings_and_unknown_engines_mean_python(self):
        with mock.patch.object(state, "load_settings", side_effect=OSError("locked")):
            self.assertEqual(video_stream.choose_engine()[0], "python")
        self.assertEqual(self.choose("turbo", "x.exe", True)[0], "python")

    def test_the_defaults_are_python_and_not_accepted(self):
        self.assertEqual(state.DEFAULTS["video_engine"], "python")
        self.assertIs(state.DEFAULTS["video_engine_native_accepted"], False)

    def test_the_worker_path_helper_looks_in_the_installed_and_development_places(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            dev = root / "native" / "target" / "release"
            dev.mkdir(parents=True)
            (dev / "jarvis-video.exe").write_bytes(b"MZ")
            fake_module = root / "jarvis_core" / "video_stream.py"
            fake_module.parent.mkdir()
            with mock.patch.object(video_stream, "__file__", str(fake_module)):
                self.assertEqual(Path(video_stream.native_worker_path()).resolve(), (dev / "jarvis-video.exe").resolve())
                (root / "bin").mkdir()
                (root / "bin" / "jarvis-video.exe").write_bytes(b"MZ")
                self.assertEqual(Path(video_stream.native_worker_path()).resolve(), (root / "bin" / "jarvis-video.exe").resolve())
                (root / "bin" / "jarvis-video.exe").unlink()
                (dev / "jarvis-video.exe").unlink()
                self.assertIsNone(video_stream.native_worker_path())


class FakeNativeBase(NativeIsolated):
    """VideoSession with a fake "native" worker (a Python script) and the synthetic Python worker as the fallback."""

    def setUp(self):
        super().setUp()
        self.script = self.root / "fake_native.py"
        self.script.write_text(FAKE_EXE, encoding="utf-8")
        self.commands = []
        original = video_stream.VideoSession._command
        test = self

        def command(session, backend):
            real = original(session, backend)
            test.commands.append((backend, real))
            if backend == "rust":
                return [sys.executable, str(test.script), test.mode]
            return [*real, "--synthetic"]                      # the real Python worker, on a synthetic picture

        for patch in (mock.patch.object(video_stream.VideoSession, "_command", command),
                      mock.patch.object(video_stream, "choose_engine", lambda synthetic=False, extra=(): ("rust", "fake.exe", ""))):
            patch.start()
            self.addCleanup(patch.stop)
        self.sessions = []

    def session(self, mode, **kwargs):
        self.mode = mode
        session = video_stream.VideoSession(0, "balanced", **kwargs)
        self.sessions.append(session)
        self.addCleanup(session.close)
        return session


class Fallback(FakeNativeBase):
    def test_an_error_on_the_first_frame_restarts_with_the_python_worker_keeping_identify(self):
        session = self.session("error", identify=True)
        self.assertEqual(session.backend, "rust")
        session.set_profile("low")
        header, payload = session.next(key=False)
        self.assertEqual((header["type"], header["key"], session.backend), ("frame", True, "python"))
        self.assertTrue(payload)
        backend, args = self.commands[-1]
        self.assertEqual(backend, "python")
        self.assertIn("--identify-output", args)                   # identity stays on in the fallback
        self.assertEqual(args[args.index("jarvis_core.video_worker") + 1:][:2], ["0", "low"])  # same monitor, current profile
        entries = audit_entries("video_engine")
        self.assertEqual([e["outcome"] for e in entries], ["native_fallback"])
        details = entries[0]["details"]
        self.assertEqual(details["kind"], "error")
        self.assertIn("identity", details["reason"])
        self.assertEqual(set(details), {"kind", "reason", "monitor", "identify"})   # no frame or screen content
        self.assertIs(details["identify"], True)

    def test_a_worker_that_dies_on_the_first_frame_is_replaced_too(self):
        session = self.session("die")
        header, _ = session.next(key=True)
        self.assertEqual((header["type"], session.backend), ("frame", "python"))
        self.assertEqual(audit_entries("video_engine")[0]["details"]["kind"], "exit")
        self.assertNotIn("--identify-output", self.commands[-1][1])

    def test_an_idle_answer_is_not_a_frame_so_a_later_error_still_falls_back(self):
        session = self.session("idle-then-error")
        self.assertEqual(session.next()[0]["type"], "idle")
        self.assertEqual(session.backend, "rust")
        self.assertEqual(session.next()[0]["type"], "frame")
        self.assertEqual(session.backend, "python")

    def test_after_a_delivered_frame_an_error_is_not_hidden_by_a_fallback(self):
        session = self.session("frame-then-error")
        self.assertEqual(session.next(key=True)[0]["type"], "frame")
        header, _ = session.next()
        self.assertEqual((header["type"], header["message"], session.backend), ("error", "after a frame", "rust"))
        self.assertEqual(audit_entries("video_engine"), [])

    def test_the_fallback_happens_once_and_keeps_the_viewer_slot(self):
        session = self.session("error")
        session.next()
        self.assertTrue(session._fell_back)
        self.assertFalse(session._can_fall_back())
        others = [self.session("error") for _ in range(video_stream.MAX_VIEWERS - 1)]
        with self.assertRaises(RuntimeError):                       # the slot of the fallen-back session is still held
            video_stream.VideoSession(0, "low", synthetic=True)
        self.assertEqual(len(others), video_stream.MAX_VIEWERS - 1)
        session.close()
        self.assertIsNotNone(session.process.poll())

    def test_a_native_worker_that_cannot_start_falls_back_at_construction(self):
        real = video_stream.VideoSession._spawn
        calls = []

        def spawn(session):
            calls.append(session.backend)
            if session.backend == "rust":
                raise OSError("not a valid Win32 application")
            return real(session)

        with mock.patch.object(video_stream.VideoSession, "_spawn", spawn):
            session = self.session("error")
        self.assertEqual((session.backend, calls), ("python", ["rust", "python"]))
        self.assertEqual(audit_entries("video_engine")[0]["details"]["kind"], "start")
        self.assertEqual(session.next()[0]["type"], "frame")


class MidStreamRecovery(FakeNativeBase):
    """The native worker dies, hangs or sends garbage AFTER frames were delivered: one visible, audited fallback to the
    Python worker (a keyframe follows), no zombie, and the circuit breaker stops a start-fail-start cycle."""

    def recovered(self, mode, **next_options):
        session = self.session(mode)
        self.assertEqual(session.next(key=True)[0]["type"], "frame")
        self.assertEqual((session.backend, session.fallback_reason), ("rust", ""))
        old = session.process
        header, payload = session.next(**next_options)
        self.assertEqual((header["type"], header["key"], session.backend), ("frame", True, "python"))
        self.assertTrue(payload)
        self.assertIsNotNone(old.poll())                           # the failed worker is gone: no zombie
        entries = audit_entries("video_engine")
        self.assertEqual([e["outcome"] for e in entries], ["native_fallback"])
        self.assertEqual(entries[0]["details"]["kind"], "exit_midstream")
        self.assertTrue(session.fallback_reason.startswith("exit_midstream: "))   # what the viewer's stats show
        self.assertFalse(session._can_recover())                   # once per session: bounded
        return session

    def test_a_worker_that_dies_after_a_frame_is_replaced(self):
        self.recovered("frame-then-die")

    def test_garbage_from_the_worker_is_replaced_not_trusted(self):
        for mode in ("frame-then-huge", "frame-then-notjson", "frame-then-badsize", "frame-then-truncated"):
            with self.subTest(mode=mode):
                self.setUp_clean()
                self.recovered(mode).close()

    def test_a_hung_worker_is_killed_and_replaced_within_the_timeout(self):
        started = time.monotonic()
        session = self.recovered("frame-then-hang", timeout=1.0)
        self.assertLess(time.monotonic() - started, 20)
        self.assertEqual(session.next()[0]["type"], "frame")      # and the stream goes on

    def test_the_second_failure_in_a_session_is_not_hidden(self):
        session = self.recovered("frame-then-die")
        session.process.kill()
        session.process.wait(5)
        with self.assertRaises((EOFError, OSError)):
            session.next()
        self.assertEqual(len(audit_entries("video_engine")), 1)   # no second restart: the viewer falls back to tiles

    def test_the_viewer_slot_is_released_after_the_recovered_session_closes(self):
        session = self.recovered("frame-then-die")
        session.close()
        again = video_stream.VideoSession(0, "low", synthetic=True)
        again.close()

    def test_the_breaker_trips_after_three_failures_and_recovers_after_the_window(self):
        settings = {"video_engine": "rust", "video_engine_native_accepted": True}
        self.assertEqual(self.pick(settings)[0], "rust")
        now = time.monotonic()
        video_stream._native_failures.extend([now - 5, now - 4, now - 3])  # noqa: SLF001
        backend, exe, reason = self.pick(settings)
        self.assertEqual((backend, exe), ("python", None))
        self.assertIn("3 times", reason)                           # the reason is visible in Settings and the log
        video_stream._native_failures.clear()                      # noqa: SLF001
        video_stream._native_failures.extend([now - 700, now - 650, now - 640])  # noqa: SLF001
        self.assertEqual(self.pick(settings)[0], "rust")

    def pick(self, settings):
        real = self.real_choose
        with mock.patch.object(state, "load_settings", return_value=settings), \
                mock.patch.object(video_stream, "native_worker_path", return_value="x.exe"), \
                mock.patch.object(video_stream, "native_capable", return_value=True):
            return real(False, ())

    def setUp(self):
        self.real_choose = video_stream.choose_engine               # before Fallback.setUp replaces it
        super().setUp()

    def setUp_clean(self):
        video_stream._native_failures.clear()                       # noqa: SLF001
        with open(state.AUDIT, "w", encoding="utf-8"):
            pass


class NoExecutable(NativeIsolated):
    def test_no_exe_means_python_and_the_reason_is_logged(self):
        settings = {"video_engine": "rust", "video_engine_native_accepted": True}
        original = video_stream.VideoSession._command

        def command(session, backend):
            return [*original(session, backend), "--synthetic"]

        with mock.patch.object(state, "load_settings", return_value=settings), \
                mock.patch.object(video_stream, "native_worker_path", return_value=None), \
                mock.patch.object(video_stream.VideoSession, "_command", command):
            session = video_stream.VideoSession(0, "low")
            try:
                self.assertEqual(session.backend, "python")
                self.assertEqual(session.next(key=True)[0]["type"], "frame")
            finally:
                session.close()
        log = (state.ROOT / "video-worker.log").read_text(encoding="utf-8", errors="replace")
        self.assertIn("using the Python worker: the native video worker is not installed", log)


EXE = video_stream.native_worker_path()


@unittest.skipUnless(EXE, "the native worker is not built (cargo build --release in native/)")
class RealExecutable(NativeIsolated):
    def test_the_profile_table_and_sizes_match_python(self):
        table = json.loads(subprocess.run([EXE, "profiles"], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(table, {name: list(values) for name, values in video_stream.PROFILES.items()})
        grid = [(w, h, longest) for w in (640, 1001, 1280, 1366, 1920, 2560, 3440, 3840) for h in (360, 563, 720, 768, 1080, 1440, 2160)
                for longest in (960, 1280, 1920)]
        out = json.loads(subprocess.run([EXE, "sizes", *[f"{w},{h},{n}" for w, h, n in grid]], capture_output=True, text=True, check=True).stdout)
        self.assertEqual(out, [list(video_stream.scaled_size(w, h, n)) for w, h, n in grid])

    def test_codec_strings_match_python_on_sps_bytes(self):
        # The Rust unit test uses these same bytes and expectations; here Python itself is asked.
        samples = {
            # SPS NAL units this worker produced on this PC (Quick Sync): 1080p, 720p and 540p keyframes
            bytes.fromhex("00000001" "27640028ac2b403c0113f2e02810000003001000000303ce840016e300005b8d8bdef83b438654"): "avc1.640028",
            bytes.fromhex("00000001" "2764001fac2b402802dd80a040000003004000000f3a100098900009896af7be0ed0e195"): "avc1.64001F",
            bytes.fromhex("00000001" "2764001fac2b407808bf780a040000030004000003007ba10036e00036eeaf7be0ed0e1950"): "avc1.64001F",
            bytes([0, 0, 0, 1, 0x67, 0x64, 0x00, 0x28, 0xAC, 0xD9]): "avc1.640028",
            bytes([0, 0, 1, 0x67, 0x42, 0xC0, 0x1F, 0xDA]): "avc1.42C01F",
            bytes([0, 0, 0, 1, 0x67, 0x64, 0x00, 0x33, 1]): "avc1.640033",
            bytes([0, 0, 0, 1, 0x67, 0x4d, 0x40, 0x1e, 1, 2]): "avc1.4D401E",
        }
        for data, expected in samples.items():
            self.assertEqual(video_stream.codec_string(data), expected)
        self.assertIsNone(video_stream.codec_string(bytes([0, 0, 0, 1, 0x65, 0x88, 0x80])))

    def test_the_display_diagnostic_matches_what_python_reads(self):
        from jarvis_core import display_topology as topology

        rust = json.loads(subprocess.run([EXE, "display-info"], capture_output=True, text=True, check=True).stdout)
        python = video_stream.monitors(devices=True)
        self.assertEqual([(m["index"], m["x"], m["y"], m["w"], m["h"], m["primary"], m["device"], m["dpi"]) for m in rust["monitors"]],
                         [(m["index"], m["x"], m["y"], m["w"], m["h"], m["primary"], m["device"], m["dpi"]) for m in python])
        generation = video_stream._display_generation()  # noqa: SLF001
        if generation is not None:
            self.assertIn(rust["generation"], (generation, video_stream._display_generation()))  # noqa: SLF001
        paths, modes = topology.query()
        expected = []
        for path in paths:
            source = modes[path.sourceInfo.modeInfoIdx].mode.sourceMode
            expected.append((topology._source_name(path.sourceInfo), [source.position.x, source.position.y, source.width, source.height],  # noqa: SLF001
                             topology._target_name(path.targetInfo)[1].casefold()))  # noqa: SLF001
        self.assertEqual([(p["source"], p["rect"], p["target"]) for p in rust["paths"]], expected)

    def start(self, identify):
        settings = {"video_engine": "rust", "video_engine_native_accepted": True}
        with mock.patch.object(state, "load_settings", return_value=settings):
            return video_stream.VideoSession(0, "balanced", identify=identify)

    def frames(self, session, count=6):
        found, deadline = [], time.monotonic() + 30
        while len(found) < count and time.monotonic() < deadline:
            header, payload = session.next(key=not found)
            if header["type"] == "frame":
                found.append((header, payload))
            elif header["type"] == "error":
                break
        return found

    def test_frames_through_video_session_decode_and_close_kills_the_worker(self):
        session = self.start(identify=False)
        try:
            self.assertEqual(session.backend, "rust")
            found = self.frames(session, 1)
            if session._fell_back or not found:
                self.skipTest("no usable Desktop Duplication / hardware encoder here (the session fell back to Python)")
            header, payload = found[0]
            self.assertTrue(header["key"])
            self.assertTrue(header["codec"].startswith("avc1."))
            self.assertEqual((header["capture"], session.backend), ("dxgi", "rust"))
            self.assertNotIn("capture_target", header)                    # only with identify
            self.assertEqual(header["codec"], video_stream.codec_string(payload))
            frames = decode_from([payload])
            self.assertEqual((frames[0].width, frames[0].height), (header["w"], header["h"]))
            stages = session.timings.snapshot()["stages_ms"]
            for stage in ("capture", "convert_scale", "change_check", "encode"):
                self.assertGreaterEqual(stages[stage]["samples"], 1, stage)
        finally:
            session.close()
        self.assertIsNotNone(session.process.poll())

    def test_sixty_frames_with_a_forced_key_and_a_profile_change_all_decode(self):
        motion = subprocess.Popen([sys.executable, str(PROJECT / "scripts" / "motion_window.py"), "14"])
        try:
            time.sleep(2.5)
            session = self.start(identify=False)
            try:
                packets, sizes, keys, plan = [], [], [], 0
                deadline = time.monotonic() + 40
                while len(packets) < 60 and time.monotonic() < deadline:
                    if len(packets) == 20 and plan == 0:
                        plan = 1
                        key = True                       # a forced keyframe in the middle of the stream
                    elif len(packets) == 40 and plan == 1:
                        plan = 2
                        session.set_profile("low")        # and a profile change: the next frame is a keyframe
                        key = False
                    else:
                        key = not packets
                    header, payload = session.next(key=key)
                    if header["type"] == "error":
                        break
                    if header["type"] == "frame":
                        packets.append(payload)
                        sizes.append((header["w"], header["h"]))
                        keys.append(header["key"])
                if session._fell_back or len(packets) < 60:  # noqa: SLF001
                    self.skipTest("no usable Desktop Duplication / hardware encoder here")
                self.assertEqual(session.backend, "rust")
                self.assertTrue(keys[0] and keys[20] and keys[40])
                self.assertEqual(sizes[39], sizes[0])
                self.assertEqual(sizes[40], (1280, 720))
                self.assertNotEqual(sizes[40], sizes[0])
                # Decode from the keyframe at the profile change (new size), and the stream from the start up to it.
                self.assertEqual(len(decode_from(packets[:40])), 40)
                after = decode_from(packets[40:])
                self.assertEqual(len(after), 20)
                self.assertEqual({(f.width, f.height) for f in after}, {(1280, 720)})
                self.assertEqual(len(decode_from(packets[20:40])), 20)        # a viewer joining at the forced keyframe
            finally:
                session.close()
        finally:
            motion.terminate()
            motion.wait(5)

    def test_the_mouse_pointer_is_drawn_where_it_is_and_a_still_pointer_is_idle(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("pointer_check", PROJECT / "scripts" / "pointer_check.py")
        check = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(check)
        window = subprocess.Popen([sys.executable, str(PROJECT / "scripts" / "pointer_check.py"), "--window", "40"])
        pointer = check.Pointer()
        session = None
        try:
            time.sleep(7)  # a still gray full-screen window; Windows shows the animated working cursor for a while after a launch
            session = self.start(identify=False)
            first = self.frames(session, 1)
            if session._fell_back or not first:  # noqa: SLF001
                self.skipTest("no usable Desktop Duplication / hardware encoder here")
            width = first[0][0]["w"]
            scale = width / check.user32.GetSystemMetrics(0)  # physical pixels: Pointer() made this process DPI aware
            pointer.move(500, 300)
            time.sleep(0.4)
            for _ in range(8):
                session.next()
            header, payload = session.next(key=True)
            self.assertEqual((header["type"], header["key"]), ("frame", True))
            picture = decode_from([payload])[0]
            self.assertEqual(picture.width, width)
            box = check.pointer_box(picture, scale, around=(500, 300))
            self.assertIsNotNone(box, "no pointer in the decoded keyframe")
            self.assertLessEqual(abs(box[0] - 500 * scale), 2)
            self.assertLessEqual(abs(box[1] - 300 * scale), 2)
            self.assertGreater(box[4], 30)
            for _ in range(4):
                session.next()
            self.assertEqual({session.next()[0]["type"] for _ in range(6)}, {"idle"})  # still pointer, still desktop
            pointer.move(560, 330)                                                      # pointer only: one frame
            kinds = [session.next()[0]["type"] for _ in range(6)]
            self.assertIn("frame", kinds)
        finally:
            if session:
                session.close()
            pointer.restore()
            window.terminate()
            window.wait(5)

    def test_identity_is_what_the_python_capture_reports_or_both_refuse(self):
        from jarvis_core.video_stream import Capture

        capture = Capture(0, 30, 1920, "nv12", identify=True)
        expected = capture.capture_target
        capture.close()
        session = self.start(identify=True)
        try:
            found = self.frames(session, 1)
            if not found:
                self.skipTest("no frames from either worker here")
            header, _ = found[0]
            if expected:
                self.assertFalse(session._fell_back, "the native worker should identify a monitor Python can identify")
                self.assertEqual(header["capture_target"], expected)
                self.assertIsInstance(expected, str)
            else:
                # Python cannot identify this monitor (for example a clone or a virtual display shares its source), so
                # the native worker must refuse too and the fallback Python worker reports no target either.
                self.assertTrue(session._fell_back)
                self.assertNotIn("capture_target", header)
                self.assertEqual(audit_entries("video_engine")[0]["details"]["identify"], True)
        finally:
            session.close()


if __name__ == "__main__":
    unittest.main()


class ExeIntegrity(NativeIsolated):
    def test_an_exe_that_does_not_match_its_sha256_is_never_run(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "jarvis-video.exe"
            exe.write_bytes(b"original")
            Path(str(exe) + ".sha256").write_text("0" * 64 + "\n")
            with mock.patch.object(video_stream.subprocess, "run", side_effect=AssertionError("must not run")):
                self.assertFalse(video_stream.native_capable(str(exe)))

    def test_a_development_exe_without_a_sidecar_is_checked_by_running_it(self):
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "jarvis-video.exe"
            exe.write_bytes(b"dev")
            self.assertTrue(video_stream._hash_matches(str(exe)))
