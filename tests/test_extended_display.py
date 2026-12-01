"""Exercise the Windows CCD records against an in-memory display driver."""
import tempfile
import unittest
from contextlib import ExitStack, nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from jarvis_core import app_devices, display_topology as ccd, extended_display as mode, video_stream


class FakeTopology:
    def __getattr__(self, name):
        return getattr(ccd, name)

    def __init__(self):
        self.active = [self.path(0, 10, 0), self.path(1, 11, 1)]
        self.modes = [self.mode(0, -1280), self.mode(1, 0)]
        self.options = [self.path(1, 12, 0xffffffff, False), self.path(2, 12, 0xffffffff, False)]
        self.writes = []
        self.fail_restore = False
        self.damage = False

    @staticmethod
    def path(source, target, index, active=True):
        path = ccd.PATH_INFO()
        path.sourceInfo.id = source
        path.sourceInfo.modeInfoIdx = index
        path.targetInfo.id = target
        path.targetInfo.modeInfoIdx = 0xffffffff
        path.targetInfo.targetAvailable = 1
        path.flags = int(active)
        return path

    @staticmethod
    def mode(source, x):
        mode = ccd.MODE_INFO()
        mode.infoType = ccd.DISPLAYCONFIG_MODE_INFO_TYPE_SOURCE
        mode.id = source
        s = mode.mode.sourceMode
        s.width, s.height, s.position.x = 1280, 720, x
        s.pixelFormat = 4
        return mode

    @staticmethod
    def _target_name(target):
        return "", {10: "physical-a", 11: "physical-b", 12: "DISPLAY#MTT1337"}[target.id]

    def query(self, flags=ccd.QDC_ONLY_ACTIVE_PATHS):
        paths = self.active if flags == ccd.QDC_ONLY_ACTIVE_PATHS else [*self.original, *self.active, *self.options]
        return [ccd.PATH_INFO.from_buffer_copy(p) for p in paths], [ccd.MODE_INFO.from_buffer_copy(m) for m in self.modes]

    def _set(self, paths, modes, flags):
        if flags & ccd.SDC_VALIDATE:
            return 0
        self.writes.append([p.targetInfo.id for p in paths])
        if self.fail_restore and len(paths) == 2:
            return 31
        self.active, self.modes = list(paths), list(modes)
        if self.damage and len(paths) == 3:
            self.active = self.active[1:]
        return 0

    def monitors(self):
        out = []
        for path in reversed(self.active):
            s = self.modes[path.sourceInfo.modeInfoIdx].mode.sourceMode
            out.append({"index": len(out), "x": s.position.x, "y": s.position.y,
                        "w": s.width, "h": s.height, "primary": path.targetInfo.id == 11})
        return out


class ExtendedDisplayTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.t = FakeTopology()
        self.t.original = self.t.active.copy()
        stack.enter_context(patch.object(mode, "JOURNAL", folder / "journal.json"))
        stack.enter_context(patch.object(mode, "_api", return_value=self.t))
        stack.enter_context(patch.object(mode, "_preferred", return_value=(1920, 1080)))
        stack.enter_context(patch.object(mode.privacy_mode, "_operation_lock", side_effect=nullcontext))
        self.privacy = stack.enter_context(patch.object(mode.privacy_mode, "_journal", return_value={}))
        stack.enter_context(patch.object(mode.state, "audit"))
        stack.enter_context(patch.object(mode.state, "paused", return_value=False))
        self.info = stack.enter_context(patch.object(app_devices, "info", return_value={
            "type": "tablet", "grants": ["screen.view", "extended_display"]}))
        self.allowed = stack.enter_context(patch.object(app_devices, "allowed", return_value=True))
        stack.enter_context(patch.object(video_stream, "monitors", side_effect=self.t.monitors))
        self.before = self.layout()

    def layout(self):
        return mode._layout(self.t, *self.t.query())

    def test_extends_to_right_and_uses_capture_order(self):
        started = mode.turn_on("tablet")
        self.assertEqual((started["monitor"], started["x"], started["w"]), (0, 1280, 1920))
        self.assertEqual(self.t.writes, [[10, 11, 12]])
        self.assertEqual({k: self.layout()[k] for k in self.before}, self.before)
        self.assertEqual(mode.binding("tablet", started["session"]), started)
        self.assertEqual(mode.turn_on("tablet"), started)
        mode.turn_off()
        self.assertEqual(self.layout(), self.before)
        self.assertFalse(mode.JOURNAL.exists())
        mode.turn_off()

    def test_capture_path_joins_by_device_and_refuses_clones(self):
        mode.turn_on("tablet")
        screen = self.t.monitors()[0]
        with patch.object(mode, "_source_name", side_effect=lambda t, src: f"DISPLAY{src.id}"):
            self.assertEqual(mode.capture_path("display2", screen), "display#mtt1337")
            self.assertIsNone(mode.capture_path("DISPLAY1", screen))
            self.assertIsNone(mode.capture_path("missing", screen))
            self.t.active.append(self.t.path(2, 10, 2))
            self.assertIsNone(mode.capture_path("DISPLAY2", screen))

    def check_video(self, second_capture):
        from starlette.testclient import TestClient
        from starlette.websockets import WebSocketDisconnect
        import voice_call_server as server
        from jarvis_core import permissions, sessions
        from jarvis_server import web
        from tests.test_video_stream import RouteTests

        started = mode.turn_on("tablet")
        target = "display#mtt1337"

        def frames():
            yield {"type": "frame", "capture_target": target}, b"virtual"
            header = {"type": "frame"}
            reported = second_capture(target)
            if reported is not None:
                header["capture_target"] = reported
            yield header, b"discard"

        worker = Mock()
        worker.timings = video_stream.VideoTimings()
        worker.next.side_effect = frames()
        with ExitStack() as stack:
            stack.enter_context(patch.object(server, "pc_locked", return_value=False))
            stack.enter_context(patch.object(server, "record_step"))
            stack.enter_context(patch.object(mode.state, "load_settings", return_value={}))
            stack.enter_context(patch.object(sessions, "delegate", return_value=False))
            stack.enter_context(patch.object(web, "authorized", return_value=True))
            stack.enter_context(patch.object(web, "capability_refused", return_value=None))
            stack.enter_context(patch.object(web, "caller", return_value=permissions.Caller(device="tablet")))
            create = stack.enter_context(patch.object(video_stream, "VideoSession", return_value=worker))
            client = TestClient(server.build_app())
            with client.websocket_connect("/screen/video?m=1&extended_session=" + started["session"]) as ws:
                self.assertEqual(RouteTests.unpack(ws.receive_bytes())[0]["monitor"], 0)
                header, payload = RouteTests.unpack(ws.receive_bytes())
                self.assertEqual(payload, b"virtual")
                self.assertNotIn("capture_target", header)
                with self.assertRaises(WebSocketDisconnect) as closed:
                    ws.receive_bytes()
            self.assertEqual(closed.exception.code, 4000)
            create.assert_called_once_with(0, "balanced", identify=True)
            worker.close.assert_called_once_with()

    def test_video_discards_frame_when_session_stops_during_capture(self):
        def stop(target):
            mode.turn_off()
            return target
        self.check_video(stop)

    def test_video_discards_frame_when_monitor_disappears(self):
        def unplug(target):
            self.t.active = [p for p in self.t.active if p.targetInfo.id != 12]
            return target
        self.check_video(unplug)

    def test_video_discards_physical_frame_with_matching_parent_layout(self):
        self.check_video(lambda target: "physical-b")

    def test_video_discards_unidentified_frame(self):
        self.check_video(lambda target: None)

    def test_initial_lan_waits_for_primary_startup(self):
        import asyncio
        import voice_call_server as server
        from jarvis_core import connect_lan

        primary = Mock(started=False, should_exit=False)
        primary.config.get_loop_factory.return_value = None
        ready = asyncio.Event()

        async def apply(factory):
            self.assertTrue(primary.started)
            self.assertIs(factory, server.build_app)
            ready.set()

        async def serve():
            await asyncio.sleep(0)
            lan.assert_not_awaited()
            primary.started = True
            await asyncio.wait_for(ready.wait(), 2)

        primary.serve = serve
        with patch.object(connect_lan, "apply", side_effect=apply) as lan, patch.object(connect_lan, "stop"):
            server.serve_with_lan(primary)
        lan.assert_awaited_once_with(server.build_app)

    def test_only_primary_lifespan_restores(self):
        from starlette.testclient import TestClient
        import voice_call_server as server

        mode.turn_on("tablet")
        with patch.object(mode, "recover", wraps=mode.recover) as recover:
            with TestClient(server.build_app(manage_displays=True)):
                recover.assert_called_once_with()
                self.assertEqual(self.layout(), self.before)
                mode.turn_on("tablet")
                with TestClient(server.build_app()):
                    self.assertTrue(mode.status()["on"])
                self.assertTrue(mode.status()["on"])
            self.assertEqual(recover.call_count, 2)
            self.assertEqual(self.layout(), self.before)

    def test_preexisting_extended_display_survives_stop(self):
        self.t.active.append(self.t.path(2, 12, 2))
        self.t.modes.append(self.t.mode(2, 1280))
        before = self.layout()
        mode.turn_on("tablet")
        mode.recover()
        self.assertEqual(self.layout(), before)
        self.assertEqual(self.t.writes, [])

    def test_clone_is_split_then_restored_on_restart(self):
        self.t.active.append(self.t.path(1, 12, 1))
        before = self.layout()
        mode.turn_on("tablet")
        self.assertNotEqual(self.layout()["display#mtt1337"][0], before["display#mtt1337"][0])
        mode.recover()
        self.assertEqual(self.layout(), before)

    def test_driver_dropping_physical_path_rolls_back(self):
        self.t.damage = True
        with self.assertRaisesRegex(RuntimeError, "physical"):
            mode.turn_on("tablet")
        self.assertEqual(self.layout(), self.before)
        self.assertFalse(mode.JOURNAL.exists())

    def test_refused_restore_keeps_journal_for_retry_and_blocks_privacy(self):
        mode.turn_on("tablet")
        self.t.fail_restore = True
        with self.assertRaises(OSError):
            mode.turn_off()
        self.assertTrue(mode.status()["pending_restore"])
        with self.assertRaises(RuntimeError):
            mode.check_privacy_start()
        self.t.fail_restore = False
        mode.recover()
        mode.check_privacy_start()
        self.assertEqual(self.layout(), self.before)

    def test_no_driver_privacy_and_missing_grant_do_not_apply(self):
        self.t.options.clear()
        with self.assertRaisesRegex(RuntimeError, "Virtual Display Driver"):
            mode.turn_on("tablet")
        self.privacy.return_value = {"on": True}
        with self.assertRaisesRegex(RuntimeError, "Privacy Mode"):
            mode.turn_on("tablet")
        self.privacy.return_value = {}
        self.info.return_value["grants"] = ["screen.view"]
        with self.assertRaises(PermissionError):
            mode.turn_on("tablet")
        self.assertEqual(self.t.writes, [])
        self.assertFalse(mode.JOURNAL.exists())

    def test_foreign_stale_and_revoked_viewers(self):
        mode.turn_on("tablet")
        with self.assertRaises(PermissionError):
            mode.binding("another")
        with self.assertRaises(RuntimeError):
            mode.binding("tablet", "old-session", watching=True)
        self.allowed.return_value = False
        with self.assertRaises(PermissionError):
            mode.binding("tablet")
        mode.expire()
        self.assertEqual(self.layout(), self.before)
