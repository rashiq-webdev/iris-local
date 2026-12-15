"""Jarvis Connect C4: Privacy Mode, with a fake display layer (the real one was checked on the PC with the owner
watching: scripts/privacy_hardware_test.py)."""
import sys as _sys
import unittest as _unittest

if _sys.platform != "win32":
    raise _unittest.SkipTest("Windows-only feature: not available on Linux yet (see docs/linux/LINUX_SUPPORT.md)")
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import app_devices, display_topology, privacy_mode, state  # noqa: E402
from jarvis_core.privacy_watchdog import decide  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

LOCAL = ("127.0.0.1", 50123)
VIRTUAL = {"name": "VDD by MTT", "virtual": True, "source": (0, 1, 0)}
PANEL = {"name": "Panel", "virtual": False, "source": (0, 1, 0), "x": 0, "y": 0, "w": 1920, "h": 1080}


def layout(virtual=True, physical=True):
    physical_paths = [PANEL] if physical is True else physical or []
    paths = ([VIRTUAL] if virtual else []) + physical_paths
    return {"paths": paths, "virtual": [p for p in paths if p["virtual"]],
            "physical": physical_paths, "duplicated": len({p["source"] for p in paths}) < len(paths)}


class Fake(IsolatedState):
    def setUp(self):
        super().setUp()
        folder = self.root / "connect"
        self.screen = {"virtual": True, "physical": True}
        self.saved = [PANEL]
        self.connected = {PANEL["name"]}
        self.muted = False
        self.calls = []

        def apply():
            self.calls.append("apply")
            self.screen["physical"] = False
            return layout(**self.screen)

        def restore():
            self.calls.append("restore")
            self.screen["physical"] = [path for path in self.saved if path["name"] in self.connected]
            return 0

        def endpoint_mute(endpoint=None, muted=None):
            if endpoint is None:
                return "speakers", self.muted
            self.assertEqual(endpoint, "speakers")
            self.muted = muted

        for patch in (mock.patch.object(privacy_mode, "FOLDER", folder),
                      mock.patch.object(privacy_mode, "JOURNAL", folder / "privacy.json"),
                      mock.patch.object(privacy_mode, "HEARTBEAT", folder / "privacy-heartbeat"),
                      mock.patch.object(display_topology, "summary", side_effect=lambda: layout(**self.screen)),
                      mock.patch.object(display_topology, "apply_only_virtual", side_effect=apply),
                      mock.patch.object(display_topology, "restore", side_effect=restore),
                      mock.patch.object(privacy_mode, "lock_pc", side_effect=lambda: self.calls.append("lock") or True),
                      mock.patch.object(privacy_mode, "start_watchdog",
                                        side_effect=lambda pid: self.calls.append("watchdog")),
                      mock.patch.object(privacy_mode, "_endpoint_mute", side_effect=endpoint_mute),
                      mock.patch.object(privacy_mode.subprocess, "run"),
                      mock.patch.object(privacy_mode.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)


class PolicyTests(unittest.TestCase):
    def test_the_watchdog_policy(self):
        self.assertEqual(decide(False, 0, True, False, 30), "exit")
        self.assertIsNone(decide(True, 5, True, False, 30))
        self.assertIn("screen came back", decide(True, 5, True, True, 30))        # Win+P: lock at once
        self.assertIn("server stopped", decide(True, 5, False, False, 30))
        self.assertIn("stopped watching", decide(True, 31, True, False, 30))
        # An emergency stop is a local way out: it ends Privacy Mode even while the phone still watches.
        self.assertIn("emergency stop", decide(True, 5, True, False, 30, paused=True))
        self.assertIn("screen came back", decide(True, 5, True, True, 30, paused=True))


class ModeTests(Fake):
    def test_unsupported_without_the_virtual_monitor(self):
        self.screen["virtual"] = False
        status = privacy_mode.status()
        self.assertFalse(status["supported"])
        self.assertIn("Virtual Display Driver", status["why"])
        with self.assertRaises(RuntimeError):
            privacy_mode.turn_on("dev1", "phone")
        self.assertNotIn("apply", self.calls)

    def test_on_then_off_restores_and_locks(self):
        status = privacy_mode.turn_on("dev1", "phone")
        self.assertTrue(status["on"])
        self.assertEqual(self.calls, ["watchdog", "apply"])
        self.assertLess(privacy_mode.heartbeat_age(), 5)
        status = privacy_mode.turn_off("turned off from phone")
        self.assertFalse(status["on"])
        self.assertEqual(self.calls[-2:], ["lock", "restore"])                      # locked first, then the screens come back
        self.assertEqual(status["end_reason"], "turned off from phone")

    def test_ending_is_announced_before_the_screens_come_back(self):
        privacy_mode.turn_on("dev1", "phone")
        seen = []
        real_restore = display_topology.restore

        def restore():
            seen.append(privacy_mode._journal().get("ending"))  # noqa: SLF001 - what the watchdog would read now
            return real_restore()

        with mock.patch.object(display_topology, "restore", side_effect=restore):
            privacy_mode.turn_off("turned off from phone")
        self.assertEqual(seen, [True])
        self.assertEqual(privacy_mode.status()["end_reason"], "turned off from phone")
        self.assertEqual(privacy_mode.turn_off("again")["end_reason"], "turned off from phone")  # no second ending

    def test_extend_is_the_last_resort_when_no_screen_comes_back(self):
        privacy_mode.turn_on("dev1", "phone")
        with mock.patch.object(display_topology, "restore", return_value=0), \
                mock.patch.object(privacy_mode.subprocess, "run") as run:
            privacy_mode.turn_off("test")
        run.assert_called_once()
        self.assertIn("/extend", run.call_args[0][0])

    def test_a_restart_while_private_brings_the_screens_back_and_locks(self):
        privacy_mode.turn_on("dev1", "phone")
        self.calls.clear()
        self.assertTrue(privacy_mode.recover())
        self.assertEqual(self.calls, ["lock", "restore"])
        self.assertFalse(privacy_mode.recover())                                   # nothing to do the second time
        privacy_mode._write({"on": True, "ending": True})  # noqa: SLF001 - stopped half-way through ending it
        self.calls.clear()
        self.assertTrue(privacy_mode.recover())
        self.assertEqual(self.calls, ["lock", "restore"])

    def test_heartbeats_only_count_while_on(self):
        privacy_mode.heartbeat()
        self.assertEqual(privacy_mode.heartbeat_age(), float("inf"))
        privacy_mode.turn_on("dev1", "phone")
        privacy_mode.HEARTBEAT.write_text(str(time.time() - 100), encoding="utf-8")
        privacy_mode.heartbeat()
        self.assertLess(privacy_mode.heartbeat_age(), 5)


class RouteTests(Fake):
    def setUp(self):
        super().setUp()
        from starlette.testclient import TestClient

        import voice_call_server as server

        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)
        self.key = app_devices.register("Pixel")
        self.device_id = app_devices.devices()[0]["id"]
        self.phone = TestClient(server.build_app(), base_url="https://jarvis-pc.example.ts.net")
        self.headers = {"X-Jarvis-Device": self.key}

    def test_a_device_needs_the_privacy_grant(self):
        self.assertEqual(self.phone.get("/api/v1/connect/privacy", headers=self.headers).status_code, 403)
        refused = self.phone.post("/api/v1/connect/privacy", json={"on": True, "confirmed": True}, headers=self.headers)
        self.assertEqual(refused.status_code, 403)
        self.assertNotIn("apply", self.calls)

    def test_turning_it_on_is_confirmed_and_off_always_works(self):
        app_devices.update(self.device_id, grants=["assistant", "screen.view", "privacy"])
        self.assertTrue(self.phone.get("/api/v1/connect/privacy", headers=self.headers).json()["supported"])
        unconfirmed = self.phone.post("/api/v1/connect/privacy", json={"on": True}, headers=self.headers)
        self.assertGreaterEqual(unconfirmed.status_code, 400)
        self.assertNotIn("apply", self.calls)
        on = self.phone.post("/api/v1/connect/privacy", json={"on": True, "confirmed": True}, headers=self.headers)
        self.assertEqual(on.status_code, 200, on.text)
        self.assertTrue(on.json()["on"])
        state.pause()
        self.addCleanup(state.resume)
        again = self.phone.post("/api/v1/connect/privacy", json={"on": True, "confirmed": True}, headers=self.headers)
        self.assertEqual(again.status_code, 409)                                    # paused: not on
        off = self.phone.post("/api/v1/connect/privacy", json={"on": False}, headers=self.headers)
        self.assertEqual(off.status_code, 200)                                      # but always off
        self.assertEqual(self.calls[-2:], ["lock", "restore"])

    def test_jarvis_desktop_on_this_pc_has_the_same_switch(self):
        from starlette.testclient import TestClient

        import voice_call_server as server

        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        patch = mock.patch.object(server, "LOCAL_TOKEN", token_file)
        patch.start()
        self.addCleanup(patch.stop)
        desk = TestClient(server.build_app(), client=("127.0.0.1", 50123))
        session = desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]
        auth = {"Authorization": f"Bearer {session}"}
        self.assertTrue(desk.get("/api/v1/connect/privacy", headers=auth).json()["supported"])
        unconfirmed = desk.post("/api/v1/connect/privacy", json={"on": True}, headers=auth)
        self.assertGreaterEqual(unconfirmed.status_code, 400)                        # the app asks first
        self.assertNotIn("apply", self.calls)
        on = desk.post("/api/v1/connect/privacy", json={"on": True, "confirmed": True}, headers=auth)
        self.assertEqual(on.status_code, 200, on.text)
        self.assertTrue(on.json()["on"])
        state.pause()
        self.addCleanup(state.resume)
        self.screen["virtual"] = False
        off = desk.post("/api/v1/connect/privacy", json={"on": False}, headers=auth)
        self.assertEqual(off.status_code, 200)
        self.assertFalse(off.json()["on"])
        self.assertEqual(self.calls[-2:], ["lock", "restore"])

    def test_unsupported_is_said_plainly(self):
        app_devices.update(self.device_id, grants=["privacy"])
        self.screen["virtual"] = False
        reply = self.phone.post("/api/v1/connect/privacy", json={"on": True, "confirmed": True}, headers=self.headers)
        self.assertEqual(reply.status_code, 409)
        self.assertIn("Virtual Display Driver", reply.json()["error"])


if __name__ == "__main__":
    unittest.main()
