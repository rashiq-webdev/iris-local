"""The private-VPN listener (jarvis_core/connect_vpn.py): default-deny guard, signed device requests, transport-bound
web sessions, off by default. The security tests here run the real ASGI app behind the real guard."""
import asyncio
import contextlib
import datetime
import hashlib
import json
from pathlib import Path
import socket
import ssl
import sys
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import app_devices, connect_identity, connect_lan, connect_vpn, livekit_server, state  # noqa: E402
from tests.test_connect_pairing import new_key, sign2  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

DOMAIN = "jarvis-vpn.example.org"
PHONE = ("10.77.0.3", 50555)
BIND = "10.77.0.2"
TAILNET_HEADERS = {"Tailscale-User-Login": "owner@example.com"}


def make_certificate(folder, domain=DOMAIN, days=90, names=None):
    """A throwaway certificate and key named like Let's Encrypt's files (<domain>.crt / .key) in `folder`."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, domain)])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=2))
            .not_valid_after(now + datetime.timedelta(days=days))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName(item) for item in (names or [domain])]), False)
            .sign(key, hashes.SHA256()))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{domain}.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (folder / f"{domain}.key").write_bytes(key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))


class VpnBase(IsolatedState):
    def setUp(self):
        super().setUp()
        from tests.web_client import TestClient

        import voice_call_server as server

        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False),
                      # route sweeps read the model list: never ask a real Ollama (absent on a Linux test box)
                      mock.patch("jarvis_core.tools_misc.local_models", return_value={"installed": [], "loaded": []})):
            patch.start()
            self.addCleanup(patch.stop)
        connect_identity._seen.clear()
        self.server = server
        self.TestClient = TestClient
        self.config = {"bind": BIND, "domain": DOMAIN, "peers": ["10.77.0.3"]}
        self.vpn = self.client()
        self.private, self.public = new_key()
        self.key, self.device_id = app_devices.register("Pixel", kind="phone", public_key=self.public)
        self.counter = 0

    def client(self, host="10.77.0.3", base=BIND, domain=DOMAIN):
        """The real app behind the real guard, as a phone on the VPN would reach it (Host is the VPN domain)."""
        return self.TestClient(connect_vpn.VpnGuard(self.server.build_app(), self.config), client=(host, 50555),
                               base_url=f"https://{base}", headers={"host": domain} if domain else None)

    def tailnet(self):
        """The same app as Tailscale Serve reaches it (no guard)."""
        return self.TestClient(self.server.build_app(), base_url="https://jarvis-pc.example.ts.net")

    def signed(self, path, method="GET", key=None, private=None, body=None):
        body = (b"{}" if method == "POST" else b"") if body is None else body  # what the client sends for json={}
        self.counter += 1
        nonce = hashlib.sha256(f"{path}{method}{self.counter}{id(self)}".encode()).hexdigest()[:24]
        return {"X-Jarvis-Device": key or self.key, "X-Jarvis-Sig2": sign2(private or self.private, method, path, body,
                                                                            nonce=nonce)}

    def vpn_cookie(self):
        """A session made the proper way: a signed /app/login over the VPN."""
        reply = self.vpn.get("/app/login", headers=self.signed("/app/login"), follow_redirects=False)
        self.assertEqual(reply.status_code, 200, reply.text)
        self.vpn.cookies.clear()
        return reply.cookies["jarvis_call"] if "jarvis_call" in reply.cookies else self.fail("no cookie")

    def tailscale_cookie(self):
        reply = self.tailnet().get("/app/login", headers={"X-Jarvis-Device": self.key, **TAILNET_HEADERS},
                                   follow_redirects=False)
        self.assertEqual(reply.status_code, 303)
        return reply.cookies["jarvis_call"]


class GuardTests(VpnBase):
    def test_off_by_default(self):
        self.assertFalse(connect_vpn.settings()["enabled"])
        self.assertFalse(connect_vpn.status()["running"])
        started = asyncio.run(connect_vpn.apply(self.server.build_app))
        self.assertFalse(started["running"])
        self.assertEqual(started["error"], "")
        self.assertIsNone(connect_vpn._state["server"])

    def test_a_signed_request_from_a_paired_device_on_a_peer_works(self):
        reply = self.vpn.get("/api/v1/status", headers=self.signed("/api/v1/status"))
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(app_devices.presence(self.device_id)["transport"], "vpn")
        self.assertEqual(self.vpn.get("/api/v1/health").status_code, 200)  # the one open route

    def test_a_source_address_alone_proves_nothing(self):
        """The hub (10.77.0.1), another peer or anything else: refused even with a perfect signature."""
        for host in ("10.77.0.1", "10.77.0.4", "10.77.0.2", "8.8.8.8", "100.101.1.2", "127.0.0.1", "192.168.1.9"):
            client = self.client(host=host)
            self.assertEqual(client.get("/api/v1/health").status_code, 403, host)
            self.assertEqual(client.get("/api/v1/status", headers=self.signed("/api/v1/status")).status_code, 403, host)
        # ...and the peer's address itself is no credential either:
        self.assertEqual(self.vpn.get("/api/v1/status").status_code, 401)
        self.assertEqual(self.vpn.get("/").status_code, 401)

    def test_only_the_vpn_address_and_domain(self):
        self.assertEqual(self.client(domain="evil.example.org").get("/api/v1/health").status_code, 403)
        self.assertEqual(self.client(domain="10.77.0.2").get("/api/v1/health").status_code, 403)
        self.assertEqual(self.client(base="10.77.0.9").get("/api/v1/health").status_code, 403)  # another local address

    def test_the_host_header_is_the_whole_name_or_the_name_with_the_listeners_port(self):
        """Codex review 2026-12-03: 'name:anything' used to pass because everything after the last colon was dropped."""
        client = self.client()
        for authority in (DOMAIN, f"{DOMAIN}:443"):
            self.assertEqual(client.get("/api/v1/health", headers={"host": authority}).status_code, 200, authority)
        for authority in (f"{DOMAIN}:8443", f"{DOMAIN}:0", f"{DOMAIN}:abc", f"{DOMAIN}:", f"{DOMAIN}.evil.example",
                          f"evil.example:443", f"{DOMAIN}:443:1", f"@{DOMAIN}"):
            self.assertEqual(client.get("/api/v1/health", headers={"host": authority}).status_code, 403, authority)

    def test_spoofed_headers_are_refused(self):
        base = self.signed("/api/v1/status")
        for extra in ({"Tailscale-User-Login": "owner@example.com"}, {"Tailscale-User-Name": "Owner"},
                      {"X-Forwarded-For": "100.64.0.9"}, {"X-Forwarded-Proto": "https"}, {"X-Forwarded-Host": "x"},
                      {"Forwarded": "for=1.2.3.4"}, {"X-Real-IP": "1.2.3.4"}, {"Authorization": "Bearer abc"},
                      {"X-Jarvis-Transport": "vpn"}, {"X-Jarvis-Transport": "lan"}, {"Jarvis_Transport": "vpn"},
                      {"jarvis_transport": "lan"}, {"X-Jarvis-Via": "vpn"}):
            reply = self.vpn.get("/api/v1/status", headers={**base, **extra})
            self.assertEqual(reply.status_code, 403, extra)
            self.assertEqual(reply.headers.get("x-jarvis-vpn-refused"), "1")
            self.assertIsNone(reply.headers.get("x-jarvis-lan-refused"))  # never the LAN marker (the app falls back on it)
            base = self.signed("/api/v1/status")

    def test_a_repeated_security_header_is_refused(self):
        """The guard and the app must read the same value: a repeated header could show them two."""
        headers = [("X-Jarvis-Device", self.key), ("X-Jarvis-Device", "other"),
                   ("X-Jarvis-Sig2", self.signed("/api/v1/status")["X-Jarvis-Sig2"])]
        self.assertEqual(self.vpn.get("/api/v1/status", headers=headers).status_code, 400)
        cookie = self.vpn_cookie()
        self.assertEqual(self.vpn.get("/api/v1/status", headers=[("Cookie", f"jarvis_call={cookie}"),
                                                                 ("Cookie", "jarvis_call=x")]).status_code, 400)

    def test_a_client_cannot_name_its_own_transport(self):
        """On the main app (no listener in front) the marker headers do nothing: still not the VPN."""
        from jarvis_server import web

        class Fake:
            def __init__(self, scope, headers):
                self.scope, self.headers = scope, headers

        for headers in ({"x-jarvis-transport": "vpn"}, {"jarvis_transport": "vpn"}, {}):
            self.assertEqual(web.transport(Fake({"type": "http"}, headers)), "local")
        self.assertEqual(web.transport(Fake({"type": "http"}, {"tailscale-user-login": "a@b"})), "tailscale")
        self.assertEqual(web.transport(Fake({"type": "http", "jarvis_transport": "vpn"}, {})), "vpn")
        # a VPN session presented to the main app with such a header is still refused there
        cookie = self.vpn_cookie()
        reply = self.tailnet().get("/api/v1/status", headers={"X-Jarvis-Transport": "vpn", "Cookie": f"jarvis_call={cookie}"})
        self.assertEqual(reply.status_code, 401)

    def test_the_guard_drops_jarvis_scope_keys_it_did_not_set(self):
        seen = {}

        async def inner(scope, receive, send):
            seen.update(scope)
            await send({"type": "http.response.start", "status": 204, "headers": []})
            await send({"type": "http.response.body", "body": b""})

        guard = connect_vpn.VpnGuard(inner, self.config)
        client = self.TestClient(guard, client=PHONE, base_url=f"https://{BIND}", headers={"host": DOMAIN})
        self.assertEqual(client.get("/api/v1/health").status_code, 204)
        self.assertEqual(seen["jarvis_transport"], "vpn")
        scope = {"type": "http", "client": PHONE, "server": (BIND, 443), "path": "/api/v1/health", "method": "GET",
                 "headers": [(b"host", DOMAIN.encode())], "jarvis_transport": "lan", "jarvis_device_ok": True}
        seen.clear()

        async def run():
            async def send(message):
                pass

            await guard(scope, None, send)

        asyncio.run(run())
        self.assertEqual(seen["jarvis_transport"], "vpn")
        self.assertNotIn("jarvis_device_ok", seen)

    def test_closed_paths_stay_closed_even_when_signed_or_signed_in(self):
        cookie = self.vpn_cookie()
        for path in ("/login", "/local-login", "/api/v1/session", "/helper/poll", "/connect/pair", "/app/register",
                     "/api/v1/events"):
            for headers in (self.signed(path, "POST"), {"Cookie": f"jarvis_call={cookie}"}, {}):
                reply = self.vpn.post(path, json={}, headers=headers)
                self.assertEqual(reply.status_code, 403, (path, headers))
        # the same pairing / registration routes refuse a vpn request even if a guard let one through
        from jarvis_server import phone_app

        class Request:
            scope = {"jarvis_transport": "vpn"}
            headers = {}

        for handler in (phone_app.app_register, phone_app.connect_pair):
            self.assertEqual(asyncio.run(handler(Request())).status_code, 403)

    def test_unsigned_badly_signed_replayed_and_expired_device_requests_are_refused(self):
        path = "/api/v1/status"
        self.assertEqual(self.vpn.get(path, headers={"X-Jarvis-Device": self.key}).status_code, 401)  # unsigned
        wrong_private, _ = new_key()
        self.assertEqual(self.vpn.get(path, headers=self.signed(path, private=wrong_private)).status_code, 401)
        headers = self.signed(path)
        self.assertEqual(self.vpn.get(path, headers=headers).status_code, 200)
        self.assertEqual(self.vpn.get(path, headers=headers).status_code, 401)  # replayed
        other = self.signed("/api/v1/mirror")  # a signature for another path
        self.assertEqual(self.vpn.get(path, headers=other).status_code, 401)
        old = {"X-Jarvis-Device": self.key, "X-Jarvis-Sig2": sign2(self.private, "GET", path, stamp=int(time.time()) - 600,
                                                                   nonce="expired-nonce-123456")}
        self.assertEqual(self.vpn.get(path, headers=old).status_code, 401)
        self.assertEqual(self.vpn.get(path, headers=self.signed(path, key="junk")).status_code, 401)
        no_key = app_devices.register("Old phone")  # paired the old way: no pinned key
        self.assertEqual(self.vpn.get(path, headers={"X-Jarvis-Device": no_key}).status_code, 401)
        self.assertEqual(self.vpn.get(path, headers=self.signed(path)).status_code, 200)  # and a good one still works

    def test_every_route_without_a_valid_credential_is_closed(self):
        tailscale_cookie = self.tailscale_cookie()
        bad = {"X-Jarvis-Device": self.key, "X-Jarvis-Sig": "1.abcdefghijklmnop.AAAA"}
        for headers in ({}, {"X-Jarvis-Device": "junk"}, {"X-Jarvis-Device": self.key}, bad,
                        {"Cookie": "jarvis_call=nonsense"}, {"Cookie": f"jarvis_call={tailscale_cookie}"}):
            self.assertEqual(self.open_routes(headers), [], headers)

    def test_with_a_vpn_session_the_routes_that_need_this_pc_stay_closed(self):
        cookie = self.vpn_cookie()
        mode = state.load_settings()["mode"]
        opened = [item for item in self.open_routes({"Cookie": f"jarvis_call={cookie}"}) if "/api/v1/connect/" in item
                  and any(word in item for word in ("POST", "PUT", "DELETE"))]
        for item in opened:  # a phone may use some of these with grants; none may be a this-PC-only action
            self.assertNotIn("/lan", item)
        paths = {route.path.replace("{device_id}", "x") for route in self.server.build_app().routes
                 if hasattr(route, "methods") and "POST" in (route.methods or ())}
        before = state.load_settings()
        exact = {"/api/v1/connect/lan": {"enabled": True}, "/api/v1/connect/pair/start": {},
                 "/api/v1/settings/mode": {"mode": "advanced"}, "/api/v1/settings/grants": {"grants": ["dev_execute"]},
                 "/api/v1/connect/mic/settings": {"enabled": True}}
        others = {"/api/v1/settings/roots": {"action": "add", "path": "C:\Windows"},
                  "/api/v1/settings/keys": {"action": "set", "provider": "groq", "key": "x"},
                  "/api/v1/models/install": {"model": "x"}, "/api/v1/connect/input/start": {},
                  "/api/v1/memory/folders": {"action": "add", "path": "C:\\"}, "/api/v1/connect/clipboard": {"on": True}}
        for action, body in {**exact, **others}.items():
            self.assertIn(action, paths)  # a route that exists, so a refusal here is its own check
            sent = json.dumps(body).encode()
            for headers in ({"Cookie": f"jarvis_call={cookie}"}, self.signed(action, "POST", body=sent)):
                reply = self.vpn.post(action, content=sent, headers={**headers, "Content-Type": "application/json"})
                self.assertNotIn("isn't the signed one", reply.text)  # refused by the route, not for its signature
                if action in exact:  # the permission check: this PC only
                    self.assertEqual(reply.status_code, 403, (action, reply.text))
                else:
                    self.assertGreaterEqual(reply.status_code, 400, (action, reply.text))
        after = state.load_settings()
        for key in ("grants", "mode", "approved_roots", "connect_lan_enabled"):
            self.assertEqual(after.get(key), before.get(key), key)
        self.assertFalse(connect_lan.settings()["enabled"])
        self.assertEqual(state.load_settings()["mode"], mode)
        reply = self.vpn.post("/api/v1/connect/lan", json={"enabled": True}, headers=self.signed("/api/v1/connect/lan", "POST", body=b'{"enabled":true}'))
        self.assertEqual(reply.status_code, 403)
        self.assertFalse(connect_lan.settings()["enabled"])

    def open_routes(self, headers):
        from starlette.routing import Mount, WebSocketRoute

        opened = []
        for route in self.server.build_app().routes:
            if isinstance(route, Mount):
                continue
            path = route.path.replace("{task_id}", "x").replace("{name}", "x").replace("{device_id}", "x") \
                .replace("{entry_id}", "x").replace("{watch_id}", "x").replace("{token}", "x")
            if isinstance(route, WebSocketRoute):
                try:
                    with self.vpn.websocket_connect(path, headers=dict(headers)):
                        opened.append(path)
                except Exception:  # noqa: BLE001 - refused is what we want
                    pass
                continue
            for method in sorted(route.methods or {"GET"}):
                if method == "HEAD":
                    continue
                reply = self.vpn.request(method, path, json={} if method == "POST" else None, headers=dict(headers))
                if reply.status_code < 400 and (method, route.path) not in connect_vpn.OPEN:
                    opened.append(f"{method} {path} -> {reply.status_code}")
        return opened


class SessionTests(VpnBase):
    def test_a_signed_app_login_gives_a_vpn_session_the_web_view_can_use(self):
        reply = self.vpn.get("/app/login", headers=self.signed("/app/login"), follow_redirects=False)
        self.assertEqual(reply.status_code, 200)  # a page, not a redirect: a redirect would repeat the stale signature
        self.assertIn('http-equiv="refresh"', reply.text)
        cookie = reply.headers["set-cookie"].lower()
        for part in ("httponly", "secure", "samesite=strict"):
            self.assertIn(part, cookie)
        token = reply.cookies["jarvis_call"]
        self.vpn.cookies.clear()
        page = self.vpn.get("/api/v1/status", headers={"Cookie": f"jarvis_call={token}"})
        self.assertEqual(page.status_code, 200, page.text)
        entry = self.server._sessions.entry(token)
        self.assertEqual((entry["via"], entry["device"]), ("vpn", self.device_id))

    def test_app_login_over_the_vpn_needs_the_signature(self):
        for headers in ({"X-Jarvis-Device": self.key}, {}, {"X-Jarvis-Device": "junk"}):
            self.assertIn(self.vpn.get("/app/login", headers=headers, follow_redirects=False).status_code, (401, 403))
        self.assertEqual(self.server._sessions._load(), {})

    def test_tailscale_made_cookies_do_not_work_on_the_vpn(self):
        token = self.tailscale_cookie()
        self.assertEqual(self.tailnet().get("/api/v1/status", headers={**TAILNET_HEADERS, "Cookie": f"jarvis_call={token}"}).status_code, 200)
        self.assertEqual(self.vpn.get("/api/v1/status", headers={"Cookie": f"jarvis_call={token}"}).status_code, 401)
        self.assertEqual(self.vpn.get("/", headers={"Cookie": f"jarvis_call={token}"}).status_code, 401)

    def test_vpn_made_cookies_do_not_work_anywhere_else(self):
        token = self.vpn_cookie()
        cookie = {"Cookie": f"jarvis_call={token}"}
        self.assertEqual(self.vpn.get("/api/v1/status", headers=cookie).status_code, 200)
        self.assertEqual(self.tailnet().get("/api/v1/status", headers={**TAILNET_HEADERS, **cookie}).status_code, 401)
        self.assertEqual(self.tailnet().get("/api/v1/status", headers=cookie).status_code, 401)  # "local"
        lan = self.TestClient(connect_lan.LanGuard(self.server.build_app()), client=("192.168.1.20", 50555),
                              base_url="https://192.168.1.5:8766")
        with mock.patch.object(connect_lan, "home_addresses", return_value=["192.168.1.5"]):
            self.assertEqual(lan.get("/api/v1/status", headers=self.signed("/api/v1/status")).status_code, 200)
        # the permission check does not take it for a phone either
        from jarvis_server import web

        class Fake:
            def __init__(self, scope, cookie):
                self.scope, self.cookies, self.headers = scope, {"jarvis_call": cookie}, {}
                self.client = None

        self.assertEqual(web.caller(Fake({"type": "http"}, token)).channel, "web")
        self.assertEqual(web.caller(Fake({"type": "http", "jarvis_transport": "vpn"}, token)).channel, "phone")

    def test_a_cookie_on_the_vpn_needs_to_be_a_vpn_session_of_a_device(self):
        import voice_call_server as srv

        for via, device in (("", self.device_id), ("", ""), ("vpn", ""), ("lan", self.device_id)):
            token = f"made-by-hand-{via}-{bool(device)}"
            srv._sessions.add(token, time.time() + 600, device, via)
            self.assertEqual(self.vpn.get("/api/v1/status", headers={"Cookie": f"jarvis_call={token}"}).status_code,
                             401, (via, device))
        srv._sessions.add("good-one", time.time() + 600, self.device_id, "vpn")
        self.assertEqual(self.vpn.get("/api/v1/status", headers={"Cookie": "jarvis_call=good-one"}).status_code, 200)

    def test_vpn_sessions_expire_like_the_others(self):
        import voice_call_server as srv

        srv._sessions.add("old-session", time.time() - 5, self.device_id, "vpn")
        self.assertEqual(self.vpn.get("/api/v1/status", headers={"Cookie": "jarvis_call=old-session"}).status_code, 401)
        token = self.vpn_cookie()
        with mock.patch("time.time", return_value=time.time() + srv.SESSION_SECONDS + 60):
            self.assertEqual(self.vpn.get("/api/v1/health").status_code, 200)
            self.assertEqual(self.vpn.get("/api/v1/status", headers={"Cookie": f"jarvis_call={token}"}).status_code, 401)

    def test_a_revoked_device_ends_its_vpn_session_and_keys(self):
        token = self.vpn_cookie()
        cookie = {"Cookie": f"jarvis_call={token}"}
        self.assertEqual(self.vpn.get("/api/v1/status", headers=cookie).status_code, 200)
        self.assertTrue(app_devices.revoke(self.device_id))
        self.assertEqual(self.vpn.get("/api/v1/status", headers=cookie).status_code, 401)
        self.assertEqual(self.vpn.get("/api/v1/status", headers=self.signed("/api/v1/status")).status_code, 401)
        self.assertEqual(self.vpn.get("/app/login", headers=self.signed("/app/login"), follow_redirects=False).status_code, 401)

    def test_cross_site_requests_are_still_refused(self):
        token = self.vpn_cookie()
        cookie = {"Cookie": f"jarvis_call={token}"}
        evil = self.vpn.post("/app/devices/revoke", json={"id": self.device_id}, headers={**cookie, "Origin": "https://evil.example"})
        self.assertEqual(evil.status_code, 401)
        self.assertTrue(app_devices.exists(self.device_id))
        fetch = self.vpn.post("/app/devices/revoke", json={"id": "nobody"}, headers={**cookie, "Sec-Fetch-Site": "cross-site"})
        self.assertEqual(fetch.status_code, 401)
        same = self.vpn.post("/app/devices/revoke", json={"id": "nobody"}, headers={**cookie, "Origin": f"https://{DOMAIN}"})
        self.assertNotEqual(same.status_code, 401)  # the same origin passes sign-in (then its own permission check)

    def test_the_tailscale_login_setting_does_not_lock_the_vpn_out_or_in(self):
        state.save_settings({"call_tailscale_login": "owner@example.com"})
        self.assertEqual(self.vpn.get("/api/v1/status", headers=self.signed("/api/v1/status")).status_code, 200)
        self.assertEqual(self.tailnet().get("/api/v1/status", headers={"X-Jarvis-Device": self.key,
                                                                     "Tailscale-User-Login": "other@example.com"}).status_code, 401)

    def test_a_socket_ends_when_the_device_is_removed(self):
        token = self.vpn_cookie()
        events = []
        gate = asyncio.Event

        async def scenario():
            stop = gate()

            async def inner(scope, receive, send):
                await stop.wait()

            guard = connect_vpn.VpnGuard(inner, self.config)
            scope = {"type": "websocket", "client": PHONE, "server": (BIND, 443), "path": "/screen/ws",
                     "headers": [(b"host", DOMAIN.encode()), (b"cookie", f"jarvis_call={token}".encode())]}

            async def send(message):
                events.append(message)

            async def receive():
                await asyncio.sleep(30)

            task = asyncio.create_task(guard(scope, receive, send))
            await asyncio.sleep(1.3)
            self.assertFalse(task.done())
            app_devices.revoke(self.device_id)
            await asyncio.wait_for(task, 5)

        asyncio.run(scenario())
        self.assertEqual(events, [{"type": "websocket.close", "code": 4403}])

    def test_sockets_without_a_credential_are_refused(self):
        for headers in ({}, {"Cookie": "jarvis_call=nonsense"}):
            with self.assertRaises(Exception):
                with self.vpn.websocket_connect("/screen/ws", headers=headers):
                    pass


class LiveTests(VpnBase):
    def session(self, address):
        config = livekit_server.Config("100.64.1.2", "key", "secret", "agent")
        with mock.patch.object(livekit_server, "enabled", return_value=True), \
                mock.patch.object(livekit_server.supervisor, "snapshot", return_value=config), \
                mock.patch.object(livekit_server, "live_address", return_value=address), \
                mock.patch.object(livekit_server, "create_session",
                                  return_value={"url": "ws://100.64.1.2:7880", "token": "t"}), \
                mock.patch.object(livekit_server, "warm_for_call"):
            return self.vpn.post("/api/v1/live/session", json={}, headers=self.signed("/api/v1/live/session", "POST"))

    def test_a_vpn_phone_gets_the_vpn_domain_through_the_vpn_listener(self):
        state.save_settings({"connect_vpn_domain": DOMAIN})
        reply = self.session("10.77.0.2")
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(reply.json()["url"], f"wss://{DOMAIN}/livekit")
        state.save_settings({"connect_vpn_port": 8443})
        self.assertEqual(self.session("10.77.0.2").json()["url"], f"wss://{DOMAIN}:8443/livekit")

    def test_without_live_address_the_vpn_phone_is_told_so(self):
        state.save_settings({"connect_vpn_domain": DOMAIN})
        self.assertEqual(self.session("").status_code, 503)

    def test_the_tailscale_path_is_unchanged(self):
        config = livekit_server.Config("100.64.1.2", "key", "secret", "agent")
        with mock.patch.object(livekit_server, "enabled", return_value=True), \
                mock.patch.object(livekit_server.supervisor, "snapshot", return_value=config), \
                mock.patch.object(livekit_server, "create_session",
                                  return_value={"url": "ws://100.64.1.2:7880", "token": "t"}), \
                mock.patch.object(livekit_server, "warm_for_call"):
            reply = self.tailnet().post("/api/v1/live/session", json={}, headers={
                "X-Jarvis-Device": self.key, "Tailscale-User-Login": "o@example.com"})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(reply.json()["url"], "wss://jarvis-pc.example.ts.net/livekit")

    def test_the_relay_accepts_a_vpn_session_only(self):
        from jarvis_server import live_relay

        token = self.vpn_cookie()

        class Connection:
            def __init__(self, scope, cookie):
                self.scope, self.cookies, self.headers = scope, {"jarvis_call": cookie}, {}
                self.client = None
                self.method = "GET"

        with mock.patch.object(live_relay, "_ready", return_value=True):
            self.assertTrue(live_relay._allowed(Connection({"type": "websocket", "jarvis_transport": "vpn"}, token)))
            self.assertFalse(live_relay._allowed(Connection({"type": "websocket"}, token)))

    def prepare(self, tailscale, address):
        with mock.patch.object(livekit_server, "_owner_sid", return_value="S-1-5-21-1"), \
                mock.patch.object(livekit_server, "_run"), mock.patch.object(livekit_server, "node_ip", return_value=tailscale), \
                mock.patch.object(livekit_server, "live_address", return_value=address):
            import tempfile

            import yaml

            with tempfile.TemporaryDirectory() as tmp:
                config = livekit_server.prepare(Path(tmp))
                return config, yaml.safe_load((Path(tmp) / "livekit.yaml").read_text(encoding="utf-8"))

    def test_live_address_adds_an_address_and_leaves_the_rest(self):
        config, data = self.prepare("100.64.1.2", "")
        self.assertEqual(data["bind_addresses"], ["127.0.0.1", "100.64.1.2"])
        self.assertEqual(data["rtc"]["node_ip"], "100.64.1.2")
        self.assertNotIn("ips", data["rtc"])
        config, data = self.prepare("100.64.1.2", "10.77.0.2")
        self.assertEqual(data["bind_addresses"], ["127.0.0.1", "100.64.1.2", "10.77.0.2"])
        self.assertEqual(data["rtc"]["ips"]["includes"], ["127.0.0.1/32", "100.64.1.2/32", "10.77.0.2/32"])
        self.assertNotIn("node_ip", data["rtc"])
        self.assertEqual(config.address, "100.64.1.2")
        config, data = self.prepare("127.0.0.1", "10.77.0.2")  # no Tailscale: phones get the VPN address
        self.assertEqual(config.address, "10.77.0.2")
        self.assertEqual(data["bind_addresses"], ["127.0.0.1", "10.77.0.2"])

    def test_live_address_must_be_a_private_address(self):
        for value, expected in (("10.77.0.2", "10.77.0.2"), (" 192.168.1.4 ", "192.168.1.4"), ("0.0.0.0", ""),
                                ("127.0.0.1", ""), ("8.8.8.8", ""), ("junk", ""), ("", ""), (5, "")):
            state.save_settings({"live_address": value})
            self.assertEqual(livekit_server.live_address(), expected, value)


class SettingsTests(VpnBase):
    def test_a_bind_other_than_a_private_vpn_address_is_refused(self):
        for bind in ("0.0.0.0", "127.0.0.1", "8.8.8.8", "169.254.1.1", "::", "junk", "10.77.0.0/16", "224.0.0.1"):
            state.save_settings({"connect_vpn_bind": bind, "connect_vpn_domain": DOMAIN})
            self.assertTrue(connect_vpn.settings()["problems"], bind)
        state.save_settings({"connect_vpn_bind": "10.77.0.2"})
        self.assertEqual(connect_vpn.settings()["problems"], [])
        self.assertEqual(connect_vpn.settings()["peers"], ["10.77.0.3"])
        self.assertEqual(connect_vpn.settings()["port"], 443)

    def test_bad_domains_peers_and_ports_are_problems(self):
        base = {"connect_vpn_domain": DOMAIN}
        for change in ({"connect_vpn_domain": "../etc"}, {"connect_vpn_domain": "localhost"}, {"connect_vpn_domain": ""},
                       {"connect_vpn_domain": "a b.example.org"}, {"connect_vpn_peers": []},
                       {"connect_vpn_peers": ["8.8.8.8"]}, {"connect_vpn_peers": ["10.77.0.0/24"]},
                       {"connect_vpn_peers": ["10.77.0.2"]}, {"connect_vpn_peers": "10.77.0.3"},
                       {"connect_vpn_port": 8765}, {"connect_vpn_port": 0}, {"connect_vpn_port": "x"}):
            state.save_settings({**base, "connect_vpn_peers": ["10.77.0.3"], "connect_vpn_port": 443, **change})
            self.assertTrue(connect_vpn.settings()["problems"], change)

    def start(self, **change):
        state.save_settings({"connect_vpn_enabled": True, "connect_vpn_domain": DOMAIN,
                             "connect_vpn_cert_dir": str(self.root / "certs"), **change})
        with mock.patch("uvicorn.Server") as listener:
            result = asyncio.run(connect_vpn.apply(self.server.build_app))
        return result, listener

    def test_a_broken_setting_or_a_missing_certificate_means_disabled_with_a_clear_status(self):
        result, listener = self.start()  # no certificate yet
        self.assertFalse(result["running"])
        self.assertIn("No certificate", result["error"])
        listener.assert_not_called()
        for bad in ({"connect_vpn_bind": "0.0.0.0"}, {"connect_vpn_peers": []}, {"connect_vpn_domain": "nope"}):
            make_certificate(self.root / "certs")
            result, listener = self.start(**bad)
            self.assertFalse(result["running"], bad)
            self.assertTrue(result["error"], bad)
            listener.assert_not_called()

    def test_a_tunnel_that_is_down_is_retried_quietly_without_touching_the_key(self):
        make_certificate(self.root / "certs")
        state.save_settings({"connect_vpn_enabled": True, "connect_vpn_domain": DOMAIN,
                             "connect_vpn_cert_dir": str(self.root / "certs")})
        with mock.patch.object(connect_vpn, "address_up", return_value=False), mock.patch("uvicorn.Server") as listener, \
                mock.patch.object(connect_vpn.state, "audit") as audit:
            for _ in range(5):
                result = asyncio.run(connect_vpn.apply(self.server.build_app))
        self.assertFalse(result["running"])
        self.assertIn("is the VPN up", result["error"])
        listener.assert_not_called()  # no server, so the key was never loaded
        self.assertEqual(audit.call_count, 1)  # said once
        with mock.patch.object(connect_vpn, "address_up", return_value=True), mock.patch("uvicorn.Server") as listener:
            listener.return_value.started = False
            listener.return_value.serve = mock.AsyncMock(side_effect=OSError("in use"))
            with mock.patch.object(connect_vpn.state, "audit") as audit:
                for _ in range(3):
                    asyncio.run(connect_vpn.apply(self.server.build_app))
        self.assertLessEqual(audit.call_count, 3)  # a failing start is logged when it changes, not every retry

    def test_expired_and_wrong_name_certificates_are_refused(self):
        make_certificate(self.root / "certs", days=-1)
        self.assertIn("expired", self.start()[0]["error"])
        make_certificate(self.root / "certs", names=["other.example.org"])
        self.assertIn("isn't for", self.start()[0]["error"])

    def test_it_binds_only_the_configured_address_with_the_certificate_files(self):
        make_certificate(self.root / "certs")
        made = {}

        class Listener:
            def __init__(self, config):
                made["config"] = config
                self.started, self.should_exit = False, False

            async def serve(self):
                self.started = True
                while not self.should_exit:
                    await asyncio.sleep(.01)

        async def scenario():
            state.save_settings({"connect_vpn_enabled": True, "connect_vpn_domain": DOMAIN,
                                 "connect_vpn_cert_dir": str(self.root / "certs")})
            with mock.patch("uvicorn.Server", Listener), mock.patch.object(connect_vpn, "address_up", return_value=True):
                running = await connect_vpn.apply(self.server.build_app)
                again = await connect_vpn.apply(self.server.build_app)  # nothing changed: kept
                self.assertTrue(running["running"] and again["running"], running)
                state.save_settings({"connect_vpn_enabled": False})  # `vpn off` takes effect without a restart
                self.assertFalse((await connect_vpn.apply(self.server.build_app))["running"])

        asyncio.run(scenario())
        config = made["config"]
        self.assertEqual((config.host, config.port), (BIND, 443))
        self.assertEqual(Path(config.ssl_certfile).name, f"{DOMAIN}.crt")
        self.assertEqual(Path(config.ssl_keyfile).name, f"{DOMAIN}.key")
        self.assertFalse(config.proxy_headers)
        self.assertIsInstance(config.app, connect_vpn.VpnGuard)

    def _flap_listener(self, made):
        """A stand-in for uvicorn.Server that records each instance and exposes one listening socket like uvicorn does."""
        class Socket:
            closed = False

            def fileno(self):
                return -1 if self.closed else 7

        class Inner:
            def __init__(self):
                self.socket = Socket()

            @property
            def sockets(self):
                return (self.socket,)

        class Listener:
            def __init__(self, config):
                self.started, self.should_exit, self.servers = False, False, [Inner()]
                made.append(self)

            async def serve(self):
                self.started = True
                while not self.should_exit:
                    await asyncio.sleep(.01)

        return Listener

    def test_a_listener_whose_socket_died_when_the_tunnel_flapped_is_rebuilt(self):
        make_certificate(self.root / "certs")
        made = []

        async def scenario():
            state.save_settings({"connect_vpn_enabled": True, "connect_vpn_domain": DOMAIN,
                                 "connect_vpn_cert_dir": str(self.root / "certs")})
            with mock.patch("uvicorn.Server", self._flap_listener(made)), \
                    mock.patch.object(connect_vpn, "address_up", return_value=True):
                first = await connect_vpn.apply(self.server.build_app)
                healthy = await connect_vpn.apply(self.server.build_app)
                self.assertTrue(first["running"] and healthy["running"])
                self.assertEqual(len(made), 1)  # a healthy listener is left alone
                made[0].servers[0].socket.closed = True  # WinError 64 on accept: asyncio closed the socket, the task lives
                self.assertFalse(made[0].servers[0].socket.fileno() != -1)
                again = await connect_vpn.apply(self.server.build_app)
                self.assertTrue(again["running"], again)
                await connect_vpn.stop()

        with mock.patch.object(connect_vpn.state, "audit") as audit:
            asyncio.run(scenario())
        self.assertEqual(len(made), 2)  # a fresh listener took over
        self.assertTrue(made[0].should_exit)  # and the dead one was shut down
        self.assertIn("restarting", [call.args[1] for call in audit.call_args_list if call.args[0] == "connect_vpn"])

    def test_a_listener_is_rebuilt_when_its_address_disappears_and_waits_for_it_to_return(self):
        make_certificate(self.root / "certs")
        made = []

        async def scenario():
            state.save_settings({"connect_vpn_enabled": True, "connect_vpn_domain": DOMAIN,
                                 "connect_vpn_cert_dir": str(self.root / "certs")})
            with mock.patch("uvicorn.Server", self._flap_listener(made)):
                with mock.patch.object(connect_vpn, "address_up", return_value=True):
                    self.assertTrue((await connect_vpn.apply(self.server.build_app))["running"])
                with mock.patch.object(connect_vpn, "address_up", return_value=False):  # the tunnel is down
                    down = await connect_vpn.apply(self.server.build_app)
                    self.assertFalse(down["running"])
                    self.assertIn("is the VPN up", down["error"])
                with mock.patch.object(connect_vpn, "address_up", return_value=True):  # and comes back
                    back = await connect_vpn.apply(self.server.build_app)
                    self.assertTrue(back["running"], back)
                await connect_vpn.stop()

        asyncio.run(scenario())
        self.assertEqual(len(made), 2)

    @unittest.skipUnless(sys.platform == "win32", "the accept failure is how the Windows proactor loop reacts")
    def test_a_real_uvicorn_listener_whose_socket_is_closed_is_seen_as_dead_and_rebuilt(self):
        """The fakes above prove the logic; this proves it against real sockets: a plain-HTTP uvicorn listener on loopback
        whose listening socket is closed underneath it (what asyncio does after WinError 64 on accept)."""
        import socket
        import uvicorn

        async def app(scope, receive, send):
            if scope["type"] == "http":
                await send({"type": "http.response.start", "status": 200, "headers": []})
                await send({"type": "http.response.body", "body": b"ok"})

        def free_port():
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                return probe.getsockname()[1]

        async def scenario():
            server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=free_port(), log_level="critical",
                                                   lifespan="off", log_config=None))
            server.capture_signals = contextlib.nullcontext
            task = asyncio.create_task(server.serve())
            try:
                for _ in range(100):
                    if server.started:
                        break
                    await asyncio.sleep(.05)
                self.assertTrue(server.started)
                self.assertTrue(connect_vpn.listener_alive(server))
                for item in server.servers:  # what the proactor loop does after "Accept failed on a socket"
                    for sock in item.sockets:
                        sock._sock.close()
                self.assertFalse(connect_vpn.listener_alive(server))
            finally:
                server.should_exit = True
                try:
                    await asyncio.wait_for(task, 5)
                except (asyncio.TimeoutError, Exception):  # noqa: BLE001
                    task.cancel()

        asyncio.run(scenario())

    def test_the_status_counts_rebuilds_and_says_why(self):
        make_certificate(self.root / "certs")
        made = []
        connect_vpn._state.update(restarts=0, last_restart="")

        async def scenario():
            state.save_settings({"connect_vpn_enabled": True, "connect_vpn_domain": DOMAIN,
                                 "connect_vpn_cert_dir": str(self.root / "certs")})
            with mock.patch("uvicorn.Server", self._flap_listener(made)), \
                    mock.patch.object(connect_vpn, "address_up", return_value=True):
                await connect_vpn.apply(self.server.build_app)
                self.assertEqual(connect_vpn.status()["restarts"], 0)
                made[0].servers[0].socket.closed = True
                await connect_vpn.apply(self.server.build_app)
                info = connect_vpn.status()
                await connect_vpn.stop()
            return info

        info = asyncio.run(scenario())
        self.assertEqual(info["restarts"], 1)
        self.assertIn("listening socket closed", info["last_restart"])

    def test_listener_alive_reads_the_sockets(self):
        class Sock:
            def __init__(self, fd):
                self.fd = fd

            def fileno(self):
                return self.fd

        def server(*groups):
            return mock.Mock(servers=[mock.Mock(sockets=group) for group in groups])

        self.assertTrue(connect_vpn.listener_alive(server((Sock(5),))))
        self.assertFalse(connect_vpn.listener_alive(server((Sock(-1),))))
        self.assertFalse(connect_vpn.listener_alive(server(())))  # asyncio's Server.sockets is empty once closed
        self.assertFalse(connect_vpn.listener_alive(server((Sock(5),), (Sock(-1),))))
        self.assertTrue(connect_vpn.listener_alive(object()))  # nothing to look at: not a reason to restart
        broken = mock.Mock(servers=[mock.Mock()])
        type(broken.servers[0]).sockets = mock.PropertyMock(side_effect=OSError("gone"))
        self.assertFalse(connect_vpn.listener_alive(broken))

    def test_the_status_never_reads_the_private_key(self):
        make_certificate(self.root / "certs")
        state.save_settings({"connect_vpn_enabled": True, "connect_vpn_domain": DOMAIN,
                             "connect_vpn_cert_dir": str(self.root / "certs")})
        read = []
        real = Path.read_bytes

        def spy(path):
            read.append(path.name)
            return real(path)

        with mock.patch.object(Path, "read_bytes", spy):
            info = connect_vpn.status()
        self.assertEqual(info["error"], "")
        self.assertTrue(info["cert_expires"])
        self.assertEqual(read, [f"{DOMAIN}.crt"])
        self.assertNotIn("key", " ".join(str(value) for key, value in info.items() if key != "cert_dir").lower())

    def test_the_cli(self):
        import contextlib
        import io

        import settings as cli

        def run(*argv):
            out = io.StringIO()
            with mock.patch.object(sys, "argv", ["jarvis-settings", *argv]), contextlib.redirect_stdout(out):
                code = cli.main()
            return code, out.getvalue()

        code, text = run("vpn", "status")
        self.assertEqual(code, 0)
        self.assertIn('"enabled": false', text)
        code, text = run("vpn", "on")  # nothing set up yet
        self.assertEqual(code, 1)
        self.assertIn("Not turned on", text)
        self.assertFalse(connect_vpn.settings()["enabled"])
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                run("vpn", "set", "--bind", "0.0.0.0")
        make_certificate(self.root / "certs")
        code, text = run("vpn", "set", "--bind", "10.77.0.2", "--domain", DOMAIN, "--cert-dir", str(self.root / "certs"),
                         "--peer", "10.77.0.3", "--peer", "10.77.0.5", "--live-address", "10.77.0.2")
        self.assertEqual(code, 0)
        self.assertEqual(connect_vpn.settings()["peers"], ["10.77.0.3", "10.77.0.5"])
        self.assertEqual(livekit_server.live_address(), "10.77.0.2")
        self.assertFalse(connect_vpn.settings()["enabled"])
        code, text = run("vpn", "on")
        self.assertEqual(code, 0, text)
        self.assertIn('"enabled": true', text)
        self.assertNotIn("PRIVATE", text)
        self.assertTrue(connect_vpn.settings()["enabled"])
        self.assertEqual(run("vpn", "off")[0], 0)
        self.assertFalse(connect_vpn.settings()["enabled"])


class ConnectInfoTests(VpnBase):
    def setUp(self):
        super().setUp()
        from jarvis_core import phone_addresses

        self.enterContext(mock.patch.object(phone_addresses, "known_for_phone", return_value=[]))

    def test_the_phone_learns_the_vpn_name_only_over_its_authenticated_connection(self):
        headers = {"X-Jarvis-Device": self.key, **TAILNET_HEADERS}
        with mock.patch.object(connect_vpn, "status", return_value={"running": False, "domain": DOMAIN, "port": 443}):
            self.assertNotIn("vpn", self.tailnet().get("/app/connect-info", headers=headers).json())
        with mock.patch.object(connect_vpn, "status", return_value={"running": True, "domain": DOMAIN, "port": 443}):
            self.assertEqual(self.tailnet().get("/app/connect-info", headers=headers).json()["vpn"],
                             {"domain": DOMAIN, "port": 443})
            self.assertEqual(self.tailnet().get("/app/connect-info").status_code, 401)

    def test_the_network_generation_changes_only_when_the_pcs_route_changes(self):
        from jarvis_server import phone_app

        lan = {"running": True, "fingerprint": "AB" * 32, "port": 8766, "addresses": ["192.168.1.7"]}
        vpn = {"running": False, "domain": "", "port": 443}
        first = phone_app.net_generation(lan, vpn)
        self.assertRegex(first, r"^[0-9a-f]{16}$")
        self.assertEqual(first, phone_app.net_generation(dict(lan), dict(vpn)))          # a plain restart: same value
        self.assertEqual(first, phone_app.net_generation({**lan, "addresses": ["192.168.1.7"], "error": "x"}, vpn))
        self.assertNotEqual(first, phone_app.net_generation({**lan, "addresses": ["192.168.1.9"]}, vpn))  # new DHCP address
        self.assertNotEqual(first, phone_app.net_generation({**lan, "port": 8800}, vpn))
        self.assertNotEqual(first, phone_app.net_generation({**lan, "fingerprint": "CD" * 32}, vpn))
        self.assertNotEqual(first, phone_app.net_generation(lan, {"running": True, "domain": DOMAIN, "port": 443}))
        self.assertNotIn("192.168", first)  # a hash: never the addresses

    def test_the_generation_is_told_only_to_a_paired_phone(self):
        headers = {"X-Jarvis-Device": self.key, **TAILNET_HEADERS}
        reply = self.tailnet().get("/app/connect-info", headers=headers).json()
        self.assertRegex(reply["net_gen"], r"^[0-9a-f]{16}$")
        self.assertEqual(self.tailnet().get("/app/connect-info").status_code, 401)  # no key: nothing, not even the value

    def test_the_events_feed_carries_the_generation_for_a_device_only(self):
        from jarvis_core import app_devices
        from jarvis_server import phone_app

        phone_app._NET_GEN.update(value="", at=0.0)
        headers = {"X-Jarvis-Device": self.key, **TAILNET_HEADERS}
        with mock.patch.object(app_devices, "wait", return_value={"events": [], "latest": 0}):
            feed = self.tailnet().get("/app/events?since=0", headers=headers).json()
        self.assertRegex(feed["net_gen"], r"^[0-9a-f]{16}$")
        info = self.tailnet().get("/app/connect-info", headers=headers).json()
        self.assertEqual(feed["net_gen"], info["net_gen"])  # the same value the baseline holds: no false "changed"
        # a caller without a device key gets no value (a web session is not a paired phone)
        with mock.patch.object(app_devices, "wait", return_value={"events": [], "latest": 0}):
            anonymous = self.tailnet().get("/app/events?since=0", headers=TAILNET_HEADERS)
        self.assertNotIn("net_gen", anonymous.text)

    def test_the_cached_generation_is_reused_for_a_short_time(self):
        from jarvis_server import phone_app

        with mock.patch.object(phone_app, "net_generation", side_effect=["a" * 16, "b" * 16]) as compute:
            phone_app._NET_GEN.update(value="", at=0.0)
            self.assertEqual(phone_app.net_generation_cached(), "a" * 16)
            self.assertEqual(phone_app.net_generation_cached(), "a" * 16)
            self.assertEqual(compute.call_count, 1)
            self.assertEqual(phone_app.net_generation_cached(max_age=-1), "b" * 16)


def local_address():
    found = connect_lan.lan_addresses()
    return found[0] if found else ""


class ListenerTests(VpnBase):
    """A real TLS listener on one of this PC's private addresses (skipped when it has none), with a throwaway
    certificate: the guard sees real client and server addresses from uvicorn."""

    def test_the_listener_serves_tls_for_the_domain_to_its_peer_only_and_stops(self):
        address = local_address()
        if not address:
            self.skipTest("no private address on this PC")
        with socket.socket() as probe:
            probe.bind((address, 0))
            port = probe.getsockname()[1]
        make_certificate(self.root / "certs")
        state.save_settings({"connect_vpn_enabled": True, "connect_vpn_domain": DOMAIN, "connect_vpn_bind": address,
                             "connect_vpn_port": port, "connect_vpn_cert_dir": str(self.root / "certs")})
        peers = {"now": [address]}  # a peer can't be the PC's own address, but here the test connects from it
        real = connect_vpn.settings
        patch = mock.patch.object(connect_vpn, "settings", lambda: {**real(), "peers": peers["now"], "problems": []})
        patch.start()
        self.addCleanup(patch.stop)

        def fetch(path, host=DOMAIN, extra=""):
            context = ssl.create_default_context()
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
            with socket.create_connection((address, port), timeout=5) as raw, \
                    context.wrap_socket(raw, server_hostname=DOMAIN) as tls:
                tls.sendall(f"GET {path} HTTP/1.1\r\nHost: {host}\r\n{extra}Connection: close\r\n\r\n".encode())
                data = b""
                while chunk := tls.recv(4096):
                    data += chunk
            return data.split(b"\r\n")[0]

        async def scenario():
            started = await connect_vpn.apply(self.server.build_app)
            self.assertTrue(started["running"], started)
            self.assertIn(b"200", await asyncio.to_thread(fetch, "/api/v1/health"))
            self.assertIn(b"401", await asyncio.to_thread(fetch, "/api/v1/status"))
            self.assertIn(b"403", await asyncio.to_thread(fetch, "/api/v1/health", "evil.example.org"))
            self.assertIn(b"403", await asyncio.to_thread(fetch, "/api/v1/health", DOMAIN, "Tailscale-User-Login: a@b\r\n"))
            peers["now"] = ["10.77.0.3"]  # the running listener is replaced
            await connect_vpn.apply(self.server.build_app)
            self.assertIn(b"403", await asyncio.to_thread(fetch, "/api/v1/health"))
            state.save_settings({"connect_vpn_enabled": False})
            stopped = await connect_vpn.apply(self.server.build_app)
            self.assertFalse(stopped["running"])
            with self.assertRaises(OSError):
                await asyncio.to_thread(fetch, "/api/v1/health")

        asyncio.run(scenario())


class StartupTests(VpnBase):
    def test_a_broken_vpn_setting_never_stops_the_main_server(self):
        import threading
        import urllib.request

        import uvicorn

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        state.save_settings({"connect_vpn_enabled": True, "connect_vpn_bind": "0.0.0.0"})
        patch = mock.patch.object(self.server, "PORT", port)  # the server answers only to its own port
        patch.start()
        self.addCleanup(patch.stop)
        server = uvicorn.Server(uvicorn.Config(self.server.build_app(), host="127.0.0.1", port=port,
                                               log_level="warning", log_config=None, lifespan="off"))
        thread = threading.Thread(target=self.server.serve_with_lan, args=(server,), daemon=True)
        thread.start()
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        time.sleep(0.5)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/health", timeout=5) as reply:
            self.assertEqual(reply.status, 200)
        self.assertFalse(connect_vpn.status()["running"])
        server.should_exit = True
        thread.join(15)
        self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
