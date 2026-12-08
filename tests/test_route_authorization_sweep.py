"""Fail-closed authorization sweep over EVERY route the server registers (phase 6 closure).

A new route cannot be added without a decision: it either refuses an anonymous caller (401/403, checked by really calling it)
or it is listed in PUBLIC below with the reason it is open. POST routes must also be classified in permissions.ROUTES (see
test_permissions), and no handler may read a JSON body around web.json_body (415/413/400), except the bounded binary
readers listed here."""
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from starlette.routing import Mount, Route, WebSocketRoute
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from jarvis_core import permissions, state
from tests.test_core import IsolatedState

ROOT = Path(__file__).resolve().parent.parent

# (method, path) -> why an anonymous caller may reach it. Everything else must answer 401 or 403.
PUBLIC = {
    ("GET", "/"): "the HUD page (static HTML; sign-in happens in it)",
    ("GET", "/hud.js"): "static script",
    ("GET", "/sw.js"): "service worker (static)",
    ("GET", "/manifest.webmanifest"): "static manifest",
    ("GET", "/api/v1/health"): "liveness and build id only",
    ("GET", "/status"): "answers {authorized: false} to an anonymous caller",
    ("POST", "/hangup"): "returns {ok} and changes nothing",
    ("POST", "/connect/pair"): "pairing code is the credential (single use, rate limited)",
    ("POST", "/connect/pair/begin"): "a one-time nonce for the pairing proof: only on the home-network listener, only while a pairing is open",
    ("GET", "/app/live"): "static Live page shell",
    ("GET", "/app/live.js"): "static Live page script",
    ("GET", "/app/login"): "device-key sign-in (needs a device key and signature to succeed)",
    ("POST", "/app/register"): "device registration (needs the owner's PIN or token)",
    ("GET", "/app/outbox/{token}"): "the unguessable 10 minute token is the permission (design, phase 6 server finding 10)",
}
# Reached anonymously but refused with something other than 401/403 because the credential is in the request itself.
ANON_STATUS = {("POST", "/connect/pair"): {400}, ("POST", "/connect/pair/begin"): {400}, ("GET", "/app/outbox/{token}"): {404}, ("POST", "/app/register"): {400, 401, 403},
               ("GET", "/app/login"): {400, 401, 403}}
# Open WebSockets must not exist; every WebSocket route has to refuse an anonymous peer.
BINARY_BODY_READERS = {"jarvis_server/phone_app.py", "jarvis_server/voice.py"}  # bounded audio / zip / relay bodies, each size-checked


def concrete(path):
    return re.sub(r"\{[^}]*\}", "x1", path)


class AnonymousSweep(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server

        self.app = server.build_app()
        # a remote peer (documentation address), no cookie, no bearer token, no device key
        self.client = TestClient(self.app, client=("203.0.113.9", 50123), raise_server_exceptions=False)

    def http_routes(self):
        for route in self.app.routes:
            if isinstance(route, Route):
                for method in sorted(route.methods or ()):
                    if method not in ("HEAD", "OPTIONS"):
                        yield method, route.path

    def test_every_http_route_refuses_an_anonymous_caller_unless_it_is_listed_public(self):
        open_routes, count = [], 0
        for method, path in self.http_routes():
            count += 1
            response = self.client.request(method, concrete(path), json={} if method == "POST" else None)
            if (method, path) in PUBLIC:
                continue
            if response.status_code not in (401, 403):
                open_routes.append(f"{method} {path} -> {response.status_code}")
        self.assertGreater(count, 150)
        self.assertEqual([], open_routes, "these routes answered an anonymous caller: sign-in check missing, or add to PUBLIC with a reason")

    def test_public_routes_that_take_a_credential_in_the_request_refuse_a_bare_call(self):
        for (method, path), allowed in ANON_STATUS.items():
            response = self.client.request(method, concrete(path), json={} if method == "POST" else None)
            self.assertIn(response.status_code, allowed, f"{method} {path}")

    def test_the_public_list_has_no_stale_entries(self):
        live = set(self.http_routes())
        self.assertEqual([], sorted(set(PUBLIC) - live), "PUBLIC lists routes that no longer exist")

    def test_every_websocket_refuses_an_anonymous_peer(self):
        sockets = [route.path for route in self.app.routes if isinstance(route, WebSocketRoute)]
        self.assertGreater(len(sockets), 8)
        accepted = []
        for path in sockets:
            try:
                with self.client.websocket_connect(concrete(path)) as socket:
                    accepted.append(f"{path} -> {socket.receive().get('type')}")
            except WebSocketDisconnect:
                pass  # refused at the handshake or closed at once (4401 / 4403 / 1008)
        self.assertEqual([], accepted, "a WebSocket accepted an anonymous peer")

    def test_only_the_static_folder_is_mounted(self):
        mounts = [route.path for route in self.app.routes if isinstance(route, Mount)]
        self.assertEqual(["/static"], mounts)

    def test_post_routes_are_all_classified(self):
        posts = {path for method, path in self.http_routes() if method == "POST"}
        self.assertEqual([], sorted(posts - set(permissions.ROUTES)))


class BodyReadersUseTheSharedReader(unittest.TestCase):
    def test_no_handler_parses_a_json_body_around_json_body(self):
        offenders = []
        for source in sorted((ROOT / "jarvis_server").glob("*.py")):
            if source.name == "web.py":
                continue
            for number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
                if "request.json()" in line or re.search(r"json\.loads\(\s*await\s+request\.body", line):
                    offenders.append(f"{source.name}:{number}")
        self.assertEqual([], offenders, "read JSON bodies with web.json_body (415 / 413 / 400)")

    def test_raw_body_readers_are_the_known_bounded_ones(self):
        users = {f"jarvis_server/{source.name}" for source in (ROOT / "jarvis_server").glob("*.py")
                 if source.name != "web.py" and "await request.body()" in source.read_text(encoding="utf-8")}
        self.assertLessEqual(users, BINARY_BODY_READERS, "a new raw body reader: bound it, then list it here")


if __name__ == "__main__":
    unittest.main()
