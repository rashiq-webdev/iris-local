"""Jarvis Connect C2: device identity (pinned P-256 keys, signed requests), pairing codes, and their routes."""
import base64
import hashlib
from pathlib import Path
import secrets
import sys
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from cryptography.hazmat.primitives import hashes, serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

from jarvis_core import app_devices, connect_identity, connect_pairing, state  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

LOCAL = ("127.0.0.1", 50123)


def new_key():
    private = ec.generate_private_key(ec.SECP256R1())
    der = private.public_key().public_bytes(serialization.Encoding.DER,
                                           serialization.PublicFormat.SubjectPublicKeyInfo)
    return private, base64.b64encode(der).decode()


def sign(private, method, path, stamp=None, nonce="n0nce-abcdefghijkl"):
    stamp = str(int(time.time()) if stamp is None else stamp)
    signature = private.sign(connect_identity.message(method, path, stamp, nonce), ec.ECDSA(hashes.SHA256()))
    return f"{stamp}.{nonce}.{base64.b64encode(signature).decode()}"


def sign2(private, method, path, body=b"", stamp=None, nonce=None):
    """X-Jarvis-Sig2 as the phone makes it. The message is written out here, not taken from the code under test."""
    stamp, nonce = str(int(time.time()) if stamp is None else stamp), nonce or secrets.token_urlsafe(18)
    digest = hashlib.sha256(body).hexdigest()
    signed = f"jarvis-connect-v2\n{stamp}\n{nonce}\n{method}\n{path}\n{digest}".encode()
    signature = private.sign(signed, ec.ECDSA(hashes.SHA256()))
    return f"{stamp}.{nonce}.{digest}.{base64.b64encode(signature).decode()}"


class IdentityTests(unittest.TestCase):
    def setUp(self):
        connect_identity._seen.clear()
        self.private, self.public = new_key()

    def test_a_fresh_signature_works_once(self):
        header = sign(self.private, "GET", "/app/events?since=3")
        self.assertEqual(connect_identity.verify(self.public, "GET", "/app/events?since=3", header), (True, ""))
        self.assertEqual(connect_identity.verify(self.public, "GET", "/app/events?since=3", header),
                         (False, "replayed"))

    def test_the_signature_covers_method_path_and_time(self):
        header = sign(self.private, "GET", "/screen", nonce="another-nonce-12345")
        self.assertFalse(connect_identity.verify(self.public, "POST", "/screen", header)[0])
        self.assertFalse(connect_identity.verify(self.public, "GET", "/screen/input", header)[0])
        old = sign(self.private, "GET", "/screen", stamp=int(time.time()) - 600, nonce="old-nonce-123456789")
        self.assertEqual(connect_identity.verify(self.public, "GET", "/screen", old), (False, "expired"))
        _, other = new_key()
        fresh = sign(self.private, "GET", "/screen", nonce="third-nonce-1234567")
        self.assertEqual(connect_identity.verify(other, "GET", "/screen", fresh), (False, "bad signature"))
        self.assertEqual(connect_identity.verify(self.public, "GET", "/screen", ""), (False, "unsigned"))

    def test_only_p256_keys(self):
        from cryptography.hazmat.primitives.asymmetric import ed25519

        der = ed25519.Ed25519PrivateKey.generate().public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        with self.assertRaises(ValueError):
            connect_identity.normalize(base64.b64encode(der).decode())
        with self.assertRaises(ValueError):
            connect_identity.normalize("not base64!")
        self.assertEqual(connect_identity.normalize(self.public), self.public)
        self.assertRegex(connect_identity.fingerprint(self.public), r"^[0-9A-F]{4}(-[0-9A-F]{4}){4}$")


class PairingTests(IsolatedState):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(app_devices, "FILE", self.root / "app-devices.json")
        patch.start()
        self.addCleanup(patch.stop)
        connect_pairing.cancel()
        connect_pairing._fails.clear()
        self.addCleanup(connect_pairing._fails.clear)
        _, self.public = new_key()

    def test_requests_while_no_pairing_is_open_cannot_spoil_the_next_one(self):
        # Security review 2026-11-28: they used to count toward the global failure limit, so anyone on the network
        # could use it up in advance and get the owner's next pairing cancelled.
        for _ in range(connect_pairing.GLOBAL_FAILS + 5):
            with self.assertRaises(connect_pairing.PairingError):
                connect_pairing.redeem(code="000000", name="X", public_key=self.public)
        code = connect_pairing.start()["code"]
        paired = connect_pairing.redeem(code=code, name="Real phone", public_key=self.public)
        self.assertTrue(paired)

    def test_a_code_pairs_one_device_and_pins_its_key(self):
        code = connect_pairing.start()["code"]
        paired = connect_pairing.redeem(code=code, name="Tab", kind="tablet", public_key=self.public)
        item = app_devices.info(paired["id"])
        self.assertEqual((item["name"], item["type"]), ("Tab", "tablet"))
        self.assertEqual(item["identity"]["state"], "pinned")
        self.assertEqual(app_devices.public_key(paired["id"]), self.public)
        self.assertEqual(app_devices.device(paired["device_key"])["id"], paired["id"])
        with self.assertRaises(connect_pairing.PairingError) as again:                      # single use
            connect_pairing.redeem(code=code, name="Tab 2", public_key=self.public)
        self.assertEqual(again.exception.status, 410)

    def test_the_qr_secret_works_too(self):
        secret = connect_pairing.start()["secret"]
        self.assertTrue(connect_pairing.redeem(secret=secret, name="P", public_key=self.public)["device_key"])

    def test_wrong_codes_burn_the_pairing(self):
        code = connect_pairing.start()["code"]
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(connect_pairing.MAX_TRIES):
            with self.assertRaises(connect_pairing.PairingError):
                connect_pairing.redeem(code=wrong, name="x", public_key=self.public)
        with self.assertRaises(connect_pairing.PairingError) as burned:
            connect_pairing.redeem(code=code, name="x", public_key=self.public)                # even the right one
        self.assertEqual(burned.exception.status, 410)
        self.assertEqual(app_devices.devices(), [])

    def test_too_many_failures_stop_all_pairing_for_a_while(self):
        connect_pairing._fails.extend([time.time()] * connect_pairing.GLOBAL_FAILS)
        code = connect_pairing.start()["code"]
        with self.assertRaises(connect_pairing.PairingError) as limited:
            connect_pairing.redeem(code=code, name="x", public_key=self.public)
        self.assertEqual(limited.exception.status, 429)

    def test_codes_expire_and_need_a_real_key(self):
        code = connect_pairing.start(now=time.time() - connect_pairing.CODE_SECONDS - 1)["code"]
        with self.assertRaises(connect_pairing.PairingError) as late:
            connect_pairing.redeem(code=code, name="x", public_key=self.public)
        self.assertEqual(late.exception.status, 410)
        code = connect_pairing.start()["code"]
        with self.assertRaises(connect_pairing.PairingError):
            connect_pairing.redeem(code=code, name="x", public_key="bogus")

    def test_the_device_limit_applies(self):
        state.save_settings({"connect_max_devices": 1})
        app_devices.register("Old phone")
        code = connect_pairing.start()["code"]
        with self.assertRaises(connect_pairing.PairingError) as full:
            connect_pairing.redeem(code=code, name="x", public_key=self.public)
        self.assertEqual(full.exception.status, 409)

    def test_an_old_device_offers_its_key_and_the_owner_decides(self):
        app_devices.register("Old phone")
        device_id = app_devices.devices()[0]["id"]
        self.assertEqual(app_devices.offer_key(device_id, self.public), "offered")
        self.assertEqual(app_devices.info(device_id)["identity"]["state"], "offered")
        self.assertEqual(app_devices.public_key(device_id), "")                             # not pinned yet
        app_devices.update(device_id, accept_key=True)
        self.assertEqual(app_devices.public_key(device_id), self.public)
        _, other = new_key()
        with self.assertRaises(ValueError):                                                 # no silent swap
            app_devices.offer_key(device_id, other)

    def test_a_declined_key_isnt_offered_again(self):
        app_devices.register("Old phone")
        device_id = app_devices.devices()[0]["id"]
        app_devices.offer_key(device_id, self.public)
        app_devices.update(device_id, accept_key=False)
        self.assertEqual(app_devices.offer_key(device_id, self.public), "declined")
        self.assertEqual(app_devices.info(device_id)["identity"]["state"], "none")
        _, other = new_key()
        self.assertEqual(app_devices.offer_key(device_id, other), "offered")              # a new key may be offered


class RouteTests(IsolatedState):
    def setUp(self):
        super().setUp()
        from tests.web_client import TestClient

        import voice_call_server as server

        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)
        connect_pairing.cancel()
        connect_pairing._fails.clear()
        connect_identity._seen.clear()
        self.server = server
        self.phone = TestClient(server.build_app(), base_url="https://jarvis-pc.example.ts.net")
        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        patch = mock.patch.object(server, "LOCAL_TOKEN", token_file)
        patch.start()
        self.addCleanup(patch.stop)
        self.desk = TestClient(server.build_app(), client=LOCAL)
        session = self.desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]
        self.auth = {"Authorization": f"Bearer {session}"}
        self.private, self.public = new_key()

    def test_pairing_from_the_desktop_to_the_phone(self):
        started = self.desk.post("/api/v1/connect/pair/start", headers=self.auth)
        self.assertEqual(started.status_code, 200, started.text)
        body = started.json()
        self.assertRegex(body["code"], r"^\d{6}$")
        self.assertTrue(body["link"].startswith("jarvis-connect://pair?"))
        self.assertNotIn("fp=", body["link"])                    # the home-network listener is off: no addresses or certificate in the QR
        self.assertIn("v=1", body["link"])                       # the link older apps read
        self.assertIn("<svg", body["qr_svg"])
        # Shown as an image from a data: URL, so it must be a namespaced, well-formed SVG document (without the
        # namespace the desktop drew a broken picture, 2026-12-04).
        import xml.etree.ElementTree as ElementTree
        self.assertEqual(ElementTree.fromstring(body["qr_svg"]).tag, "{http://www.w3.org/2000/svg}svg")
        paired = self.phone.post("/connect/pair", json={"code": body["code"], "name": "Pixel",
                                                        "public_key": self.public})
        self.assertEqual(paired.status_code, 200, paired.text)
        key = paired.json()["device_key"]
        listed = self.desk.get("/api/v1/connect/devices", headers=self.auth).json()["devices"]
        self.assertEqual(listed[0]["identity"]["state"], "pinned")
        self.assertTrue(listed[0]["online"] is False)
        self.phone.get("/status", headers={"X-Jarvis-Device": key})
        listed = self.desk.get("/api/v1/connect/devices", headers=self.auth).json()["devices"]
        self.assertTrue(listed[0]["online"])
        self.assertNotIn("public_key", listed[0])

    def test_over_tailscale_the_owner_gets_the_address_to_type_and_a_code_for_a_phone_paired_before(self):
        with mock.patch("jarvis_core.remote_access.status", return_value={"address": "https://my-pc.example.ts.net", "next": []}):
            body = self.desk.post("/api/v1/connect/pair/start", headers=self.auth).json()
            remote = self.desk.get("/api/v1/connect/remote", headers=self.auth).json()
        self.assertEqual((body["address"], body["qr_needs_code"], body["reachable"]), ("https://my-pc.example.ts.net", True, True))
        self.assertIn("a=my-pc.example.ts.net", body["link"])
        self.assertNotIn("s=", body["link"].replace("pc=", "").replace("&a=", ""))      # the secret never travels with an address
        self.assertIn("<svg", body["again_qr_svg"])
        self.assertNotEqual(body["again_qr_svg"], body["qr_svg"])
        self.assertTrue(remote["app_page"].startswith("https://") and "<svg" in remote["app_qr_svg"])
        with mock.patch("jarvis_core.remote_access.status", return_value={"address": "", "next": []}):
            body = self.desk.post("/api/v1/connect/pair/start", headers=self.auth).json()
        self.assertEqual((body["address"], body["reachable"], body["again_qr_svg"]), ("", False, ""))

    def test_a_phone_cant_start_a_pairing_and_nothing_while_paused(self):
        key = app_devices.register("Phone")
        self.assertIn(self.phone.post("/api/v1/connect/pair/start", headers={"X-Jarvis-Device": key}).status_code,
                      (401, 403))
        state.pause()
        self.addCleanup(state.resume)
        self.assertEqual(self.desk.post("/api/v1/connect/pair/start", headers=self.auth).status_code, 409)
        self.assertEqual(self.desk.post("/api/v1/connect/pair/cancel", headers=self.auth).status_code, 200)

    def test_connect_info_tells_the_app_its_key_state_and_no_lan_while_off(self):
        from jarvis_core import phone_addresses

        key = app_devices.register("Phone")
        with mock.patch.object(phone_addresses, "known_for_phone", return_value=[]):
            info = self.phone.get("/app/connect-info", headers={"X-Jarvis-Device": key})
        body = info.json()
        generation = body.pop("net_gen")  # the PC's network generation: 16 hex characters, no address or secret in it
        self.assertRegex(generation, r"^[0-9a-f]{16}$")
        self.assertEqual(body, {"identity": "none", "local_only_mode": False, "lan": None,
                                "grants": sorted(app_devices.DEFAULT_GRANTS), "addresses": []})
        self.assertEqual(self.phone.get("/app/connect-info").status_code, 401)

    def test_connect_info_tells_the_app_its_own_grants_and_follows_changes(self):
        # The orb greys a tile (Send file to PC needs files.read and files.write) only if the phone knows its grants.
        key = app_devices.register("Phone")
        device_id = app_devices.devices()[0]["id"]
        headers = {"X-Jarvis-Device": key}
        self.assertEqual(self.desk.post(f"/api/v1/connect/devices/{device_id}", headers=self.auth,
                                        json={"grants": ["files.write", "assistant"]}).status_code, 200)
        self.assertEqual(self.phone.get("/app/connect-info", headers=headers).json()["grants"],
                         ["assistant", "files.write"])
        self.assertEqual(self.desk.post(f"/api/v1/connect/devices/{device_id}", headers=self.auth,
                                        json={"grants": []}).status_code, 200)
        self.assertEqual(self.phone.get("/app/connect-info", headers=headers).json()["grants"], [])

    def test_offer_and_accept_a_key(self):
        key = app_devices.register("Phone")
        device_id = app_devices.devices()[0]["id"]
        offered = self.phone.post("/app/identity", json={"public_key": self.public}, headers={"X-Jarvis-Device": key})
        self.assertEqual(offered.json()["identity"], "offered")
        refused = self.phone.post(f"/api/v1/connect/devices/{device_id}", json={"accept_key": True},
                                  headers={"X-Jarvis-Device": key})
        self.assertIn(refused.status_code, (401, 403))                                     # not from the phone
        ok = self.desk.post(f"/api/v1/connect/devices/{device_id}", json={"accept_key": True}, headers=self.auth)
        self.assertEqual(ok.json()["device"]["identity"]["state"], "pinned")

    def test_a_pinned_key_cannot_be_swapped_and_accepting_a_key_ends_that_devices_web_sessions(self):
        """Codex review 2026-12-03. A pinned device can't offer another key at all (it must be removed and paired
        again, which ends its sessions), so a VPN cookie can't outlive a key change; and accepting a first key
        still ends the device's web sessions, as defence in depth."""
        pinned = app_devices.register("Pinned", public_key=self.public)
        self.assertEqual(self.phone.post("/app/identity", json={"public_key": new_key()[1]},
                                         headers={"X-Jarvis-Device": pinned}).status_code, 400)
        key = app_devices.register("Phone")
        device_id = next(d["id"] for d in app_devices.devices() if d["name"] == "Phone")
        self.server._sessions.add("old-session", time.time() + 600, device_id)
        self.server._sessions.add("other-device-session", time.time() + 600, "someone-else")
        self.phone.post("/app/identity", json={"public_key": new_key()[1]}, headers={"X-Jarvis-Device": key})
        self.desk.post(f"/api/v1/connect/devices/{device_id}", json={"accept_key": False}, headers=self.auth)
        self.assertIsNotNone(self.server._sessions.entry("old-session"))            # declining changes nothing
        self.phone.post("/app/identity", json={"public_key": new_key()[1]}, headers={"X-Jarvis-Device": key})
        self.desk.post(f"/api/v1/connect/devices/{device_id}", json={"accept_key": True}, headers=self.auth)
        self.assertIsNone(self.server._sessions.entry("old-session"))
        self.assertIsNotNone(self.server._sessions.entry("other-device-session"))

    def test_pin_sign_in_pins_the_key_the_app_sends(self):
        self.server._sessions.add("pin-session", time.time() + 600)  # what the PIN sign-in leaves behind
        self.phone.cookies.set("jarvis_call", "pin-session")
        reply = self.phone.post("/app/register", json={"name": "New", "public_key": self.public})
        self.assertEqual(reply.status_code, 200, reply.text)
        new = app_devices.device(reply.json()["device_key"])
        self.assertEqual(new.get("public_key"), self.public)


class LanSignatureTests(IsolatedState):
    """web.device_ok on a request the local-network listener marked (the scope, never a header)."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(app_devices, "FILE", self.root / "app-devices.json")
        patch.start()
        self.addCleanup(patch.stop)
        connect_identity._seen.clear()
        self.private, self.public = new_key()

    def request(self, key, path="/app/events", sig=None, lan=True):
        from starlette.requests import Request

        headers = [(b"x-jarvis-device", key.encode())]
        if sig:
            headers.append((b"x-jarvis-sig2", sig.encode()))
        scope = {"type": "http", "method": "GET", "path": path, "query_string": b"", "headers": headers}
        if lan:
            scope["jarvis_transport"] = "lan"
        return Request(scope)

    def test_lan_requests_must_be_signed_by_the_pinned_key(self):
        from jarvis_server import web

        token, device_id = app_devices.register("P", kind="phone", public_key=self.public)
        self.assertFalse(web.device_ok(self.request(token), token))                          # unsigned
        self.assertTrue(web.device_ok(self.request(token, sig=sign2(self.private, "GET", "/app/events")), token))
        self.assertEqual(app_devices.presence(device_id)["transport"], "lan")
        other, _ = new_key()
        self.assertFalse(web.device_ok(self.request(token, sig=sign2(other, "GET", "/app/events", nonce="x" * 20)),
                                       token))

    def test_old_devices_without_a_key_stay_off_the_lan_but_keep_tailscale(self):
        from jarvis_server import web

        token = app_devices.register("Old")
        self.assertFalse(web.device_ok(self.request(token), token))
        self.assertTrue(web.device_ok(self.request(token, lan=False), token))

    def test_one_check_per_request(self):
        from jarvis_server import web

        token, _ = app_devices.register("P", kind="phone", public_key=self.public)
        request = self.request(token, sig=sign2(self.private, "GET", "/app/events", nonce="y" * 20))
        self.assertTrue(web.device_ok(request, token))
        self.assertTrue(web.device_ok(request, token))      # the nonce isn't counted as a replay of itself


if __name__ == "__main__":
    unittest.main()
