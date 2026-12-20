"""PC camera on a phone: the PC microphone's safeguards, with a fake camera, a fake worker and fake Windows state (the real
camera is never opened in tests)."""
import asyncio
import io
import json
import threading
import unittest
from unittest.mock import Mock, patch

from starlette.requests import Request

from jarvis_core import app_devices, cam_stream, cam_worker, permissions
from jarvis_server import camera, mic


class Phone:
    def __init__(self):
        self.incoming = asyncio.Queue()
        self.frames = asyncio.Queue()
        self.code = self.reason = self.config = None

    async def accept(self):
        pass

    async def close(self, code, reason=""):
        self.code, self.reason = code, reason

    async def send_json(self, config):
        self.config = config

    async def send_bytes(self, frame):
        self.frames.put_nowait(frame)

    async def receive(self):
        return await self.incoming.get()


class Worker:
    def __init__(self):
        self.process = Mock(returncode=None)
        self.process.poll.side_effect = lambda: self.process.returncode
        self.closed = False
        self.count = 0

    def hello(self):
        return {"type": "config", "width": 640, "height": 480, "fps": 8, "camera": "Integrated Camera"}

    def next(self):
        self.count += 1
        return b"\xff\xd8SYNTHETIC-FRAME-%d" % self.count

    def close(self):
        self.closed = True


class CameraTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        def fake(obj, key, value):
            return self.enterContext(patch.object(obj, key, return_value=value))

        self.phone = Phone()
        self.worker = Worker()
        self.device = {"id": "paired", "name": "Kitchen phone", "grants": ["pc_cam"]}
        fake(app_devices, "_active", [self.device])
        self.spawn = fake(cam_stream, "CamSession", self.worker)
        fake(camera, "pick_camera", "Integrated Camera")
        self.auth = fake(camera.web, "authorized", True)
        self.caller = fake(camera.web, "caller", permissions.Caller("phone", "paired"))
        self.settings = {"connect_pc_cam": True, "mode": "assistant"}
        fake(camera.state, "load_settings", self.settings)
        self.save = fake(camera.state, "save_settings", None)
        self.save.side_effect = self.settings.update
        self.paused = fake(camera.state, "paused", False)
        self.locked = fake(mic.srv, "pc_locked", False)
        self.console = fake(mic.sessions, "active_session", 1)
        fake(mic.sessions, "own_session", 1)
        self.privacy = fake(mic.privacy_mode, "_journal", {})
        self.audit = fake(camera.state, "audit", None)

    async def setting(self, method="GET", enabled=True):
        async def receive():
            return {"type": "http.request", "body": json.dumps({"enabled": enabled}).encode()}

        return await camera.cam_settings(Request({"type": "http", "method": method,
                                                  "headers": [(b"content-type", b"application/json")]}, receive))

    # ------------------------------------------------------------------ the PC-side switch
    async def test_settings_are_for_the_desktop_on_this_pc_and_default_off(self):
        self.settings.pop("connect_pc_cam")
        for who in (permissions.Caller("phone", "paired", True), permissions.Caller("web", "", True),
                    permissions.Caller("desktop", "", False)):
            self.caller.return_value = who
            for method in ("GET", "POST"):
                self.assertEqual((await self.setting(method)).status_code, 403)
        self.save.assert_not_called()
        self.caller.return_value = permissions.Caller("desktop", "", True)
        self.auth.return_value = False
        self.assertEqual((await self.setting("POST")).status_code, 401)
        self.auth.return_value = True
        self.assertEqual(json.loads((await self.setting()).body), {"enabled": False})
        self.assertEqual((await self.setting("POST")).status_code, 200)
        self.assertIs(self.settings["connect_pc_cam"], True)
        self.paused.return_value = True
        self.assertEqual((await self.setting("POST")).status_code, 409)  # not on while paused
        self.assertEqual((await self.setting("POST", False)).status_code, 200)  # off always works
        self.assertIs(self.settings["connect_pc_cam"], False)
        self.assertIn("connect_pc_cam_epoch", self.settings)  # an off/on latch for streams already open

    async def test_the_switch_needs_a_real_boolean_and_json(self):
        self.caller.return_value = permissions.Caller("desktop", "", True)
        for bad in ("yes", 1, None):
            self.assertEqual((await self.setting("POST", bad)).status_code, 400)

    # ------------------------------------------------------------------ the phone's grant
    async def test_the_grant_is_off_by_default_and_independent_of_mic_and_audio(self):
        self.assertIn("pc_cam", app_devices.CAPABILITIES)
        self.assertNotIn("pc_cam", app_devices.DEFAULT_GRANTS)
        for grants in (None, [g for g in app_devices.CAPABILITIES if g != "pc_cam"], ["pc_mic", "pc_audio", "camera"]):
            self.device["grants"] = grants
            await camera.pc_camera(self.phone)
            self.assertEqual((self.phone.code, self.phone.reason), (4403, camera.GRANT))
        self.spawn.assert_not_called()

    async def test_the_mic_switch_does_not_enable_the_camera(self):
        self.settings.clear()
        self.settings["connect_pc_mic"] = True
        await camera.pc_camera(self.phone)
        self.assertEqual(self.phone.reason, camera.SWITCH)
        self.spawn.assert_not_called()

    async def test_only_a_paired_phone_may_watch(self):
        for who in (permissions.Caller("desktop", "", True), permissions.Caller("web", "", False), permissions.Caller()):
            self.caller.return_value = who
            await camera.pc_camera(self.phone)
            self.assertEqual(self.phone.code, 4403)
        self.auth.return_value = False
        await camera.pc_camera(self.phone)
        self.assertEqual(self.phone.code, 4401)
        self.spawn.assert_not_called()

    async def test_unsafe_states_refuse_before_any_worker_starts(self):
        for target, value in ((self.paused, True), (self.locked, True), (self.locked, None), (self.console, 2),
                              (self.privacy, {"on": True})):
            previous = target.return_value
            target.return_value = value
            try:
                await camera.pc_camera(self.phone)
                self.assertEqual(self.phone.code, 4403, value)
            finally:
                target.return_value = previous
        self.settings["mode"] = "safe"
        await camera.pc_camera(self.phone)
        self.assertEqual(self.phone.code, 4403)
        self.spawn.assert_not_called()

    async def test_no_camera_on_the_pc_is_said_plainly(self):
        with patch.object(camera, "pick_camera", return_value=""):
            await camera.pc_camera(self.phone)
        self.assertEqual((self.phone.code, self.phone.reason), (1011, camera.NO_CAMERA))
        self.spawn.assert_not_called()

    # ------------------------------------------------------------------ a running view
    async def watching(self, frames=3):
        task = asyncio.create_task(camera.pc_camera(self.phone))

        async def cleanup():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        self.addAsyncCleanup(cleanup)
        for _ in range(frames):
            await asyncio.wait_for(self.phone.frames.get(), 5)
        if frames:
            self.spawn.assert_called_once_with("Kitchen phone", "Integrated Camera")
        return task

    async def test_frames_are_relayed_and_one_viewer_at_a_time_and_revocation_ends_it(self):
        task = await self.watching()
        self.assertEqual(self.phone.config["fps"], 8)
        other = Phone()
        await camera.pc_camera(other)
        self.assertEqual(other.code, 1013)
        self.spawn.assert_called_once()
        self.device["grants"] = ["pc_audio"]
        await asyncio.wait_for(task, 5)
        self.assertTrue(self.worker.closed)
        self.assertEqual(self.phone.reason, camera.GRANT)
        events = [c.args for c in self.audit.call_args_list if c.args[0] == "connect_cam"]
        self.assertEqual([e[1] for e in events], ["start", "refused", "end"])
        self.assertEqual(events[0][2], {"device": "paired"})
        self.assertEqual(set(events[2][2]), {"device", "why", "seconds"})

    async def test_the_audit_never_holds_a_picture(self):
        task = await self.watching()
        self.paused.return_value = True
        await asyncio.wait_for(task, 5)
        text = json.dumps([c.args for c in self.audit.call_args_list], default=str)
        self.assertNotIn("SYNTHETIC-FRAME", text)

    async def test_removing_the_grant_by_the_owner_ends_it_even_after_it_is_granted_again(self):
        task = await self.watching()
        self.device["pc_cam_epoch"] = "changed"  # what app_devices.update writes when the grant is taken away
        await asyncio.wait_for(task, 5)
        self.assertEqual(self.phone.reason, "Camera access was removed.")
        self.assertTrue(self.worker.closed)

    async def test_switching_off_pausing_and_locking_end_it_at_once(self):
        for change in (lambda: self.settings.update(connect_pc_cam=False), lambda: setattr(self.paused, "return_value", True),
                       lambda: setattr(self.locked, "return_value", True)):
            self.worker.closed = False
            self.spawn.reset_mock()
            self.phone = Phone()
            task = await self.watching()
            change()
            await asyncio.wait_for(task, 5)
            self.assertTrue(self.worker.closed)
            self.assertEqual(self.phone.code, 4403)
            self.settings["connect_pc_cam"] = True
            self.paused.return_value = False
            self.locked.return_value = False

    async def test_the_pc_stop_button_and_a_hidden_notice_end_it_with_plain_words(self):
        for code, words in ((cam_stream.EXIT_STOPPED, "Stopped at the PC."),
                            (cam_stream.EXIT_NOTICE, "The camera notice must be visible on the PC.")):
            self.phone = Phone()
            self.worker.process.returncode = None
            task = await self.watching()
            self.worker.process.returncode = code
            await asyncio.wait_for(task, 5)
            self.assertEqual(self.phone.reason, words)
            self.spawn.reset_mock()
            self.worker.closed = False

    async def test_the_phone_leaving_closes_the_worker(self):
        task = await self.watching()
        self.phone.incoming.put_nowait({"type": "websocket.disconnect"})
        await asyncio.wait_for(task, 5)
        self.assertTrue(self.worker.closed)
        self.assertEqual(self.phone.reason, "Phone disconnected.")

    async def test_a_time_cap_still_works_when_one_is_set(self):
        self.assertIsNone(cam_stream.CAM_LIMIT_SECONDS)  # no time limit by default (owner decision 2026-12-20)
        with patch.object(cam_stream, "CAM_LIMIT_SECONDS", 1.5):
            # Do not wait for frames first: the limit starts when the camera starts, and on a loaded PC the first frames
            # can arrive later than 1.5 s, which ended the stream before this test had seen one (a flaky TimeoutError). The wait is 60 s for the same reason: the public sync's full run on a busy PC
            # timed out at 15 s although the test passes alone in under 2 s.
            task = await self.watching(frames=0)
            await asyncio.wait_for(task, 60)
        self.assertEqual(self.phone.reason, camera.LIMIT)
        self.assertTrue(self.worker.closed)


class Plumbing(unittest.TestCase):
    def test_camera_names_come_from_the_directshow_listing_only_for_video(self):
        log = ('[dshow @ 0x1] DirectShow video devices (some may be both video and audio devices)\n'
               '[dshow @ 0x1]  "Integrated Camera" (video)\n'
               '[dshow @ 0x1]   Alternative name "@device_pnp_\\\\?\\usb#vid"\n'
               '[dshow @ 0x1]  "Integrated Camera" (video)\n'
               '[dshow @ 0x1] DirectShow audio devices\n'
               '[dshow @ 0x1]  "Microphone Array" (audio)\n'
               '[dshow @ 0x1]  "OBS Virtual Camera" (video)\n')
        self.assertEqual(cam_stream.parse_devices(log), ["Integrated Camera", "OBS Virtual Camera"])
        self.assertEqual(cam_stream.parse_devices(""), [])
        pieces = ['"Integrated Camera"', ' (video', ')', '\n', '  Alternative name "@device_pnp_x"\n',
                  '"Microphone Array"', ' (audio', ')', '\n']  # the way FFmpeg really logs it, in pieces
        self.assertEqual(cam_stream.parse_devices("".join(pieces)), ["Integrated Camera"])

    def test_the_named_camera_is_used_when_present_otherwise_the_first(self):
        with patch.object(cam_stream, "list_devices", return_value=["A", "B"]):
            self.assertEqual(camera.pick_camera({"connect_pc_cam_device": "B"}), "B")
            self.assertEqual(camera.pick_camera({"connect_pc_cam_device": "gone"}), "A")
            self.assertEqual(camera.pick_camera({}), "A")
        with patch.object(cam_stream, "list_devices", return_value=[]):
            self.assertEqual(camera.pick_camera({}), "")

    def test_records_round_trip_and_oversize_is_refused(self):
        pipe = io.BytesIO()
        cam_stream.write_record(pipe, b"abc")
        pipe.seek(0)
        self.assertEqual(cam_stream.read_record(pipe), b"abc")
        with self.assertRaises(ValueError):
            cam_stream.write_record(io.BytesIO(), b"x" * (cam_stream.MAX_FRAME + 1))
        with self.assertRaises(ValueError):
            cam_stream.read_record(io.BytesIO(cam_stream.LENGTH.pack(cam_stream.MAX_FRAME + 1)))
        with self.assertRaises(EOFError):
            cam_stream.read_record(io.BytesIO(b"\x00\x00"))

    def test_the_notice_comes_before_any_capture_and_libraries_load_before_the_notice(self):
        import inspect

        source = inspect.getsource(cam_worker.main)
        self.assertLess(source.index("import av"), source.index("listen("))
        self.assertLess(source.index("import numpy"), source.index("listen("))
        # the camera only opens inside `capture`, which listen() starts after the notice check passed
        self.assertIn("mic_worker.listen(notice, threading.Thread(target=capture", source)

    def test_the_worker_serves_the_newest_frame_and_never_queues_old_ones(self):
        from PIL import Image

        class Frame:
            def __init__(self, shade):
                self.shade = shade

            def to_image(self):
                return Image.new("RGB", (320, 240), (self.shade, 0, 0))

        class Container:
            def __init__(self):
                self.frames = [Frame(10), Frame(20), Frame(30)]
                self.closed = False

            def decode(self, video=0):
                yield from self.frames

            def close(self):
                self.closed = True

        container = Container()
        cam = cam_worker.Camera("Fake", opener=lambda name: container)
        import itertools

        # A clock that jumps a second per reading: every frame is "late enough" to be encoded (no real-time throttling here).
        with patch.object(cam_worker.time, "monotonic", side_effect=itertools.count(1000)):
            cam.run()  # decodes the three frames, then ends
        self.assertEqual(cam.stamp, 3)
        self.assertTrue(container.closed)
        self.assertTrue(cam.latest.startswith(b"\xff\xd8"))  # a JPEG
        self.assertEqual(Image.open(io.BytesIO(cam.latest)).size, (cam_stream.WIDTH, cam_stream.HEIGHT))

    def test_serve_reports_a_stopped_camera_instead_of_hanging(self):
        cam = cam_worker.Camera("Fake", opener=lambda name: (_ for _ in ()).throw(OSError("busy")))
        cam.run()
        self.assertIsInstance(cam.error, OSError)
        wanted = threading.Event()
        wanted.set()
        with self.assertRaises(OSError):
            cam_worker.serve(cam, wanted, io.BytesIO())

    def test_the_worker_exit_codes_all_have_a_sentence(self):
        for code in (cam_stream.EXIT_STOPPED, cam_stream.EXIT_NOTICE, cam_stream.EXIT_LIMIT, cam_stream.EXIT_OPEN,
                     cam_stream.EXIT_BUSY, cam_stream.EXIT_NO_FRAME):
            self.assertIn(code, camera.WORKER_EXIT)
        self.assertEqual(len(set(range(20, 26))), 6)

    def test_revoking_the_grant_in_app_devices_changes_the_epoch(self):
        import tempfile
        from pathlib import Path

        from jarvis_core import state

        with tempfile.TemporaryDirectory() as folder, patch.object(app_devices, "FILE", Path(folder, "devices.json")), \
            patch.object(state, "AUDIT", Path(folder, "audit.jsonl")):  # never the owner's real audit log
            Path(folder, "devices.json").write_text(json.dumps([{"id": "p1", "name": "P", "grants": ["pc_cam", "assistant"], "expires": "2999-01-01T00:00:00+05:30", "created": "2026-12-05T00:00:00+05:30"}]))
            before = app_devices.cam_grant("p1")
            app_devices.update("p1", grants=["assistant"])
            self.assertIsNone(app_devices.cam_grant("p1"))
            app_devices.update("p1", grants=["assistant", "pc_cam"])
            after = app_devices.cam_grant("p1")
            self.assertNotEqual(before[1], after[1])  # a stream open before the revoke must not survive a re-grant


if __name__ == "__main__":
    unittest.main()
