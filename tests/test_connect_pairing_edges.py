"""Pairing credential lifetime and authentication at the LAN listener."""
import asyncio
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from jarvis_core import app_devices, connect_identity, connect_lan, connect_pairing
from tests.test_connect_lan import HOME, LanBase
from tests.pairing_helpers import FP, lan_pair
from tests.test_connect_pairing import new_key, sign2


NOW = 1_800_000_000
STATUS = "/api/v1/status"


class PairingEdgeTests(LanBase):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(connect_pairing, "_current", {}))
        self.enterContext(mock.patch.object(connect_pairing, "_fails", []))
        self.enterContext(mock.patch.object(connect_identity, "_seen", {}))

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(connect_lan, "fingerprint", return_value=FP))

    def payload(self, **credential):
        return {"name": "Second phone", "public_key": new_key()[1], **credential}

    def pair_on_lan(self, **credential):
        """The phone's proof flow at the home-network listener (raw codes are refused there)."""
        (kind, value), = credential.items()
        return lan_pair(self.lan, value, new_key()[1], kind="code" if kind == "code" else "secret", name="Second phone")

    def test_code_expires_at_the_deadline(self):
        code = connect_pairing.start(now=NOW)["code"]
        with mock.patch.object(connect_pairing, "time") as clock:
            clock.time.return_value = NOW + connect_pairing.CODE_SECONDS
            reply = self.pair_on_lan(code=code)
        self.assertEqual(reply.status_code, 410, reply.text)
        self.assertEqual(len(app_devices.devices()), 1)

    def test_a_used_code_cannot_pair_another_phone(self):
        code = connect_pairing.start()["code"]
        paired = self.pair_on_lan(code=code)
        self.assertEqual(paired.status_code, 200, paired.text)
        replay = self.pair_on_lan(code=code)
        self.assertEqual(replay.status_code, 410, replay.text)
        self.assertEqual(len(app_devices.devices()), 2)

    def test_a_qr_link_cannot_pair_another_phone(self):
        token_file = self.root / "local-hud-token"
        token_file.write_text("test-token", encoding="utf-8")
        with mock.patch.object(self.server, "LOCAL_TOKEN", token_file):
            desk = self.TestClient(self.server.build_app(), client=("127.0.0.1", 50123))
            session = desk.post("/api/v1/session", json={"token": "test-token"}).json()["session"]
            started = desk.post("/api/v1/connect/pair/start",
                                headers={"Authorization": f"Bearer {session}"})
        self.assertEqual(started.status_code, 200, started.text)
        secret = parse_qs(urlsplit(started.json()["link"]).query)["s"][0]
        paired = self.pair_on_lan(secret=secret)
        self.assertEqual(paired.status_code, 200, paired.text)
        replay = self.pair_on_lan(secret=secret)
        self.assertEqual(replay.status_code, 410, replay.text)
        self.assertEqual(len(app_devices.devices()), 2)

    def test_a_second_start_replaces_the_first_pairing(self):
        first = connect_pairing.start(now=NOW)
        second = connect_pairing.start(now=NOW + 1)
        with self.assertRaises(connect_pairing.PairingError):
            connect_pairing.redeem(now=NOW + 2, **self.payload(secret=first["secret"]))
        paired = connect_pairing.redeem(now=NOW + 2, **self.payload(secret=second["secret"]))
        self.assertEqual(app_devices.device(paired["device_key"])["id"], paired["id"])
        self.assertEqual(connect_pairing.seconds_left(now=NOW + 2), 0)

    def test_a_second_devices_signature_cannot_use_the_first_devices_token(self):
        other_private, other_public = new_key()
        app_devices.register("Other phone", public_key=other_public)
        headers = {"X-Jarvis-Device": self.key, "X-Jarvis-Sig2": sign2(other_private, "GET", STATUS)}
        reply = self.lan.get(STATUS, headers=headers)
        self.assertEqual(reply.status_code, 401, reply.text)
        self.assertEqual(reply.json()["error"], "bad signature")

    def test_lan_checks_clock_skew_in_both_directions(self):
        window = connect_identity.WINDOW
        with mock.patch.object(connect_identity, "time") as clock:
            clock.time.return_value = NOW
            for offset, status in ((-window, 200), (window, 200), (-window - 1, 401), (window + 1, 401)):
                with self.subTest(offset=offset):
                    sig = sign2(self.private, "GET", STATUS, stamp=NOW + offset, nonce=f"edge-skew-nonce-{offset}")
                    reply = self.lan.get(STATUS, headers={"X-Jarvis-Device": self.key, "X-Jarvis-Sig2": sig})
                    self.assertEqual(reply.status_code, status, reply.text)

    def test_lan_refuses_public_and_reserved_addresses(self):
        for host in ("8.8.8.8", "192.0.2.1", "240.0.0.1", "::ffff:192.0.2.1"):
            with self.subTest(host=host):
                client = self.TestClient(connect_lan.LanGuard(self.server.build_app()),
                                         client=(host, HOME[1]), base_url="https://192.168.1.5:8766")
                self.assertEqual(client.get("/api/v1/health").status_code, 403)
        with mock.patch.object(connect_lan, "home_addresses", return_value=["8.8.8.8"]):
            client = self.TestClient(connect_lan.LanGuard(self.server.build_app()),
                                     client=HOME, base_url="https://8.8.8.8:8766")
            self.assertEqual(client.get("/api/v1/health").status_code, 403)

    def test_a_removed_device_loses_its_idle_websocket(self):
        async def scenario():
            sent = []
            headers = self.signed("/app/stream")
            scope = {"type": "websocket", "path": "/app/stream", "query_string": b"",
                     "client": HOME, "server": ("192.168.1.5", 8766),
                     "headers": [(key.lower().encode(), value.encode()) for key, value in headers.items()]}
            received_connect = False

            async def receive():
                nonlocal received_connect
                if not received_connect:
                    received_connect = True
                    return {"type": "websocket.connect"}
                await asyncio.Future()

            async def endpoint(scope, receive, send):
                self.assertEqual(await receive(), {"type": "websocket.connect"})
                await send({"type": "websocket.accept"})
                await receive()

            with mock.patch.object(app_devices, "device", wraps=app_devices.device) as lookup:
                async def send(message):
                    sent.append(message)
                    if message["type"] == "websocket.accept":
                        lookup.return_value = None

                await asyncio.wait_for(connect_lan.LanGuard(endpoint)(scope, receive, send), timeout=5)
            self.assertEqual(sent, [{"type": "websocket.accept"},
                                    {"type": "websocket.close", "code": 4403}])

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
