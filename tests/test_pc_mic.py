"""PC microphone safeguards, with an in-process phone, worker and Windows state."""
import asyncio
import json
import time
import unittest
from unittest.mock import Mock, patch

from starlette.requests import Request

from jarvis_core import app_devices, audio_stream, mic_worker, permissions
from jarvis_server import mic
from tests.test_audio_stream import Socket


class NoticeTests(unittest.TestCase):
    def test_unavailable_notice_never_starts_capture(self):
        notice, start = Mock(), Mock()
        notice.check.side_effect = OSError("hidden")
        with self.assertRaises(OSError):
            mic_worker.listen(notice, start)
        start.assert_not_called()

    def test_local_stop_exits_worker(self):
        with patch.object(mic_worker.os, "_exit", side_effect=SystemExit) as exit_worker:
            with self.assertRaises(SystemExit):
                mic_worker.Notice.stop()
        exit_worker.assert_called_once_with(20)


class Phone(Socket):
    async def close(self, code, reason=""):
        self.code, self.reason = code, reason


class Worker:
    def __init__(self):
        self.process = Mock(returncode=None)
        self.process.poll.side_effect = lambda: self.process.returncode
        self.closed = False
        self.seq = 0

    def hello(self):
        return {"type": "config", "codec": "opus", "sampleRate": 48000,
                "numberOfChannels": 2, "samples": 960, "description": ""}

    def next(self):
        self.seq += 1
        return audio_stream.SEQ.pack(self.seq) + b"synthetic"

    def close(self):
        self.closed = True


class MicTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        def fake(obj, key, value):
            return self.enterContext(patch.object(obj, key, return_value=value))

        self.phone = Phone()
        self.worker = Worker()
        self.device = {"id": "paired", "name": "Kitchen phone", "grants": ["pc_mic"]}
        fake(app_devices, "_active", [self.device])
        self.spawn = fake(audio_stream, "AudioSession", self.worker)
        self.auth = fake(mic.web, "authorized", True)
        self.caller = fake(mic.web, "caller", permissions.Caller("phone", "paired"))
        self.settings = {"connect_pc_mic": True, "mode": "assistant"}
        fake(mic.state, "load_settings", self.settings)
        self.save = fake(mic.state, "save_settings", None)
        self.save.side_effect = self.settings.update
        self.paused = fake(mic.state, "paused", False)
        self.locked = fake(mic.srv, "pc_locked", False)
        self.console = fake(mic.sessions, "active_session", 1)
        fake(mic.sessions, "own_session", 1)
        self.privacy = fake(mic.privacy_mode, "_journal", {})
        self.audit = fake(mic.state, "audit", None)
        # Never the real Windows mute state (this PC's microphone really was muted, 2026-12-02).
        self.mic_muted = fake(mic.audio_endpoints, "muted", False)

    async def setting(self, method="GET", enabled=True):
        async def receive():
            return {"type": "http.request", "body": json.dumps({"enabled": enabled}).encode()}
        return await mic.mic_settings(Request({"type": "http", "method": method,
            "headers": [(b"content-type", b"application/json")]}, receive))

    async def test_settings_require_local_desktop_and_default_off(self):
        self.settings.pop("connect_pc_mic")
        for caller in (permissions.Caller("phone", "paired", True), permissions.Caller("web", "", True),
                       permissions.Caller("desktop", "", False)):
            self.caller.return_value = caller
            for method in ("GET", "POST"):
                self.assertEqual((await self.setting(method)).status_code, 403)
        self.save.assert_not_called()
        self.caller.return_value = permissions.Caller("desktop", "", True)
        self.auth.return_value = False
        self.assertEqual((await self.setting("POST")).status_code, 401)
        self.auth.return_value = True
        self.assertEqual(json.loads((await self.setting()).body), {"enabled": False})
        self.assertEqual((await self.setting("POST")).status_code, 200)
        self.paused.return_value = True
        self.assertEqual((await self.setting("POST")).status_code, 409)
        self.assertEqual((await self.setting("POST", False)).status_code, 200)
        self.assertIs(self.settings["connect_pc_mic"], False)

    async def test_grant_is_independent_for_new_and_legacy_devices(self):
        self.assertNotIn("pc_mic", app_devices.DEFAULT_GRANTS)
        for grants in (None, [g for g in app_devices.CAPABILITIES if g != "pc_mic"]):
            self.device["grants"] = grants
            await mic.pc_mic(self.phone)
            self.assertEqual((self.phone.code, self.phone.reason), (4403, mic.GRANT))
        self.spawn.assert_not_called()

    async def test_a_muted_pc_microphone_is_named_instead_of_streaming_silence(self):
        self.mic_muted.return_value = True
        await mic.pc_mic(self.phone)
        self.assertEqual((self.phone.code, self.phone.reason), (4403, mic.MIC_MUTED))
        self.mic_muted.assert_called_with(mic.audio_endpoints.CAPTURE)
        self.spawn.assert_not_called()

    async def test_pc_sound_switch_does_not_enable_microphone(self):
        self.settings.clear()
        self.settings["connect_pc_audio"] = True
        await mic.pc_mic(self.phone)
        self.assertEqual(self.phone.reason, mic.SWITCH)
        self.spawn.assert_not_called()

    async def test_refuses_unsafe_state_before_worker_start(self):
        for target, value in ((self.paused, True), (self.locked, True), (self.locked, None),
                              (self.console, 2), (self.console, None), (self.privacy, {"on": True})):
            previous = target.return_value  # patch.object can't restore a mock's return_value set to None
            target.return_value = value
            try:
                with self.subTest(value=value):
                    await mic.pc_mic(self.phone)
                    self.assertEqual(self.phone.code, 4403)
            finally:
                target.return_value = previous
        self.settings["mode"] = "safe"
        await mic.pc_mic(self.phone)
        self.assertEqual(self.phone.code, 4403)
        self.spawn.assert_not_called()

    async def listening(self):
        task = asyncio.create_task(mic.pc_mic(self.phone))

        async def cleanup():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        self.addAsyncCleanup(cleanup)
        for _ in range(audio_stream.WINDOW):
            # 5 s ceiling: under a full-suite load the first frames sometimes took over 2 s (2026-12-02).
            await asyncio.wait_for(self.phone.frames.get(), 5)
        self.spawn.assert_called_once_with(microphone="Kitchen phone")
        return task

    async def test_only_one_listener_and_revocation_even_without_credit(self):
        task = await self.listening()
        other = Phone()
        await mic.pc_mic(other)
        self.assertEqual(other.code, 1013)
        self.spawn.assert_called_once()
        self.device["grants"] = ["pc_audio"]
        await asyncio.wait_for(task, 5)
        self.assertTrue(self.worker.closed)
        self.assertEqual(self.phone.reason, mic.GRANT)
        events = [c.args for c in self.audit.call_args_list if c.args[0] == "connect_mic"]
        self.assertEqual([e[1] for e in events], ["start", "refused", "end"])  # the second phone is on record
        self.assertEqual(events[0][2], {"device": "paired"})
        self.assertEqual(events[1][2]["why"], "Another phone is listening.")
        self.assertEqual(set(events[2][2]), {"device", "why", "seconds"})
        self.assertEqual(events[2][2]["why"], mic.GRANT)
        self.assertGreaterEqual(events[2][2]["seconds"], 0)

    async def test_pc_stop_ends_stalled_phone(self):
        task = await self.listening()
        self.worker.process.returncode = 20
        await asyncio.wait_for(task, 5)
        self.assertEqual(self.phone.reason, "Stopped at the PC.")
        self.assertTrue(self.worker.closed)

    async def test_a_time_cap_still_works_when_one_is_set(self):
        self.assertIsNone(audio_stream.MIC_LIMIT_SECONDS)  # no time limit by default (owner decision 2026-12-20)
        # 1.5 s, not 0.5: the cap runs from the start, and on a busy PC the first frames took longer than 0.5 s, so the
        # cap ended the session before listening() had its frames (a test race, seen 2026-12-02).
        with patch.object(audio_stream, "MIC_LIMIT_SECONDS", 1.5):
            task = await self.listening()
            await asyncio.wait_for(task, 5)
        self.assertEqual(self.phone.reason, mic.LIMIT)
        self.assertTrue(self.worker.closed)

    async def test_emergency_stop_while_streaming(self):
        task = await self.listening()
        self.paused.return_value = True
        await asyncio.wait_for(task, 5)
        self.assertEqual(self.phone.reason, "Iris is paused.")
        self.assertTrue(self.worker.closed)

    async def test_disconnect_closes_worker(self):
        task = await self.listening()
        self.phone.incoming.put_nowait({"type": "websocket.disconnect"})
        await asyncio.wait_for(task, 5)
        self.assertTrue(self.worker.closed)
        self.assertEqual(self.phone.reason, "Phone disconnected.")

    async def test_switch_removal_while_stalled(self):
        task = await self.listening()
        self.settings["connect_pc_mic"] = False
        await asyncio.wait_for(task, 5)
        self.assertEqual(self.phone.reason, mic.SWITCH)
        self.assertTrue(self.worker.closed)

    async def test_lock_while_stalled(self):
        task = await self.listening()
        self.locked.return_value = True
        await asyncio.wait_for(task, 5)
        self.assertEqual(self.phone.code, 4403)
        self.assertTrue(self.worker.closed)

    async def test_a_short_hold_up_of_the_pc_or_the_network_does_not_end_it(self):
        """One packet that took over 0.2 s to send, or one permission check over 1 s, ended the owner's microphone with "PC
        microphone timed out" (2026-12-26, five times)."""
        real, slow = mic._access, [0]

        def access(*args):
            slow[0] += 1
            if slow[0] == 12:
                time.sleep(1.3)                  # a busy PC: this check is late, and nothing is sent until it has passed
            return real(*args)

        send, sent = self.phone.send_bytes, [0]

        async def send_bytes(data):
            sent[0] += 1
            if sent[0] == 5:
                await asyncio.sleep(0.5)         # a Wi-Fi hold-up
            await send(data)

        self.phone.send_bytes = send_bytes
        with patch.object(mic, "_access", access):
            task = await self.listening()
            await asyncio.sleep(1.6)
            self.assertFalse(task.done(), getattr(self.phone, "reason", ""))
            self.settings["connect_pc_mic"] = False        # and the switch still ends it
            await asyncio.wait_for(task, 5)
        self.assertEqual(self.phone.reason, mic.SWITCH)

    async def test_privacy_mode_while_stalled(self):
        task = await self.listening()
        self.privacy.return_value = {"on": True}
        await asyncio.wait_for(task, 5)
        self.assertEqual(self.phone.reason, "Privacy Mode is on.")
        self.assertTrue(self.worker.closed)


class WorkerImportOrderTests(unittest.TestCase):
    def test_native_libraries_load_before_the_notice_loop(self):
        # Loading numpy / PyAV on the capture thread while the notice's Tk loop ran hung forever (2026-12-01).
        import inspect

        from jarvis_core import mic_worker

        source = inspect.getsource(mic_worker.main)
        self.assertLess(source.index("import numpy"), source.index("listen("))
        self.assertLess(source.index("import av"), source.index("listen("))
