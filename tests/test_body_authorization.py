"""Request-body authorization (phase 6 review #1, #4, #5, #14): the permission check and the handlers read ONE bounded JSON
body (web.json_body), and every rule that looks at the request fails closed.

Temp data folder only (IsolatedState); the device registry is mocked like the other route tests.
"""
import json
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_core import permissions, state  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402
from tests.test_local_only import device_patches  # noqa: E402

PHONE = {"X-Jarvis-Device": "phone"}
# Routes (from permissions.ROUTES) whose rule reads the body, paired with their action.
# The upload chunk route is raw file bytes by design (web.check(raw=True)); its rule reads nothing from them.
# A spoken answer is audio (raw=True too). Its rule then sees no "allow": false, so it is judged as a yes, the strict side
# (SpokenAnswerIsAudio below).
BODY_ROUTES = sorted((path, action) for path, action in permissions.ROUTES.items()
                     if action in permissions.ACTIONS and permissions.ACTIONS[action].reads_data()
                     and not path.endswith("/chunk") and path != "/api/v1/approve/voice")


def concrete(path):
    return re.sub(r"\{[^}]+\}", "abcdefgh1", path)


class Routes(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server
        from tests.web_client import TestClient

        self.server = server
        self.client = TestClient(server.build_app(), client=("127.0.0.1", 50123), raise_server_exceptions=False)
        for patch in device_patches():
            patch.start()
            self.addCleanup(patch.stop)

    def post(self, url, body, content_type="application/json", headers=PHONE):
        headers = {**(headers or {})}
        if content_type is not None:
            headers["content-type"] = content_type
        return self.client.post(url, content=body, headers=headers)


class EveryBodyReadingRouteFailsClosed(Routes):
    """Route by route: a body the rule cannot read as a JSON object never reaches the rule as "no data"."""

    def test_the_table_is_not_empty(self):
        self.assertGreater(len(BODY_ROUTES), 40)

    # These two handlers validate the grant list they were sent before they ask the rule (the rule needs to know whether grants
    # are being ADDED, which only the body says), so a body without a grant list is their own 400. Still a refusal.
    VALIDATE_FIRST = ("/api/v1/settings/grants",)

    def sweep(self, make, status, label=""):
        for path, action in BODY_ROUTES:
            with self.subTest(path=path, action=action, label=label):
                reply = make(concrete(path))
                if path in self.VALIDATE_FIRST and status == 413:
                    self.assertIn(reply.status_code, (400, 413), f"{label} {path}: {reply.text}")
                else:
                    self.assertEqual(reply.status_code, status, f"{label} {path}: {reply.text}")

    def test_a_non_json_content_type_is_415(self):
        for content_type in ("text/plain", "application/octet-stream", "application/x-www-form-urlencoded", "text/html"):
            self.sweep(lambda url: self.post(url, json.dumps({"on": True, "confirmed": True}), content_type), 415,
                       content_type)

    def test_a_body_over_64_kib_is_413_with_or_without_a_length(self):
        big = json.dumps({"pad": "x" * (web_small() + 10), "on": False, "confirmed": True})
        self.sweep(lambda url: self.post(url, big), 413, "declared")

        def chunks():
            for index in range(0, len(big), 4096):  # a generator body: sent chunked, no Content-Length
                yield big[index:index + 4096].encode()

        self.sweep(lambda url: self.client.post(url, content=chunks(), headers={**PHONE, "content-type": "application/json"}),
                   413, "chunked")

    def test_a_chunked_non_json_body_is_415_and_a_bad_body_is_400(self):
        def chunks():
            yield b'{"on": '
            yield b'true}'

        self.sweep(lambda url: self.client.post(url, content=chunks(), headers={**PHONE, "content-type": "text/plain"}),
                   415, "chunked text/plain")
        for body in ('{"on": tru', "not json", "[1, 2]", '"text"', "null", "5", bytes([0xFF, 0xFE, 0])):
            self.sweep(lambda url: self.post(url, body), 400, repr(body))

    def test_a_refused_body_is_audited(self):
        reply = self.post("/api/v1/settings/secure-screen", "{", "application/json")
        self.assertEqual(reply.status_code, 400)
        entries = [line for line in state.AUDIT.read_text(encoding="utf-8").splitlines() if "unreadable body" in line]
        self.assertTrue(entries)


class SpokenAnswerIsAudio(Routes):
    def test_whatever_is_sent_only_this_pc_gets_past_the_rule(self):
        for body in (b"", b"\x00" * 6400, b'{"allow": false}', b"not json"):
            for content_type in ("application/octet-stream", "application/json", "text/plain"):
                reply = self.client.post("/api/v1/approve/voice?id=" + "a" * 32, content=body,
                                         headers={**PHONE, "content-type": content_type})
                self.assertEqual(reply.status_code, 403, reply.text)


def web_small():
    from jarvis_server import web

    return web.SMALL_BODY


class ChunkedBodiesAreStillRead(Routes):
    """A chunked JSON body is read for real (the rule sees what the handler sees), so it cannot be used to hide fields."""

    def test_a_chunked_secure_screen_on_from_a_phone_is_judged_on_its_content(self):
        state.save_settings({"secure_screen_view": False})

        def chunks():
            yield b'{"on": true, '
            yield b'"confirmed": true}'

        reply = self.client.post("/api/v1/settings/secure-screen", content=chunks(),
                                 headers={**PHONE, "content-type": "application/json"})
        self.assertEqual(reply.status_code, 403, reply.text)  # this PC only: the rule saw "on": true
        self.assertFalse(state.load_settings().get("secure_screen_view"))

    def test_a_phone_with_an_empty_body_cannot_turn_viewing_on_either(self):
        state.save_settings({"secure_screen_view": False})
        for body in (b"", b"{}"):
            reply = self.post("/api/v1/settings/secure-screen", body)
            self.assertIn(reply.status_code, (400, 403), reply.text)  # judged as "on" (no explicit off), then no "on" given
            self.assertFalse(state.load_settings().get("secure_screen_view"))


class TaskAnswerWhilePaused(Routes):
    """task.answer used to be allowed while paused for anything but allow=true, so an unreadable body counted as a denial."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(state, "paused", return_value=True)
        patch.start()
        self.addCleanup(patch.stop)

    def test_only_an_explicit_deny_gets_through_while_paused(self):
        from jarvis_server import api_v1  # noqa: F401

        for body in ({}, {"allow": None}, {"allow": "false"}, {"allow": 0}, {"allow": True}, {"approval_id": "x"}):
            reply = self.post("/api/v1/tasks/abcdefgh1/answer", json.dumps(body))
            self.assertEqual(reply.status_code, 409, f"{body}: {reply.text}")
        reply = self.post("/api/v1/tasks/abcdefgh1/answer", json.dumps({"allow": False, "approval_id": "x"}))
        self.assertNotIn("paused", reply.text.lower(), reply.text)  # reaches the handler (the question is gone: "no longer waiting")

    def test_a_non_json_body_is_refused_while_paused_too(self):
        reply = self.post("/api/v1/tasks/abcdefgh1/answer", json.dumps({"allow": False}), "text/plain")
        self.assertEqual(reply.status_code, 415)


class ReadingASettingWhilePaused(Routes):
    """The camera and microphone settings are judged on the body they were sent; a plain read has no body and must keep working
    while paused (the rule must not mistake "no body" for "a change")."""

    def test_the_pc_can_read_both_settings_while_paused_but_not_change_them(self):
        from jarvis_server import web

        with mock.patch.object(state, "paused", return_value=True), mock.patch.object(
                web, "authorized", return_value=True), mock.patch.object(
                web, "caller", return_value=permissions.Caller("desktop", "", True)):
            for path in ("/api/v1/connect/camera/settings", "/api/v1/connect/mic/settings"):
                self.assertEqual(self.client.get(path).status_code, 200, path)
                self.assertEqual(self.client.post(path, json={"enabled": True}).status_code, 409, path)  # widening waits
                self.assertEqual(self.client.post(path, content=b"{}", headers={"content-type": "application/json"}
                                                  ).status_code, 409, path)  # no value: not taken as "off"


class RulesFailClosed(unittest.TestCase):
    """Rules that read the request, evaluated on data that is missing or unusable."""

    UNUSABLE = ({}, {"x": 1}, {"on": None}, {"on": "false"}, {"on": 0}, {"allow": "no"}, {"enabled": None}, {"adds": None},
                {"adds": 0}, {"action": None}, {"op": []})

    def callables(self, field):
        for name, rule in permissions.ACTIONS.items():
            value = getattr(rule, field)
            if callable(value):
                yield name, value

    def test_nothing_is_allowed_while_paused_on_missing_or_unusable_data(self):
        for name, function in self.callables("while_paused"):
            for data in self.UNUSABLE:
                if name == "control" and data == {"action": None}:
                    continue
                self.assertFalse(function(data), f"{name} allowed while paused on {data}")

    def test_pc_only_rules_that_read_data_need_the_pc_on_missing_data(self):
        for name, function in self.callables("this_pc_only"):
            for data in self.UNUSABLE:
                self.assertTrue(function(data), f"{name} does not need this PC on {data}")

    # Confirmation lambdas that pick the risky operation by naming it ("action in (...)"); an unnamed or unknown operation is
    # refused by that route's handler ("Unknown action" or a validated enum), so "no data" cannot start the risky one.
    NAMED_RISK = {"control", "settings.mode", "settings.keys", "models.import", "models.trust", "live.setup", "models.deep",
                  "models.download", "files.write", "chat.delete", "connect.calls", "privacy.set", "companion.memory.delete"}

    def test_a_confirmation_rule_without_data_asks_unless_the_risk_is_named_by_the_request(self):
        for name, function in self.callables("confirm"):
            if not function({}):
                self.assertIn(name, self.NAMED_RISK, f"{name} needs no confirmation on empty data: classify it")

    def test_the_on_off_settings_need_the_pc_and_a_confirmation_unless_the_request_says_off(self):
        for name in ("settings.local_only", "settings.secure_screen", "settings.secure_screen_control"):
            rule = permissions.ACTIONS[name]
            for data in self.UNUSABLE:
                self.assertTrue(rule.needs_confirm(data), f"{name} {data}")
                self.assertTrue(rule.needs_this_pc(data), f"{name} {data}")
        for name in ("settings.video_engine", "settings.audio_engine"):
            self.assertTrue(permissions.ACTIONS[name].needs_confirm({}), name)

    def test_capabilities_that_depend_on_data_demand_a_grant_on_missing_data(self):
        for name, function in self.callables("capability"):
            self.assertTrue(function({}), f"{name} needs no grant on empty data")

    def test_an_unpaired_caller_is_refused_every_action(self):
        caller = permissions.Caller("phone", "", False, unpaired=True)
        for name in permissions.ACTIONS:
            with mock.patch.object(state, "audit"):
                reason = permissions.authorize(name, {"confirmed": True, "on": False, "allow": False, "adds": False}, caller)
            self.assertIsNotNone(reason, name)
            self.assertEqual(reason[1], 403, name)


class UnresolvedDeviceKey(IsolatedState):
    """An X-Jarvis-Device key that names no paired device is refused, never treated as "a phone with no device id"."""

    def setUp(self):
        super().setUp()
        import voice_call_server as server
        from tests.web_client import TestClient
        from jarvis_core import app_devices

        self.client = TestClient(server.build_app(), client=("127.0.0.1", 50123), raise_server_exceptions=False)
        # The key passes the sign-in check (so only the later layers are under test) but resolves to no device record.
        for patch in (mock.patch.object(app_devices, "check", return_value=True),
                      mock.patch.object(app_devices, "device", return_value=None)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_caller_marks_it_unpaired(self):
        from jarvis_server import web
        from starlette.requests import Request

        request = Request({"type": "http", "method": "POST", "path": "/", "query_string": b"", "client": ("127.0.0.1", 1),
                           "headers": [(b"x-jarvis-device", b"ghost")]})
        who = web.caller(request)
        self.assertTrue(who.unpaired)
        self.assertEqual(who.device, web.UNPAIRED_DEVICE)  # truthy, and never granted anything
        self.assertFalse(who.this_pc)
        from jarvis_core import app_devices

        self.assertFalse(any(app_devices.allowed(who.device, capability) for capability in app_devices.CAPABILITIES))

    def test_direct_actions_are_refused_even_when_the_rule_needs_no_grant(self):
        for path in ("/api/v1/stop", "/api/v1/preferences/set", "/api/v1/reminders/add"):
            reply = self.client.post(path, json={}, headers=PHONE)
            self.assertEqual(reply.status_code, 403, f"{path}: {reply.text}")

    def test_capability_routes_and_device_routes_are_refused(self):
        self.assertEqual(self.client.get("/api/v1/status", headers=PHONE).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/connect/files/shares", headers=PHONE).status_code, 403)

    def test_a_key_that_is_not_signed_in_at_all_is_still_401(self):
        from jarvis_core import app_devices

        with mock.patch.object(app_devices, "check", return_value=False):
            self.assertEqual(self.client.post("/api/v1/stop", json={}, headers=PHONE).status_code, 401)


class NonObjectBodiesAreNot500(Routes):
    """A JSON body that is not an object (a list, a string, null) used to be a 500 in many handlers."""

    def test_handlers_answer_400_for_non_object_json(self):
        for path in ("/api/v1/memory/forget", "/api/v1/preferences/set", "/api/v1/reminders/add",
                     "/api/v1/memory/search", "/api/v1/connect/files/upload", "/api/v1/settings/grants",
                     "/api/v1/connect/devices/abcdefgh1"):
            for body in ("[1]", '"x"', "null", "{"):
                reply = self.post(path, body)
                self.assertEqual(reply.status_code, 400, f"{path} {body}: {reply.text}")

    def test_the_login_route_answers_400_not_500(self):
        for body in ("[1]", "null", "{"):
            reply = self.client.post("/login", content=body, headers={"content-type": "application/json"})
            self.assertEqual(reply.status_code, 400, reply.text)

    def test_a_non_ascii_pin_is_a_wrong_pin_not_a_500(self):
        from jarvis_core.login_guard import LoginGuard

        guard = LoginGuard(self.root / "login-failures.json")
        patch = mock.patch.object(self.server, "_login_guard", guard)
        patch.start()
        self.addCleanup(patch.stop)
        reply = self.client.post("/login", json={"pin": "é中123"})
        self.assertEqual(reply.status_code, 403, reply.text)
        counts = json.loads((self.root / "login-failures.json").read_text(encoding="utf-8"))["callers"]
        self.assertEqual([row["wrong"] for row in counts.values()], [1])  # counted like any wrong PIN

    def test_a_non_json_type_on_a_handler_is_415(self):
        reply = self.post("/api/v1/memory/search", json.dumps({"query": "x"}), "text/plain")
        self.assertEqual(reply.status_code, 415)


if __name__ == "__main__":
    unittest.main()
