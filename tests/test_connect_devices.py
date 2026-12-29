"""Iris Connect C1: device registry, per-device permission grants, and their enforcement on real routes."""
import json
from pathlib import Path
import sys
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import app_devices, state  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

LOCAL = ("127.0.0.1", 50123)


class RegistryTests(IsolatedState):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(app_devices, "FILE", self.root / "app-devices.json")
        patch.start()
        self.addCleanup(patch.stop)

    def test_devices_paired_before_connect_keep_what_the_phone_could_do(self):
        old = [{"hash": "a" * 64, "name": "Old phone", "created": "2026-11-24T10:00:00+05:30",
                "expires": "2099-01-01T00:00:00+05:30", "last_seen": ""}]               # no type, no grants
        app_devices.FILE.write_text(json.dumps(old), encoding="utf-8")
        [device] = app_devices.devices()
        self.assertEqual(device["type"], "phone")
        self.assertEqual(set(device["grants"]), {"assistant", "screen.view", "screen.input", "agents", "pc.power"})
        for new_ability in ("files.read", "clipboard", "notifications", "privacy", "camera", "microphone"):
            self.assertNotIn(new_ability, device["grants"])
        self.assertNotIn("hash", device)                                             # the key hash never leaves

    def test_a_new_pairing_can_only_talk_to_the_assistant(self):
        app_devices.register("Pixel")
        app_devices.register("Tab", kind="tablet")
        self.assertEqual([d["grants"] for d in app_devices.devices()], [["assistant"], ["assistant"]])

    def test_only_an_entry_without_grants_counts_as_an_old_device(self):
        base = {"name": "x", "created": "2026-11-24T10:00:00+05:30", "expires": "2099-01-01T00:00:00+05:30"}
        kept = ["assistant", "screen.view", "screen.input", "agents", "pc.power"]
        for grants, expected in ((kept, kept), ([], []), (None, []), ("assistant", []), ({"assistant": True}, []), ([["x"], "agents"], ["agents"])):
            app_devices.FILE.write_text(json.dumps([{**base, "hash": "a" * 64, "grants": grants}]), encoding="utf-8")
            self.assertEqual(app_devices.devices()[0]["grants"], expected, grants)

    def test_an_old_device_keeps_its_abilities_when_the_owner_renames_it(self):
        app_devices.FILE.write_text(json.dumps([{"hash": "a" * 64, "name": "Old", "created": "2026-11-24T10:00:00+05:30",
                                                 "expires": "2099-01-01T00:00:00+05:30"}]), encoding="utf-8")
        changed = app_devices.update("a" * 12, name="My phone")
        self.assertIn("screen.view", changed["grants"])

    def test_owner_changes_one_device(self):
        app_devices.register("Pixel")
        app_devices.register("Tab")
        phone, tab = (d["id"] for d in app_devices.devices())
        app_devices.update(phone, name="My phone", trusted=True, preferred=True,
                           grants=["assistant", "files.read"])
        app_devices.update(tab, preferred=True, kind="tablet")
        info = {d["id"]: d for d in app_devices.devices()}
        self.assertEqual(info[phone]["name"], "My phone")
        self.assertTrue(info[phone]["trusted"])
        self.assertFalse(info[phone]["preferred"])                                   # only one preferred device
        self.assertTrue(info[tab]["preferred"])
        self.assertEqual(info[tab]["type"], "tablet")
        self.assertTrue(app_devices.allowed(phone, "files.read"))
        self.assertFalse(app_devices.allowed(phone, "screen.input"))                  # taken away
        for bad in ({"grants": ["root"]}, {"kind": "toaster"}, {"name": "  "}):
            with self.assertRaises(ValueError):
                app_devices.update(phone, **bad)
        with self.assertRaises(LookupError):
            app_devices.update("nope", name="x")
        audit = state.AUDIT.read_text(encoding="utf-8")
        self.assertIn("connect_device", audit)

    def test_status_reports_are_checked(self):
        app_devices.register("Pixel")
        [phone] = app_devices.devices()
        stored = app_devices.report(phone["id"], {"battery": 250, "charging": "yes", "os": "Android 15",
                                                  "model": "TestPhone 1", "secret": "x", "network": "wifi" * 40})
        self.assertEqual(stored["battery"], 100)
        self.assertFalse(stored["charging"])                                         # only a real true counts
        self.assertNotIn("secret", stored)
        self.assertLessEqual(len(stored["network"]), 60)
        self.assertEqual(app_devices.info(phone["id"])["status"]["model"], "TestPhone 1")

    def test_the_device_limit_is_a_setting(self):
        state.save_settings({"connect_max_devices": 2})
        app_devices.register("a")
        app_devices.register("b")
        with self.assertRaises(ValueError):
            app_devices.register("c")
        state.save_settings({"connect_max_devices": 99})
        self.assertEqual(app_devices.max_devices(), 20)                               # capped


class EnforcementTests(IsolatedState):
    def setUp(self):
        super().setUp()
        from tests.web_client import TestClient

        import voice_call_server as server

        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)
        self.server = server
        self.key = app_devices.register("Pixel")
        self.device_id = app_devices.devices()[0]["id"]
        self.phone = TestClient(server.build_app(), base_url="https://iris-pc.example.ts.net")
        self.headers = {"X-Jarvis-Device": self.key}

    def grant(self, *grants):
        app_devices.update(self.device_id, grants=list(grants))

    def test_live_call_uses_authenticated_device_and_assistant_grant(self):
        from jarvis_core import livekit_server as lk

        config = lk.Config("100.64.1.2", "key", "secret", "agent")
        with mock.patch.object(lk, "enabled", return_value=True), \
                mock.patch.object(lk.supervisor, "snapshot", return_value=config), \
                mock.patch.object(lk, "create_session", return_value={"token": "participant"}) as create, \
                mock.patch.object(lk, "warm_for_call"):  # never load the real voice models in tests
            def call():
                return self.phone.post("/api/v1/live/session", headers=self.headers,
                                       json={"device": "another-device", "identity": "desktop", "room": "other"})

            self.grant("calls")
            self.assertEqual(call().status_code, 403)
            create.assert_not_called()
            self.grant("assistant")
            state.save_settings({"mode": "safe"})
            self.assertEqual(call().status_code, 200)
            create.assert_called_once_with(config, "phone:" + self.device_id, True)
            state.pause()
            self.addCleanup(state.resume)
            self.assertEqual(call().status_code, 409)
            self.assertEqual(create.call_count, 1)
            self.assertIn(self.phone.post("/api/v1/live/chat", headers=self.headers,
                                          json={"text": "hello"}).status_code, (401, 403))

    def test_screen_view_and_input_follow_the_grants(self):
        from jarvis_core import remote_screen

        with mock.patch.object(remote_screen, "frame", return_value=b"jpeg"), \
                mock.patch.object(remote_screen, "do_input", return_value={"ok": True}):
            self.assertEqual(self.phone.get("/screen", headers=self.headers).status_code, 403)  # newly paired: not yet
            self.grant("assistant", "screen.view", "screen.input")
            self.assertNotEqual(self.phone.get("/screen", headers=self.headers).status_code, 403)
            self.grant("assistant")
            self.assertEqual(self.phone.get("/screen", headers=self.headers).status_code, 403)
            refused = self.phone.post("/screen/input", json={"action": "click", "x": 0.5, "y": 0.5},
                                      headers=self.headers)
            self.assertEqual(refused.status_code, 403)
            self.assertIn("Devices", refused.json()["error"])

    def test_extended_display_controls_require_the_owner(self):
        from jarvis_core import extended_display as mode

        base = "/api/v1/connect/extended-display"
        self.grant("extended_display", "screen.view")
        with mock.patch.object(mode, "turn_on") as start, mock.patch.object(mode, "turn_off") as stop, \
                mock.patch.object(mode, "status") as status:
            self.assertEqual(self.phone.post(base + "/start", headers=self.headers,
                                            content=b"invalid").status_code, 403)
            self.assertEqual(self.phone.post(base + "/stop", headers=self.headers).status_code, 403)
            self.assertEqual(self.phone.get(base + "/status", headers=self.headers).status_code, 403)
            start.assert_not_called()
            stop.assert_not_called()
            status.assert_not_called()
        with mock.patch.object(mode, "binding", side_effect=PermissionError("No session.")) as binding:
            self.assertEqual(self.phone.get(base + "/viewer?device=another",
                                           headers=self.headers).status_code, 403)
            binding.assert_called_once_with(self.device_id)
        with mock.patch("jarvis_core.remote_screen.do_input") as play:
            reply = self.phone.post("/screen/input?extended_session=example", headers=self.headers,
                                    json={"action": "click", "x": .5, "y": .5})
            self.assertEqual(reply.status_code, 403)
            play.assert_not_called()

    def test_agents_need_their_grant_but_stopping_never_does(self):
        self.grant()                                                                 # nothing at all
        send = self.phone.post("/claude/send", json={"session": "s", "message": "m", "confirmed": True},
                               headers=self.headers)
        self.assertEqual(send.status_code, 403)
        with mock.patch("assistant.emergency_stop", return_value=[]):
            self.assertEqual(self.phone.post("/stop", headers=self.headers).status_code, 200)
        self.addCleanup(state.resume)
        self.assertEqual(self.phone.post("/control", json={"action": "pause"}, headers=self.headers).status_code, 200)
        self.assertEqual(self.phone.post("/app/devices/revoke", json={"id": self.device_id},
                                         headers=self.headers).status_code, 200)

    def test_read_routes_need_the_grant_too(self):
        self.grant("screen.view")                                                    # no assistant, no agents
        for path in ("/api/v1/memory", "/api/v1/preferences", "/api/v1/tasks", "/api/v1/status", "/voice",
                     "/api/v1/dev/processes", "/api/v1/dev/processes/x/output", "/turn/audio?id=x",
                     "/api/v1/agent/status", "/api/v1/agent/tasks", "/api/v1/agent/history", "/api/v1/agent/tasks/x",
                     "/api/v1/agent/tasks/x/events", "/api/v1/agent/brain"):
            self.assertEqual(self.phone.get(path, headers=self.headers).status_code, 403, path)
        self.grant("assistant")
        self.assertEqual(self.phone.get("/api/v1/preferences", headers=self.headers).status_code, 200)
        self.assertEqual(self.phone.get("/api/v1/dev/processes", headers=self.headers).status_code, 403)
        self.grant("assistant", "agents")
        self.assertEqual(self.phone.get("/api/v1/dev/processes", headers=self.headers).status_code, 200)
        self.assertEqual(self.phone.get("/status", headers=self.headers).status_code, 200)   # open on purpose

    def test_every_read_route_is_gated_or_deliberately_open(self):
        from starlette.routing import Mount, Route, WebSocketRoute

        open_on_purpose = {
            "/", "/hud.js", "/sw.js", "/manifest.webmanifest", "/status", "/push/key",  # page shell, sign-in state
            "/live",                                         # checks its own grant inside (assistant)
            "/app/live", "/app/live.js",                     # Iris Live page shell: signed-in only, no data
            "/api/v1/live/pending",                          # Iris Live: sign-in + live.session inside (approval summary)
            "/livekit/rtc", "/livekit/rtc/v1",               # Iris Live signalling relay: signed-in only, LiveKit's room token inside
            "/livekit/rtc/validate", "/livekit/rtc/v1/validate",  # LiveKit's connection check (same relay)
            "/screen", "/screen/stream", "/screen/ws",       # check screen.view inside
            "/screen/video",                                 # checks screen.view inside (and again every 2 s)
            "/api/v1/connect/audio",                         # C13: authorize(connect.audio.listen) + pc_audio grant inside
            "/api/v1/connect/audio/settings",                # C13 PC-side switch state: this PC only (authorize inside)
            "/api/v1/connect/speak",                         # talk through the PC: authorize(connect.speak) + pc_speak grant inside
            "/api/v1/connect/mic",                           # paired phone, live pc_mic and PC-side checks inside
            "/api/v1/connect/mic/settings",                  # authenticated local desktop session inside
            "/api/v1/connect/camera",                        # paired phone, live pc_cam and PC-side checks inside
            "/api/v1/connect/camera/settings",               # authenticated local desktop session inside
            "/api/v1/connect/input/ws",                      # C11: authorize(connect.input.ready) + the session's own device inside
            "/api/v1/connect/extended-display/status",        # signed-in owner at this PC
            "/api/v1/connect/extended-display/viewer",        # binding checks the device and both grants
            "/app/events",                                   # checks assistant inside
            "/app/login", "/app/devices", "/app/download",   # pairing, the device's own settings, the APK
            "/app/connect-info",                             # the device's own connection details and key state
            "/api/v1/diag/threads",                          # this PC only (checked inside): thread names and CPU time
            "/api/v1/diag/client-stats",                     # this PC only (checked inside): the phone live view's own timing numbers
            "/api/v1/connect/pin",                           # this PC only (checked inside): PIN sign-in from other devices
            "/api/v1/connect/files/shares",                  # this PC only (checked inside): folder paths and history
            "/api/v1/connect/notifications",                 # this PC only (checked inside): the phones' notifications
            "/api/v1/connect/clipboard",                     # this PC only (checked inside): clipboard history
            "/app/mirror",                                   # checks the device and its "mirror" grant inside
            "/api/v1/connect/mirror/view",                   # Iris Desktop only (desktop session)
            "/api/v1/connect/mirror",                        # this PC only (checked inside)
            "/app/outbox/{token}",                           # a one-time token for one device, 10 minutes (C9)
            "/api/v1/connect/calls",                         # this PC only (checked inside): call states
            "/api/v1/health",                                # no data
            "/api/v1/events",                                # Iris Desktop only (desktop session)
            "/api/v1/help/categories",  # help: public product text, sign-in checked inside, no user data
            "/api/v1/help/search",  # help: public product text, sign-in checked inside, no user data
            "/api/v1/help/context",  # help: public product text, sign-in checked inside, no user data
            "/api/v1/help/article/{article_id}",  # help: public product text, sign-in checked inside, no user data
            "/api/v1/help/faq",  # help: public product text, sign-in checked inside, no user data
            "/api/v1/help/flows",  # help: public product text, sign-in checked inside, no user data
            "/api/v1/help/tours", "/api/v1/help/tour/{tour_id}",  # help: public product text, sign-in checked inside, no user data
            "/api/v1/setup/status",                          # this PC only (checked inside): setup progress
            "/api/v1/guide/events",                          # this PC only (checked inside, rule guide.read): overlay drawings
            "/api/v1/connect/pcs", "/api/v1/connect/pcs/find",  # this PC only (checked inside): the other PCs this one is paired with
            "/api/v1/connect/pcs/{pc_id}", "/api/v1/connect/pcs/{pc_id}/files",  # this PC only (checked inside)
            "/api/v1/connect/pcs/{pc_id}/screen",            # this PC only (checked inside), with the app session
            "/api/v1/guide/pill",                            # this PC only (checked inside): confirmation pill events
        }
        missed = []
        for route in self.server.build_app().routes:
            if isinstance(route, Mount):
                continue
            reads = isinstance(route, WebSocketRoute) or (route.methods and "GET" in route.methods)
            if reads and route.path not in open_on_purpose and not hasattr(route.endpoint, "capability"):
                missed.append(route.path)
        self.assertEqual(missed, [], "read routes a phone can use without a grant: add web.needs(...)")

    def test_device_status_report(self):
        self.grant()                                                                 # reporting needs no grant
        reply = self.phone.post("/app/status", json={"battery": 76, "charging": True, "model": "TestPhone 1"},
                                headers=self.headers)
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(app_devices.info(self.device_id)["status"]["battery"], 76)

    def test_only_this_pc_changes_device_settings(self):
        refused = self.phone.post(f"/api/v1/connect/devices/{self.device_id}", json={"grants": ["files.read"]},
                                  headers=self.headers)
        self.assertIn(refused.status_code, (401, 403))                               # a phone can't grant itself
        from tests.web_client import TestClient

        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        with mock.patch.object(self.server, "LOCAL_TOKEN", token_file):
            desk = TestClient(self.server.build_app(), client=LOCAL)
            session = desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]
            auth = {"Authorization": f"Bearer {session}"}
            listed = desk.get("/api/v1/connect/devices", headers=auth).json()
            self.assertIn("files.read", listed["capabilities"])
            self.assertEqual(listed["devices"][0]["name"], "Pixel")
            ok = desk.post(f"/api/v1/connect/devices/{self.device_id}",
                           json={"grants": ["assistant", "files.read"], "name": "My phone"}, headers=auth)
            self.assertEqual(ok.status_code, 200, ok.text)
            self.assertEqual(ok.json()["device"]["name"], "My phone")
            state.pause()
            self.addCleanup(state.resume)
            more = desk.post(f"/api/v1/connect/devices/{self.device_id}",
                             json={"grants": ["assistant", "files.read", "clipboard"]}, headers=auth)
            self.assertEqual(more.status_code, 409)                                  # paused: no new grants
            fewer = desk.post(f"/api/v1/connect/devices/{self.device_id}", json={"grants": ["assistant"]},
                              headers=auth)
            self.assertEqual(fewer.status_code, 200)                                 # but they can be taken away


if __name__ == "__main__":
    unittest.main()
