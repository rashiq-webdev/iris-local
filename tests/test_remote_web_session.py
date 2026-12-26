"""A browser signed in with the call PIN from another device (security review 2026-12, item 1): it has no device, so it used
to skip every grant check. It now has its own grant set (setting remote_web_grants, "assistant" by default), the owner can turn
PIN sign-in from other devices off, and it can never mint a device with more than it has itself."""
import itertools
import re
import time
import unittest
from pathlib import Path
from unittest import mock

from starlette.routing import Route, WebSocketRoute
from tests.web_client import TestClient
from starlette.websockets import WebSocketDisconnect

from jarvis_core import app_devices, permissions, state
from jarvis_core.permissions import Caller
from tests.test_core import IsolatedState

SERVE = {"X-Forwarded-For": "100.101.102.103", "Tailscale-User-Login": "owner@example.com"}  # what Tailscale Serve adds
REMOTE = Caller("web", "", False)
OLD_REACH = ("screen.view", "screen.input", "agents", "pc.power")

# Actions a remote PIN session may do whatever its grants are: they only stop Iris or take access away.
ONLY_REDUCES = {"request.stop", "task.cancel", "devices.revoke", "connect.input.stop", "control"}
# Every combination of the values the rules look at, so a rule that depends on the request is judged on each branch.
BODIES = [{"confirmed": True, **dict(pairs)} for pairs in itertools.chain(
    [()], *([((key, value),) for value in values] for key, values in {
        "on": (True, False), "adds": (True, False), "enabled": (True, False), "allow": (True, False),
        "action": ("cancel", "pause", "resume", "lock", "scope_set", "unlock", "volume", "remove", "delete", "start", "revoke"),
        "decision": ("deny", "allow"), "kind": ("hangup", "dial", "ring_stop"), "op": ("remove", "delete"),
        "mode": ("safe", "advanced"), "act_mode": ("guide", "drive")}.items()))]


class RemoteSession(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server

        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False),
                      mock.patch("assistant.emergency_stop", return_value=[])):
            patch.start()
            self.addCleanup(patch.stop)
        self.server = server
        self.app = server.build_app()
        self.remote = self.client(SERVE)
        self.local = self.client({})

    def client(self, headers, sign_in=True):
        client = TestClient(self.app, client=("127.0.0.1", 50123), headers=headers, raise_server_exceptions=False)
        if sign_in:
            token = "session-" + ("remote" if headers else "local")
            self.server._sessions[token] = time.time() + 600  # the entry a PIN sign-in makes, also before this version
            client.cookies.set("jarvis_call", token)
        return client

    def grants(self, *names):
        state.save_settings({"remote_web_grants": list(names)})


class RemoteRules(RemoteSession):
    def test_the_default_is_the_assistant_only(self):
        self.assertTrue(permissions.granted(REMOTE, "assistant"))
        for capability in set(app_devices.CAPABILITIES) - {"assistant"}:
            self.assertFalse(permissions.granted(REMOTE, capability), capability)

    def test_every_action_is_refused_unless_its_capability_is_granted(self):
        for grants in ((), ("assistant",), OLD_REACH):
            settings = {**state.DEFAULTS, "remote_web_grants": list(grants)}
            with mock.patch.object(state, "load_settings", return_value=settings), mock.patch.object(state, "audit"):
                for (action, rule), body in itertools.product(permissions.ACTIONS.items(), BODIES):
                    need = rule.needs_capability(body)
                    if need in grants:
                        continue
                    refused = permissions.authorize(action, body, REMOTE)
                    if need:
                        self.assertIsNotNone(refused, f"{action} {body} with {grants}")
                        self.assertEqual(refused[1], 403, f"{action} {body} with {grants}")
                    elif not grants and refused is None:  # needs no grant: only what stops Iris or takes access away
                        self.assertIn(action, ONLY_REDUCES, f"{action} {body} works with no grants at all")

    def test_a_granted_action_goes_ahead(self):
        self.grants("assistant", "screen.input")
        self.assertIsNone(permissions.authorize("screen.input", {}, REMOTE))

    def test_grants_that_only_make_sense_for_a_device_are_never_given(self):
        self.grants("assistant", "files.read", "pc_mic", "screen.secure.control", "nonsense")
        self.assertEqual(permissions.remote_web_grants(), ("assistant",))
        state.save_settings({"remote_web_grants": "assistant"})  # not a list: nothing, never the default
        self.assertEqual(permissions.remote_web_grants(), ())

    def test_this_pc_and_paired_devices_are_unaffected(self):
        self.grants()
        for who in (Caller("desktop", "", True), Caller("web", "", True)):
            self.assertIsNone(permissions.authorize("screen.input", {}, who))
        app_devices.register("Pixel", grants=["screen.input"])
        device = app_devices.devices()[0]["id"]
        self.assertIsNone(permissions.authorize("screen.input", {}, Caller("phone", device, False)))


class RemoteRoutes(RemoteSession):
    def test_the_reported_holes_are_closed(self):
        from jarvis_core import remote_screen, tools_misc

        with mock.patch.object(tools_misc, "capture_jpeg", return_value=b"jpeg") as shot, \
                mock.patch.object(remote_screen, "do_input", return_value={"ok": True}) as play, \
                mock.patch("jarvis_core.unlock.request_unlock", return_value={"ok": True}) as unlock:
            self.assertEqual(self.remote.get("/screen").status_code, 403)
            self.assertEqual(self.remote.post("/screen/input", json={"action": "click", "x": .5, "y": .5}).status_code, 403)
            self.assertEqual(self.remote.post("/control", json={"action": "unlock", "confirmed": True}).status_code, 403)
            self.assertEqual(self.remote.post("/claude/send", json={"session": "s", "message": "m", "confirmed": True}).status_code, 403)
            shot.assert_not_called(), play.assert_not_called(), unlock.assert_not_called()
            self.assertEqual(self.local.get("/screen").status_code, 200)  # the HUD on this PC still works

    def test_every_route_wrapped_by_needs(self):
        wrapped = [route for route in self.app.routes if isinstance(route, Route) and hasattr(route.endpoint, "capability")]
        self.assertGreater(len(wrapped), 60)
        for route in wrapped:
            self.grants(*(set(permissions.REMOTE_WEB_CHOICES) - {route.endpoint.capability}))
            for method in route.methods - {"HEAD", "OPTIONS"}:
                reply = self.remote.request(method, re.sub(r"\{[^}]*\}", "x1", route.path), json={} if method == "POST" else None)
                self.assertEqual(reply.status_code, 403, f"{method} {route.path} needs {route.endpoint.capability}")

    # What a remote PIN session with no grants at all may still reach: the page and sign-in shell, help text, and stopping.
    WITHOUT_GRANTS = {
        "/", "/hud.js", "/sw.js", "/manifest.webmanifest", "/app/live", "/app/live.js", "/api/v1/health", "/status", "/hangup",
        "/login", "/app/login", "/app/register", "/connect/pair", "/connect/pair/begin", "/app/outbox/{token}",
        "/stop", "/api/v1/stop", "/api/v1/chat/stop", "/api/v1/live/chat/stop",
        "/api/v1/tasks/{task_id}/cancel", "/api/v1/agent/tasks/{task_id}/stop", "/api/v1/live/tts/cancel",
        "/app/devices", "/app/devices/revoke", "/api/v1/devices/revoke", "/api/v1/connect/input/stop",
        "/push/key", "/push/unsubscribe", "/app/download",
        "/api/v1/help/categories", "/api/v1/help/search", "/api/v1/help/context", "/api/v1/help/article/{article_id}",
        "/api/v1/help/faq", "/api/v1/help/flows", "/api/v1/help/tours", "/api/v1/help/tour/{tour_id}",
        "/api/v1/help/troubleshoot/quick", "/api/v1/help/troubleshoot/run", "/api/v1/help/ask",
    }

    def test_with_no_grants_every_other_route_refuses(self):
        self.grants()
        opened = []
        offline = OSError("no network in tests")
        with mock.patch("subprocess.run", side_effect=offline), mock.patch("subprocess.Popen", side_effect=offline), \
                mock.patch("socket.create_connection", side_effect=offline), mock.patch("socket.getaddrinfo", side_effect=offline):
            for route in self.app.routes:
                if not isinstance(route, Route) or route.path in self.WITHOUT_GRANTS:
                    continue
                for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
                    reply = self.remote.request(method, re.sub(r"\{[^}]*\}", "x1", route.path),
                                                json={"confirmed": True, "on": True, "grants": []} if method == "POST" else None)
                    if reply.status_code not in (401, 403):
                        opened.append(f"{method} {route.path} -> {reply.status_code}")
        self.assertEqual([], opened)

    def test_every_websocket_refuses_it(self):
        self.grants("assistant")
        opened = []
        for route in self.app.routes:
            if not isinstance(route, WebSocketRoute) or route.path.startswith("/livekit"):
                continue
            try:
                with self.remote.websocket_connect(route.path) as socket:
                    message = socket.receive()
                    if message.get("type") != "websocket.close":
                        opened.append(route.path)
            except WebSocketDisconnect:
                pass
        self.assertEqual([], opened)

    def test_a_running_screen_view_stops_when_the_grant_goes(self):
        # The streams check again every two seconds; that check used to look at paired devices only.
        self.grants("screen.view")
        self.assertTrue(permissions.granted(REMOTE, "screen.view"))
        self.grants("assistant")
        self.assertFalse(permissions.granted(REMOTE, "screen.view"))
        source = (Path(__file__).parents[1] / "jarvis_server" / "screen.py").read_text(encoding="utf-8")
        self.assertEqual(source.count('if not permissions.granted(who, "screen.view"):'), 3)

    def test_the_alert_feed_needs_the_assistant_grant(self):
        self.assertEqual(self.remote.get("/app/events").status_code, 200)
        self.grants("screen.view")
        self.assertEqual(self.remote.get("/app/events").status_code, 403)

    def test_refusals_are_audited(self):
        self.remote.get("/screen")
        self.assertTrue(any(item["kind"] == "direct_action" and item["outcome"] == "refused" for item in state.recent_audit()))


class RegisterFromAPinSession(RemoteSession):
    def register(self, client):
        return client.post("/app/register", json={"name": "Pixel"})

    def test_a_device_gets_only_what_the_session_has(self):
        self.assertEqual(self.register(self.remote).status_code, 200)
        self.assertEqual(app_devices.devices()[0]["grants"], ["assistant"])

    def test_a_wider_session_passes_on_exactly_its_own_grants(self):
        self.grants("assistant", "screen.view")
        self.register(self.remote)
        self.assertEqual(sorted(app_devices.devices()[0]["grants"]), ["assistant", "screen.view"])

    def test_a_paired_device_cannot_mint_another_device(self):
        app_devices.register("Pixel", grants=[])
        self.server._sessions.add("device-session", time.time() + 600, app_devices.devices()[0]["id"])
        phone = self.client(SERVE, sign_in=False)
        phone.cookies.set("jarvis_call", "device-session")
        self.assertEqual(self.register(phone).status_code, 403)
        self.assertEqual(len(app_devices.devices()), 1)


class SayingYesFromAPinSession(RemoteSession):
    def waiting(self):
        import threading

        pending = {"id": "ab" * 16, "summary": "Send the file", "event": threading.Event(), "answer": None}
        patch = mock.patch.dict(self.server.LIVE, {"pending": pending})
        patch.start()
        self.addCleanup(patch.stop)
        return pending

    def test_it_can_say_no_but_not_yes_to_a_waiting_action(self):
        self.grants(*permissions.REMOTE_WEB_CHOICES)
        for path in ("/approve", "/api/v1/approve"):
            pending = self.waiting()
            for body in ({"allow": True}, {}, {"allow": "false"}):
                reply = self.remote.post(path, json={"id": pending["id"], **body})
                self.assertEqual(reply.status_code, 403, body)
                self.assertFalse(pending["event"].is_set())
            self.assertIn("paired phone", reply.json()["error"])
            for sound in (b"\x00" * 6400, b'{"allow": false}'):  # audio: never read as a no
                self.assertEqual(self.remote.post("/api/v1/approve/voice?id=" + pending["id"], content=sound).status_code, 403)
            self.assertFalse(pending["event"].is_set())
            self.assertEqual(self.remote.post(path, json={"id": pending["id"], "allow": False}).status_code, 200)
            self.assertIs(pending["answer"], False)

    def test_this_pc_and_a_paired_phone_still_can(self):
        key = app_devices.register("Pixel", grants=["assistant"])
        for client in (self.local, self.client({**SERVE, "X-Jarvis-Device": key}, sign_in=False)):
            pending = self.waiting()
            self.assertEqual(client.post("/api/v1/approve", json={"id": pending["id"], "allow": True}).status_code, 200)
            self.assertIs(pending["answer"], True)

    def test_the_same_for_a_background_task(self):
        for path in ("/api/v1/tasks/x1/answer", "/api/v1/agent/tasks/x1/answer"):
            self.assertEqual(self.remote.post(path, json={"allow": True, "confirmed": True}).status_code, 403, path)
            self.assertNotEqual(self.remote.post(path, json={"allow": False}).status_code, 403, path)


    def test_a_phone_registered_with_the_pin_cannot_say_yes_until_the_owner_trusts_it(self):
        self.grants("assistant", "agents")
        key = self.remote.post("/app/register", json={"name": "Pixel"}).json()["device_key"]
        phone = self.client({**SERVE, "X-Jarvis-Device": key}, sign_in=False)
        device = app_devices.devices()[0]["id"]
        self.assertTrue(app_devices.devices()[0]["by_pin"])
        say = lambda pending, allow: phone.post("/api/v1/approve", json={"id": pending["id"], "allow": allow}).status_code  # noqa: E731
        pending = self.waiting()
        self.assertEqual(say(pending, True), 403)
        self.assertFalse(pending["event"].is_set())
        self.assertEqual(phone.post("/claude/approve", json={"id": "0" * 32, "decision": "allow"}).status_code, 403)
        self.assertEqual(say(pending, False), 200)
        app_devices.update(device, name="Mine", trusted=False)        # other changes don't vouch for it
        self.assertEqual(say(self.waiting(), True), 403)
        app_devices.update(device, trusted=True)
        self.assertEqual(say(self.waiting(), True), 200)
        app_devices.update(device, trusted=False)                     # once vouched for, it stays a known phone
        self.assertEqual(say(self.waiting(), True), 200)

    def test_registering_on_this_pc_and_pairing_need_no_second_yes(self):
        self.assertEqual(self.local.post("/app/register", json={"name": "Pixel"}).status_code, 200)
        app_devices.register("Paired", kind="phone", public_key="a2V5")
        self.assertEqual([d["by_pin"] for d in app_devices.devices()], [False, False])

    def test_accepting_its_security_key_vouches_for_it(self):
        app_devices.register("Pixel", by_pin=True)
        device = app_devices.devices()[0]["id"]
        with mock.patch("jarvis_core.connect_identity.normalize", side_effect=lambda key: key), \
                mock.patch("jarvis_core.connect_identity.fingerprint", return_value="AA"):
            app_devices.offer_key(device, "key")
            self.assertTrue(app_devices.by_pin(device))               # offering one is not enough
            app_devices.update(device, accept_key=True)
        self.assertFalse(app_devices.by_pin(device))

    def test_the_same_for_a_coding_agents_prompt(self):
        self.grants("assistant", "agents")
        for path in ("/claude/approve", "/api/v1/agents/answer"):
            for body in ({"decision": "allow"}, {"decision": "always-0"}, {"decision": "yes_auto"}, {},
                         {"answers": {"Which?": "A"}}, {"decision": "deny", "answers": {"Which?": "A"}}):
                self.assertEqual(self.remote.post(path, json={"id": "0" * 32, **body}).status_code, 403, body)
            for choice in ("deny", "keep"):
                self.assertEqual(self.remote.post(path, json={"id": "0" * 32, "decision": choice}).status_code, 410, choice)


class TurningPinSignInOff(RemoteSession):
    def test_it_ends_remote_sessions_and_refuses_new_ones_but_not_this_pc(self):
        state.save_settings({"call_pin": "482916"})
        self.assertEqual(self.remote.get("/api/v1/preferences").status_code, 200)
        state.save_settings({"remote_pin_sign_in": False})
        self.assertEqual(self.remote.get("/api/v1/preferences").status_code, 401)
        self.assertEqual(self.register(), 401)
        refused = self.client(SERVE, sign_in=False).post("/login", json={"pin": "482916"})
        self.assertEqual(refused.status_code, 403)
        self.assertIn("turned off", refused.json()["error"])
        self.assertEqual(self.local.get("/api/v1/preferences").status_code, 200)
        self.assertEqual(self.client({}, sign_in=False).post("/login", json={"pin": "482916"}).status_code, 200)

    def register(self):
        return self.remote.post("/app/register", json={"name": "Pixel"}).status_code

    def test_a_paired_device_keeps_working(self):
        key = app_devices.register("Pixel", grants=["assistant"])
        state.save_settings({"remote_pin_sign_in": False})
        phone = self.client({**SERVE, "X-Jarvis-Device": key}, sign_in=False)
        self.assertEqual(phone.get("/api/v1/preferences").status_code, 200)

    def test_only_this_pc_changes_it(self):
        url = "/api/v1/connect/pin"
        self.grants(*OLD_REACH, "assistant")
        self.assertEqual(self.remote.get(url).status_code, 403)
        self.assertEqual(self.remote.post(url, json={"remote_sign_in": True}).status_code, 403)
        self.grants("assistant")
        shown = self.local.get(url).json()
        self.assertEqual((shown["remote_sign_in"], shown["grants"]), (True, ["assistant"]))
        self.assertEqual(set(shown["choices"]), set(permissions.REMOTE_WEB_CHOICES))
        reply = self.local.post(url, json={"remote_sign_in": False, "grants": ["assistant", "screen.view"]})
        self.assertEqual(reply.status_code, 200)
        self.assertIs(state.load_settings()["remote_pin_sign_in"], False)
        self.assertEqual(state.load_settings()["remote_web_grants"], ["assistant", "screen.view"])
        for bad in ({"remote_sign_in": "yes"}, {"grants": ["files.read"]}, {"grants": "assistant"}, {}):
            self.assertEqual(self.local.post(url, json=bad).status_code, 400, bad)

    def test_while_paused_it_can_only_be_narrowed(self):
        state.save_settings({"remote_pin_sign_in": False})
        state.pause()
        url = "/api/v1/connect/pin"
        self.assertEqual(self.local.post(url, json={"remote_sign_in": True, "adds": False}).status_code, 409)
        self.assertEqual(self.local.post(url, json={"grants": ["assistant", "agents"]}).status_code, 409)
        self.assertEqual(self.local.post(url, json={"grants": []}).status_code, 200)

    def test_it_suggests_turning_pin_sign_in_off_once_a_phone_has_a_pinned_key(self):
        url = "/api/v1/connect/pin"
        self.assertFalse(self.local.get(url).json()["suggest_off"])
        with mock.patch.object(app_devices, "devices", return_value=[{"identity": {"state": "pinned"}}]):
            self.assertTrue(self.local.get(url).json()["suggest_off"])
            state.save_settings({"remote_pin_sign_in": False})
            self.assertFalse(self.local.get(url).json()["suggest_off"])


class CommandLine(IsolatedState):
    def run_cli(self, *args):
        import contextlib
        import io
        import settings as cli

        out = io.StringIO()
        with mock.patch("sys.argv", ["iris-settings", "remote-pin", *args]), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            cli.main()
        return out.getvalue()

    def test_a_pc_without_the_desktop_app_can_change_it(self):
        self.assertIn('"remote_pin_sign_in": false', self.run_cli("off"))
        self.assertEqual(permissions.remote_web_grants(), ())
        self.run_cli("on"), self.run_cli("allow", "assistant", "screen.view")
        self.assertEqual(permissions.remote_web_grants(), ("assistant", "screen.view"))
        with self.assertRaises(SystemExit):
            self.run_cli("allow", "files.read")


class CappedAudit(IsolatedState):
    def test_a_flood_of_the_same_refusal_is_counted_not_written_line_by_line(self):
        with mock.patch.object(state.time, "monotonic", return_value=1000.0):
            for _ in range(500):
                state.audit_capped("voice_call", "refused", {"why": "x"})
            state.audit_capped("voice_call", "refused", {"why": "another reason"})
        self.assertEqual(len(state.recent_audit(1000)), state.AUDIT_CAP + 1)
        with mock.patch.object(state.time, "monotonic", return_value=1061.0):
            state.audit_capped("voice_call", "refused", {"why": "x"})
        self.assertEqual(state.recent_audit(1)[0]["details"].count("480"), 1)  # how many were left out


if __name__ == "__main__":
    unittest.main()
