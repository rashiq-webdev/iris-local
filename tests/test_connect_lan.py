"""Jarvis Connect C2: the local-network listener (default-deny guard, signed device requests, TLS with a pinned
certificate, off by default)."""
import asyncio
import hashlib
from pathlib import Path
import socket
import ssl
import sys
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import app_devices, connect_identity, connect_lan, state  # noqa: E402
from tests.test_connect_pairing import new_key, sign  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

HOME = ("192.168.1.20", 50555)


class LanBase(IsolatedState):
    def setUp(self):
        super().setUp()
        from starlette.testclient import TestClient

        import voice_call_server as server

        folder = self.root / "connect"
        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False),
                      mock.patch.object(connect_lan, "FOLDER", folder),
                      mock.patch.object(connect_lan, "CERT", folder / "lan-cert.pem"),
                      mock.patch.object(connect_lan, "KEY", folder / "lan-key.pem"),
                      mock.patch.object(connect_lan, "INSTALL_ID", folder / "install-id"),
                      mock.patch.object(connect_lan, "home_addresses", return_value=["192.168.1.5"])):
            patch.start()
            self.addCleanup(patch.stop)
        connect_identity._seen.clear()
        self.server = server
        self.TestClient = TestClient
        self.lan = TestClient(connect_lan.LanGuard(server.build_app()), client=HOME, base_url="https://192.168.1.5:8766")
        self.private, self.public = new_key()
        self.key, self.device_id = app_devices.register("Pixel", kind="phone", public_key=self.public)

    def signed(self, path, method="GET", nonce=None):
        nonce = nonce or hashlib.sha256(f"{path}{method}{id(self)}".encode()).hexdigest()[:24]
        return {"X-Jarvis-Device": self.key, "X-Jarvis-Sig": sign(self.private, method, path, nonce=nonce)}


class GuardTests(LanBase):
    def test_off_by_default(self):
        self.assertFalse(connect_lan.settings()["enabled"])
        self.assertFalse(connect_lan.status()["running"])

    def test_signed_requests_from_a_paired_device_work(self):
        reply = self.lan.get("/api/v1/status", headers=self.signed("/api/v1/status"))
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(app_devices.presence(self.device_id)["transport"], "lan")

    def test_unsigned_replayed_or_keyless_requests_are_refused(self):
        self.assertEqual(self.lan.get("/api/v1/status", headers={"X-Jarvis-Device": self.key}).status_code, 401)
        headers = self.signed("/api/v1/status", nonce="replay-nonce-123456")
        self.assertEqual(self.lan.get("/api/v1/status", headers=headers).status_code, 200)
        self.assertEqual(self.lan.get("/api/v1/status", headers=headers).status_code, 401)      # replayed
        old_key = app_devices.register("Old phone")                                             # no pinned key
        self.assertEqual(self.lan.get("/api/v1/status", headers={"X-Jarvis-Device": old_key}).status_code, 401)
        self.assertEqual(self.lan.get("/api/v1/status").status_code, 401)

    def test_nothing_on_a_public_network(self):
        with mock.patch.object(connect_lan, "home_addresses", return_value=[]):          # the Wi-Fi is Public
            self.assertEqual(self.lan.get("/api/v1/status", headers=self.signed("/api/v1/status")).status_code, 403)
            self.assertEqual(self.lan.get("/api/v1/health").status_code, 403)

    def test_only_home_network_addresses(self):
        for host in ("8.8.8.8", "100.101.1.2", "127.0.0.1", "169.254.3.4"):
            client = self.TestClient(connect_lan.LanGuard(self.server.build_app()), client=(host, 5000))
            self.assertEqual(client.get("/api/v1/health").status_code, 403, host)
        self.assertEqual(self.lan.get("/api/v1/health").status_code, 200)

    def test_no_sessions_cookies_or_forwarded_identity(self):
        base = self.signed("/api/v1/status", nonce="header-test-nonce-1")
        for extra in ({"Authorization": "Bearer x"}, {"Cookie": "jarvis_call=x"}, {"Tailscale-User-Login": "a@b"},
                      {"X-Forwarded-For": "1.2.3.4"}):
            self.assertEqual(self.lan.get("/api/v1/status", headers={**base, **extra}).status_code, 403, extra)
        for path in ("/login", "/app/login", "/api/v1/session", "/local-login", "/helper/poll"):
            self.assertEqual(self.lan.post(path, json={}, headers=self.signed(path, "POST")).status_code, 403, path)

    def test_every_route_without_a_valid_signed_key_is_closed(self):
        for headers in ({}, {"X-Jarvis-Device": "junk"}, {"X-Jarvis-Device": self.key},
                        {"X-Jarvis-Device": self.key, "X-Jarvis-Sig": "1.abcdefghijklmnop.AAAA"}):
            self.assertEqual(self.open_routes(headers), [], headers)

    def test_refusals_say_nothing_ran(self):
        reply = self.lan.get("/api/v1/status", headers={"X-Jarvis-Device": self.key})
        self.assertEqual(reply.status_code, 401)
        self.assertEqual(reply.headers.get("x-jarvis-lan-refused"), "1")

    def open_routes(self, headers):
        from starlette.routing import Mount, WebSocketRoute

        opened = []
        for route in self.server.build_app().routes:
            if isinstance(route, Mount):
                continue
            path = route.path.replace("{task_id}", "x").replace("{name}", "x").replace("{device_id}", "x") \
                .replace("{entry_id}", "x").replace("{watch_id}", "x")
            if isinstance(route, WebSocketRoute):
                try:
                    with self.lan.websocket_connect(path, headers=dict(headers)):
                        opened.append(path)
                except Exception:  # noqa: BLE001 - refused is what we want
                    pass
                continue
            for method in sorted(route.methods or {"GET"}):
                if method == "HEAD":
                    continue
                reply = self.lan.request(method, path, json={} if method == "POST" else None, headers=dict(headers))
                if reply.status_code < 400 and (method, route.path) not in connect_lan.OPEN:
                    opened.append(f"{method} {path} -> {reply.status_code}")
        return opened

    def test_pairing_works_on_the_home_network(self):
        from jarvis_core import connect_pairing

        from tests.pairing_helpers import FP, lan_pair

        connect_pairing._fails.clear()
        code = connect_pairing.start()["code"]
        _, public = new_key()
        with mock.patch.object(connect_lan, "fingerprint", return_value=FP):
            reply = lan_pair(self.lan, code, public, name="Tab", device_type="tablet")
        self.assertEqual(reply.status_code, 200, reply.text)


class HomeAddressTests(unittest.TestCase):
    def test_the_guard_never_waits_for_windows(self):
        import threading
        import time

        release = threading.Event()

        def slow():
            release.wait(5)
            with connect_lan._profile_lock:
                connect_lan._profile_cache.update(at=time.monotonic(), addresses=["192.168.1.5"], busy=False)

        connect_lan._profile_cache.update(at=-1e9, addresses=[], busy=False)
        with mock.patch.object(connect_lan, "refresh_home_addresses", side_effect=slow):
            started = time.monotonic()
            self.assertEqual(connect_lan.home_addresses(), [])                     # the cached answer, at once
            self.assertLess(time.monotonic() - started, 0.5)
            release.set()
            for _ in range(50):
                if connect_lan.home_addresses():
                    break
                time.sleep(0.05)
            self.assertEqual(connect_lan.home_addresses(), ["192.168.1.5"])
        connect_lan._profile_cache.update(at=-1e9, addresses=[], busy=False)


class StartupTests(LanBase):
    """serve_with_lan (what main() runs): the main server answers, the listener starts with it when on, and both
    stop cleanly."""

    def run_server(self, lan_on):
        import threading
        import time
        import urllib.request

        import uvicorn

        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(self.server.build_app(), host="127.0.0.1", port=port,
                                               log_level="warning", log_config=None, lifespan="off"))
        address = home_address()
        if lan_on:
            with socket.socket() as probe:
                probe.bind(("0.0.0.0", 0))
                lan_port = probe.getsockname()[1]
            state.save_settings({"connect_lan_enabled": True, "connect_lan_port": lan_port})
        with mock.patch.object(connect_lan, "_advertise", return_value=(None, [])), \
                mock.patch.object(connect_lan, "refresh_home_addresses", return_value=[address]):
            thread = threading.Thread(target=self.server.serve_with_lan, args=(server,), daemon=True)
            thread.start()
            for _ in range(100):
                if server.started and (not lan_on or connect_lan.status()["running"]):
                    break
                time.sleep(0.05)
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/health", timeout=5) as reply:
                self.assertEqual(reply.status, 200)
            if lan_on:
                self.assertTrue(connect_lan.status()["running"])
            server.should_exit = True
            thread.join(15)
        self.assertFalse(thread.is_alive())
        self.assertFalse(connect_lan.status()["running"])

    def test_with_the_listener_off(self):
        self.run_server(False)

    def test_with_the_listener_on(self):
        if not home_address():
            self.skipTest("no home-network address on this PC")
        self.run_server(True)


class ToggleTests(LanBase):
    def test_only_this_pc_turns_it_on_and_while_paused_only_off(self):
        tailnet = self.TestClient(self.server.build_app(), base_url="https://jarvis-pc.example.ts.net")
        refused = tailnet.post("/api/v1/connect/lan", json={"enabled": True}, headers={"X-Jarvis-Device": self.key})
        self.assertIn(refused.status_code, (401, 403))
        self.assertFalse(connect_lan.settings()["enabled"])
        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        with mock.patch.object(self.server, "LOCAL_TOKEN", token_file), \
                mock.patch.object(connect_lan, "apply", mock.AsyncMock(side_effect=lambda factory: connect_lan.status())):
            desk = self.TestClient(self.server.build_app(), client=("127.0.0.1", 50123))
            auth = {"Authorization": "Bearer " + desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]}
            state.pause()
            self.addCleanup(state.resume)
            self.assertEqual(desk.post("/api/v1/connect/lan", json={"enabled": True}, headers=auth).status_code, 409)
            self.assertEqual(desk.post("/api/v1/connect/lan", json={"enabled": False}, headers=auth).status_code, 200)
            state.resume()
            on = desk.post("/api/v1/connect/lan", json={"enabled": True, "port": 8765}, headers=auth)
            self.assertEqual(on.status_code, 400)                                     # not Jarvis's own port
            on = desk.post("/api/v1/connect/lan", json={"enabled": True}, headers=auth)
            self.assertEqual(on.status_code, 200, on.text)
            self.assertTrue(connect_lan.settings()["enabled"])


def home_address():
    found = connect_lan.lan_addresses()
    return found[0] if found else ""


class ListenerTests(LanBase):
    """A real TLS listener on this PC's home-network address (skipped when the PC has none)."""

    def test_the_listener_serves_tls_with_the_pinned_certificate_and_stops(self):
        address = home_address()
        if not address:
            self.skipTest("no home-network address on this PC")
        with socket.socket() as probe:
            probe.bind(("0.0.0.0", 0))
            port = probe.getsockname()[1]
        state.save_settings({"connect_lan_enabled": True, "connect_lan_port": port})
        patch = mock.patch.object(connect_lan, "home_addresses", return_value=[address])
        patch.start()
        self.addCleanup(patch.stop)

        async def scenario():
            with mock.patch.object(connect_lan, "_advertise", return_value=(None, [])), \
                    mock.patch.object(connect_lan, "refresh_home_addresses", return_value=[address]):
                started = await connect_lan.apply(self.server.build_app)
            self.assertTrue(started["running"], started)
            pinned = started["fingerprint"]

            def fetch():
                context = ssl.create_default_context()
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE  # verification is the pin below, as on the phone
                with socket.create_connection((address, port), timeout=5) as raw, \
                        context.wrap_socket(raw) as tls:
                    seen = hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest().upper()
                    tls.sendall(b"GET /api/v1/health HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
                    data = b""
                    while chunk := tls.recv(4096):
                        data += chunk
                return seen, data

            seen, data = await asyncio.to_thread(fetch)
            self.assertEqual(seen, pinned)
            self.assertIn(b"200 OK", data.split(b"\r\n")[0])
            state.save_settings({"connect_lan_enabled": False})
            stopped = await connect_lan.apply(self.server.build_app)
            self.assertFalse(stopped["running"])

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
