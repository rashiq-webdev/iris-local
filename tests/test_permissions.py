"""One permission check for every route (Jarvis 2.0 milestone 3.3, finding M7: jarvis_core/permissions.py)."""
from pathlib import Path
import sys
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import permissions, state  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402


class Refused(Exception):
    pass


class RouteInventoryTests(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server
        from starlette.routing import Route

        self.server = server
        self.post_routes = {route.path: route for route in server.build_app().routes
                            if isinstance(route, Route) and "POST" in (route.methods or ())}

    def test_every_post_route_is_classified(self):
        missing = sorted(set(self.post_routes) - set(permissions.ROUTES))
        self.assertEqual(missing, [], "new POST routes must be added to permissions.ROUTES")
        stale = sorted(set(permissions.ROUTES) - set(self.post_routes))
        self.assertEqual(stale, [], "permissions.ROUTES lists routes that no longer exist")
        for path, guard in permissions.ROUTES.items():
            self.assertTrue(guard in permissions.ACTIONS or guard in ("assistant", "sign-in", "read"), path)

    def test_every_action_route_goes_through_authorize(self):
        # Each action route, signed in, must reach permissions.authorize with its own action before doing anything.
        from starlette.testclient import TestClient

        from jarvis_server import web

        app = self.server.build_app()
        client = TestClient(app, client=("127.0.0.1", 50123), raise_server_exceptions=False)
        seen = []

        def spy(action, data=None, caller=None, **options):
            seen.append(action)
            raise Refused(action)

        # Some routes answer "paused" or "PC locked" before they reach the permission check; pin both so the result
        # never depends on whether the machine running the test is locked.
        with mock.patch.object(web, "authorized", return_value=True), \
                mock.patch.object(permissions, "authorize", side_effect=spy), \
                mock.patch.object(state, "paused", return_value=False), \
                mock.patch.object(self.server, "pc_locked", return_value=False):
            for path, guard in permissions.ROUTES.items():
                if guard not in permissions.ACTIONS:
                    continue
                seen.clear()
                url = path.replace("{task_id}", "t1").replace("{name}", "web").replace("{entry_id}", "1") \
                    .replace("{watch_id}", "1")
                body = {"action": "pause", "id": "0" * 32, "grants": [], "mode": "safe", "path": "x", "on": True,
                        "session": "s", "message": "m", "task": "t", "confirmed": True}
                client.post(url, json=body, headers={"X-Jarvis-Device": "phone-1"} if "app/" in path or "wake" in path
                            or ("brain" in path and "ai-hub" not in path) else {})
                self.assertIn(guard, seen, f"{path} did not go through authorize({guard!r})")


class RuleTests(IsolatedState):
    def test_paused_allows_only_stopping_and_taking_away(self):
        here = permissions.Caller("desktop", "", True)
        state.pause()
        self.addCleanup(state.resume)
        refused = lambda action, data=None: permissions.authorize(action, data or {}, here)  # noqa: E731
        self.assertIsNone(refused("request.stop"))
        self.assertIsNone(refused("control", {"action": "pause"}))
        self.assertIsNone(refused("control", {"action": "scope_set", "scope": "safe"}))
        self.assertEqual(refused("control", {"action": "scope_set", "scope": "all", "confirmed": True})[1], 409)
        self.assertEqual(refused("control", {"action": "unlock"})[1], 409)
        self.assertIsNone(refused("settings.mode", {"mode": "safe"}))
        self.assertEqual(refused("settings.mode", {"mode": "assistant"})[1], 409)
        self.assertIsNone(refused("settings.grants", {"adds": False}))
        self.assertEqual(refused("settings.grants", {"adds": True})[1], 409)
        self.assertIsNone(refused("agent.answer", {"decision": "deny"}))
        self.assertEqual(refused("agent.answer", {"decision": "allow"})[1], 409)
        self.assertEqual(refused("claude.send", {"confirmed": True})[1], 409)
        self.assertIsNone(refused("voice.lock", {"action": "on"}))
        self.assertEqual(refused("voice.lock", {"action": "off"})[1], 409)

    def test_safe_mode_confirmation_and_device_scope(self):
        granted = mock.patch("jarvis_core.app_devices.allowed", return_value=True)  # a paired phone with its grants
        granted.start()
        self.addCleanup(granted.stop)
        phone = permissions.Caller("phone", "phone-1", False)
        here = permissions.Caller("desktop", "", True)
        self.assertEqual(permissions.authorize("settings.mode", {"mode": "advanced", "confirmed": True}, phone)[1], 403)
        self.assertEqual(permissions.authorize("settings.mode", {"mode": "advanced"}, here)[1], 400)
        self.assertIsNone(permissions.authorize("settings.mode", {"mode": "advanced", "confirmed": True}, here))
        self.assertEqual(permissions.authorize("control", {"action": "scope_set", "scope": "all"}, phone)[1], 400)
        self.assertEqual(permissions.authorize("claude.send", {}, phone)[1], 400)
        state.save_settings({"mode": "safe"})
        self.assertEqual(permissions.authorize("claude.send", {"confirmed": True}, phone)[1], 403)
        self.assertIsNone(permissions.authorize("pc.unlock", {"confirmed": True}, phone))  # not a coding action
        import json

        details = [json.loads(json.loads(line)["details"]) for line in state.AUDIT.read_text(encoding="utf-8").splitlines()
                   if json.loads(line)["kind"] == "direct_action"]
        self.assertIn({"action": "pc.unlock", "channel": "phone", "device": "phone-1"}, details)  # who, from where

    def test_tool_rules_shared_with_the_broker(self):
        decide = permissions.tool_decision
        self.assertEqual(decide("read", channel="unattended", mode="assistant")[0], "allow")
        self.assertEqual(decide("routine", channel="unattended", mode="assistant")[0], "deny")
        self.assertEqual(decide("routine", channel="dashboard", mode="safe")[0], "deny")
        self.assertEqual(decide("advanced", channel="dashboard", mode="assistant")[0], "deny")
        self.assertEqual(decide("consequential", channel="voice", mode="advanced", can_confirm=True)[0], "deny")
        self.assertEqual(decide("consequential", channel="dashboard", mode="assistant", grant="desktop_input",
                                grants=["desktop_input"])[0], "allow")
        self.assertEqual(decide("consequential", channel="dashboard", mode="assistant", can_confirm=True)[0], "confirm")
        self.assertEqual(decide("consequential", channel="dashboard", mode="assistant")[0], "deny")


if __name__ == "__main__":
    unittest.main()
