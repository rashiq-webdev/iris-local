"""The main server answers only to its own names, so DNS rebinding gets nothing (security review item 5)."""
import json
import unittest
from unittest import mock

from starlette.websockets import WebSocketDisconnect

import voice_call_server as server
from jarvis_core import remote_access, state
from tests.test_core import IsolatedState
from tests.web_client import TestClient

HERE = ("127.0.0.1", 50123)
TAILNET = "jarvis-pc.example.ts.net"
SERVE = {"Web": {f"{TAILNET}:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:8765"}}}}}
STATUS = {"BackendState": "Running", "Self": {"DNSName": f"{TAILNET}."}}


class HostGuardTests(IsolatedState):
    def setUp(self):
        super().setUp()
        self.app = server.build_app()

    def status(self, host, path="/status", **options):
        return TestClient(self.app, client=HERE).get(path, headers={"host": host}, **options).status_code

    def test_this_pcs_own_names_work(self):
        for host in ("127.0.0.1:8765", "localhost:8765", "LocalHost:8765", "[::1]:8765", TAILNET, f"{TAILNET}:443"):
            self.assertEqual(self.status(host), 200, host)

    def test_every_other_host_is_refused_before_a_route_runs(self):
        for host in ("evil.example", "evil.example:8765", "127.0.0.1", "127.0.0.1:80", "localhost", "127.0.0.1.evil.example:8765",
                     "evil.example/127.0.0.1:8765", "127.0.0.1:8765.evil.example", "", "0.0.0.0:8765", "testserver",
                     "other-pc.example.ts.net", f"{TAILNET}:8443", f"{TAILNET}.evil.example", f"evil-{TAILNET}"):
            self.assertEqual(self.status(host), 421, host)

    def test_the_routes_a_rebinding_page_wants_are_refused_and_audited(self):
        client = TestClient(self.app, client=HERE, headers={"host": "evil.example:8765"})
        for path in ("/login", "/connect/pair", "/app/register", "/local-login", "/api/v1/session", "/no-such-route"):
            self.assertEqual(client.post(path, json={}).status_code, 421, path)
        text = state.AUDIT.read_text(encoding="utf-8")
        self.assertIn("host_check", text)
        self.assertIn("evil.example", text)

    def test_a_flood_of_bad_hosts_does_not_fill_the_audit_log(self):
        for _ in range(60):
            self.status("flood.example")
        self.assertLessEqual(state.AUDIT.read_text(encoding="utf-8").count("flood.example"), state.AUDIT_CAP)

    def test_a_websocket_with_another_host_is_closed_before_it_opens(self):
        client = TestClient(self.app, client=HERE)
        for path in ("/screen/ws", "/screen/video", "/api/v1/connect/audio"):
            with self.assertRaises(WebSocketDisconnect) as closed, client.websocket_connect(path, headers={"host": "evil.example:8765"}):
                pass
            self.assertEqual(closed.exception.code, 4403, path)
        with self.assertRaises(WebSocketDisconnect) as closed, client.websocket_connect("/screen/ws"):
            pass
        self.assertNotEqual(closed.exception.code, 4403)  # the right host: the route itself says "not signed in"

    def test_two_host_headers_or_none_are_refused(self):
        import asyncio

        async def ask(hosts):
            sent = []

            async def send(message):
                sent.append(message)

            async def receive():
                return {"type": "http.request", "body": b"", "more_body": False}

            await self.app({"type": "http", "method": "GET", "path": "/status", "raw_path": b"/status", "query_string": b"",
                            "headers": [(b"host", host) for host in hosts], "client": HERE, "server": ("127.0.0.1", 8765),
                            "scheme": "http", "http_version": "1.1", "asgi": {"version": "3.0"}}, receive, send)
            return sent[0]["status"]

        self.assertEqual(asyncio.run(ask([])), 421)
        self.assertEqual(asyncio.run(ask([b"127.0.0.1:8765", b"evil.example"])), 421)
        self.assertEqual(asyncio.run(ask([b"127.0.0.1:8765"])), 200)

    def test_a_client_cannot_claim_to_be_the_home_network_listener(self):
        client = TestClient(self.app, client=HERE, headers={"host": "evil.example", "jarvis_transport": "lan", "x-jarvis-transport": "lan"})
        self.assertEqual(client.get("/status").status_code, 421)

    def test_the_tailnet_name_is_never_this_pc(self):
        """Even when nothing says the request was forwarded, a request for the tailnet name came through Serve."""
        reply = TestClient(self.app, client=HERE, headers={"host": TAILNET}).post("/api/v1/session", json={"token": "x"})
        self.assertEqual(reply.status_code, 403)
        self.assertIn("only works on the PC itself", reply.text)


class TailnetNameTests(unittest.TestCase):
    def setUp(self):
        from jarvis_core import host_guard

        self.guard = host_guard
        patch = mock.patch.dict(host_guard._known, {"names": frozenset(), "at": -1e9})
        patch.start()
        self.addCleanup(patch.stop)

    def test_only_names_that_serve_sends_here_are_read(self):
        def read(serve):
            with mock.patch.object(remote_access, "_tailscale", return_value="tailscale"), mock.patch.object(
                    remote_access, "_json", side_effect=lambda exe, *args: serve if args[0] == "serve" else STATUS):
                return remote_access.served_hosts()

        self.assertEqual(read(SERVE), {TAILNET, f"{TAILNET}:443"})
        self.assertEqual(read({"Web": {f"{TAILNET}:8443": SERVE["Web"][f"{TAILNET}:443"]}}), {f"{TAILNET}:8443"})
        for nothing in ({}, {"Web": None}, {"Web": {f"{TAILNET}:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3000"}}}}},
                        {"Web": {"other.example.ts.net:443": SERVE["Web"][f"{TAILNET}:443"]}}):
            self.assertEqual(read(nothing), set(), nothing)

    def test_tailscale_is_not_asked_for_other_names_nor_on_every_request(self):
        with mock.patch.object(remote_access, "served_hosts", return_value={TAILNET}) as asked:
            self.assertFalse(self.guard.tailnet_host("evil.example"))
            self.assertEqual(asked.call_count, 0)
            for _ in range(20):
                self.assertTrue(self.guard.tailnet_host(TAILNET))
                self.assertFalse(self.guard.tailnet_host("evil.other.ts.net"))
            self.assertEqual(asked.call_count, 1)

    def test_the_name_is_kept_when_tailscale_does_not_answer_and_dropped_when_it_stops_serving(self):
        with mock.patch.object(remote_access, "served_hosts", return_value={TAILNET}):
            self.assertTrue(self.guard.tailnet_host(TAILNET))
        self.guard._known["at"] = -1e9
        with mock.patch.object(remote_access, "served_hosts", side_effect=RuntimeError("no answer")):
            self.assertTrue(self.guard.tailnet_host(TAILNET))
        self.guard._known["at"] = -1e9
        with mock.patch.object(remote_access, "served_hosts", return_value=set()):
            self.assertFalse(self.guard.tailnet_host(TAILNET))


if __name__ == "__main__":
    unittest.main()
