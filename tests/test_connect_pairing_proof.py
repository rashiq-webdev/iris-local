"""Pairing at an address whose certificate the phone cannot check (the home-network listener's self-signed one): the
proof protocol (connect_pairing.begin / redeem_proof), its routes, and what an attacker can and cannot do with it.

The MITM tests simulate an attacker in code: they do NOT test a real network attack. The honest limits are written as
tests too (test_residual_*), so nobody mistakes the proof for a PAKE.
"""
import base64
import hashlib
import unittest
from unittest import mock

from jarvis_core import app_devices, connect_lan, connect_pairing, phone_addresses, state
from tests.pairing_helpers import FP, lan_pair, lan_pair_payload
from tests.test_connect_lan import LanBase
from tests.test_connect_pairing import new_key
from tests.test_core import IsolatedState

# Shared byte for byte with android/app/src/test/.../PairingProofTest.kt (the phone computes the same proofs).
VECTOR_KEY = ("MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEsrOfB46rjTsB1jaDRiPsCzxMM/FLLxRhiMNC1Y6LPcl1BFvQPvryUPpAQ2OHfhOAKpbDQI/"
              "LgKLo7iZDb/BbEw==")
VECTOR_NONCE = "nonce-vector-0123456789"


class Vectors(unittest.TestCase):
    def test_the_proofs_the_phone_must_reproduce(self):
        der = base64.b64decode(VECTOR_KEY)
        self.assertEqual(connect_pairing.proof_for("code", "123456", FP, VECTOR_NONCE, der),
                         "661e08d43b4c737c2d1c7757f75c24b003163d3780ba6c792acec7bb87684eab")
        # The fingerprint is upper-cased inside the message: a lower-case one gives the same proof.
        self.assertEqual(connect_pairing.proof_for("secret", "s3cret-s3cret-s3cret-0000", "ab" * 32, VECTOR_NONCE, der),
                         "7a17b3886b7e056643edf28212add539e0727186ee5b71359a4028f72da50e2a")

    def test_the_message_layout(self):
        self.assertEqual(connect_pairing.proof_message("code", "ab" * 32, "n", b"\x01"),
                         ("iris-pair-v2\ncode\n" + "AB" * 32 + "\nn\n" + hashlib.sha256(b"\x01").hexdigest()).encode())

    def test_check_code_is_five_groups_of_four(self):
        self.assertEqual(connect_pairing.check_code("0123456789abcdef0123456789abcdef"), "0123-4567-89AB-CDEF-0123")
        self.assertEqual(connect_pairing.check_code(""), "")


class ProofProtocol(IsolatedState):
    """connect_pairing alone, with the device registry replaced."""

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"))
        self.enterContext(mock.patch.object(connect_pairing, "_current", {}))
        self.enterContext(mock.patch.object(connect_pairing, "_fails", []))
        self.enterContext(mock.patch.object(connect_pairing, "_nonces", {}))
        self.private, self.public = new_key()
        self.der = base64.b64decode(self.public)

    def attempt(self, credential, *, kind="code", fp=FP, nonce=None, now=None, public=None, listener=FP):
        begun = connect_pairing.begin(now=now)
        nonce = nonce or begun["nonce"]
        proof = connect_pairing.proof_for(kind, credential, fp, begun["nonce"], self.der)
        return connect_pairing.redeem_proof(kind=kind, proof=proof, nonce=nonce, listener_fingerprint=listener,
                                            name="Pixel", public_key=public or self.public, now=now)

    def test_the_right_code_pairs_once(self):
        code = connect_pairing.start()["code"]
        paired = self.attempt(code)
        self.assertEqual(app_devices.device(paired["device_key"])["id"], paired["id"])
        with self.assertRaises(connect_pairing.PairingError) as caught:
            self.attempt(code)
        self.assertEqual(caught.exception.status, 410)         # single use: the pairing is gone

    def test_the_qr_secret_works_too_and_a_code_proof_is_not_a_secret_proof(self):
        started = connect_pairing.start()
        with self.assertRaises(connect_pairing.PairingError):
            self.attempt(started["code"], kind="secret")       # kind confusion
        connect_pairing.start()
        started = connect_pairing.start()
        self.assertEqual(self.attempt(started["secret"], kind="secret")["days"], app_devices.KEY_DAYS)

    def test_begin_reveals_nothing_and_needs_an_open_pairing(self):
        with self.assertRaises(connect_pairing.PairingError) as caught:
            connect_pairing.begin()
        self.assertEqual(caught.exception.status, 410)
        started = connect_pairing.start()
        reply = connect_pairing.begin()
        text = repr(reply)
        for secret in (started["code"], started["secret"], connect_pairing._current["code"], connect_pairing._current["secret"]):
            self.assertNotIn(secret, text)
        self.assertEqual(set(reply), {"nonce", "expires_in"})

    def test_a_nonce_works_once(self):
        code = connect_pairing.start()["code"]
        begun = connect_pairing.begin()
        good = connect_pairing.proof_for("code", code, FP, begun["nonce"], self.der)
        bad = "0" * 64
        with self.assertRaises(connect_pairing.PairingError):
            connect_pairing.redeem_proof(kind="code", proof=bad, nonce=begun["nonce"], listener_fingerprint=FP,
                                         public_key=self.public)
        with self.assertRaises(connect_pairing.PairingError) as caught:   # the same nonce again, even with the right proof
            connect_pairing.redeem_proof(kind="code", proof=good, nonce=begun["nonce"], listener_fingerprint=FP,
                                         public_key=self.public)
        self.assertEqual(caught.exception.status, 403)
        self.assertEqual(app_devices.devices(), [])

    def test_a_nonce_expires(self):
        code = connect_pairing.start(now=1000)["code"]
        begun = connect_pairing.begin(now=1000)
        proof = connect_pairing.proof_for("code", code, FP, begun["nonce"], self.der)
        with self.assertRaises(connect_pairing.PairingError):
            connect_pairing.redeem_proof(kind="code", proof=proof, nonce=begun["nonce"], listener_fingerprint=FP,
                                         public_key=self.public, now=1000 + connect_pairing.NONCE_SECONDS)
        self.assertEqual(app_devices.devices(), [])

    def test_an_unknown_nonce_is_refused(self):
        connect_pairing.start()
        with self.assertRaises(connect_pairing.PairingError):
            connect_pairing.redeem_proof(kind="code", proof="a" * 64, nonce="never-issued", listener_fingerprint=FP,
                                         public_key=self.public)

    def test_five_wrong_proofs_burn_the_pairing(self):
        code = connect_pairing.start()["code"]
        for _ in range(connect_pairing.MAX_TRIES):
            with self.assertRaises(connect_pairing.PairingError) as caught:
                self.attempt("000000" if code != "000000" else "000001")
            self.assertEqual(caught.exception.status, 403)
        with self.assertRaises(connect_pairing.PairingError) as caught:
            self.attempt(code)                                  # the right one is too late
        self.assertEqual(caught.exception.status, 410)
        self.assertEqual(app_devices.devices(), [])

    def test_the_global_limit_stops_everything_for_ten_minutes(self):
        for _ in range(connect_pairing.GLOBAL_FAILS):
            connect_pairing.start(now=100)
            with self.assertRaises(connect_pairing.PairingError):
                self.attempt("not-the-code", now=100)
        code = connect_pairing.start(now=100)["code"]
        with self.assertRaises(connect_pairing.PairingError) as caught:
            self.attempt(code, now=100)
        self.assertEqual(caught.exception.status, 429)

    def test_nonces_are_capped(self):
        connect_pairing.start()
        for _ in range(connect_pairing.MAX_NONCES):
            connect_pairing.begin()
        with self.assertRaises(connect_pairing.PairingError) as caught:
            connect_pairing.begin()
        self.assertEqual(caught.exception.status, 429)

    def test_a_new_pairing_or_a_cancel_drops_waiting_nonces(self):
        connect_pairing.start()
        connect_pairing.begin()
        connect_pairing.start()
        self.assertEqual(connect_pairing._nonces, {})
        connect_pairing.begin()
        connect_pairing.cancel()
        self.assertEqual(connect_pairing._nonces, {})

    def test_malformed_requests(self):
        connect_pairing.start()
        for kind, proof in (("pin", "a" * 64), ("code", "short"), ("code", "A" * 64), ("code", None)):
            with self.assertRaises(connect_pairing.PairingError) as caught:
                connect_pairing.redeem_proof(kind=kind, proof=proof, nonce="x", listener_fingerprint=FP, public_key=self.public)
            self.assertEqual(caught.exception.status, 400, (kind, proof))
        with self.assertRaises(connect_pairing.PairingError):
            connect_pairing.redeem_proof(kind="code", proof="a" * 64, nonce="x", listener_fingerprint="", public_key=self.public)

    # ------------------------------------------------------------------------------------------ attackers, in code
    def test_a_relay_that_shows_the_phone_its_own_certificate_cannot_pair(self):
        """The phone sees the attacker's certificate (fingerprint M) and proves over M; the attacker forwards that proof
        to the real PC, whose listener certificate is FP. The proof does not match: nothing is paired."""
        code = connect_pairing.start()["code"]
        attacker_cert = "CD" * 32
        with self.assertRaises(connect_pairing.PairingError) as caught:
            self.attempt(code, fp=attacker_cert, listener=FP)
        self.assertEqual(caught.exception.status, 403)
        self.assertEqual(app_devices.devices(), [])
        self.assertEqual(connect_pairing._current["tries"], 1)  # and it was counted

    def test_swapping_the_phones_public_key_in_transit_fails(self):
        code = connect_pairing.start()["code"]
        begun = connect_pairing.begin()
        proof = connect_pairing.proof_for("code", code, FP, begun["nonce"], self.der)
        _, attacker_public = new_key()
        with self.assertRaises(connect_pairing.PairingError):
            connect_pairing.redeem_proof(kind="code", proof=proof, nonce=begun["nonce"], listener_fingerprint=FP,
                                         public_key=attacker_public)
        self.assertEqual(app_devices.devices(), [])

    def test_a_captured_proof_replayed_after_the_genuine_pairing_is_useless(self):
        code = connect_pairing.start()["code"]
        begun = connect_pairing.begin()
        proof = connect_pairing.proof_for("code", code, FP, begun["nonce"], self.der)
        kwargs = dict(kind="code", proof=proof, nonce=begun["nonce"], listener_fingerprint=FP, public_key=self.public)
        connect_pairing.redeem_proof(**kwargs)
        with self.assertRaises(connect_pairing.PairingError):
            connect_pairing.redeem_proof(**kwargs)
        self.assertEqual(len(app_devices.devices()), 1)
        connect_pairing.start()                                 # even into a fresh pairing: new code, new nonces
        with self.assertRaises(connect_pairing.PairingError):
            connect_pairing.redeem_proof(**kwargs)

    def test_residual_a_captured_proof_lets_an_attacker_guess_the_six_digits_offline(self):
        """HONEST LIMIT. A proof keyed by a 6-digit code can be brute-forced by whoever sees it. An attacker who sits on
        the connection, shows the phone its own certificate and captures the phone's proof learns the code in a
        second. The proof therefore does NOT protect the typed-code path by itself: the phone must first anchor the
        certificate out of band (the QR code's fingerprint, or the owner comparing the check code). This test
        shows the attack so the limit stays visible."""
        code = connect_pairing.start()["code"]
        begun = connect_pairing.begin()
        captured = connect_pairing.proof_for("code", code, "CD" * 32, begun["nonce"], self.der)  # over the attacker's cert
        message = connect_pairing.proof_message("code", "CD" * 32, begun["nonce"], self.der)
        import hmac

        found = next(f"{guess:06d}" for guess in range(10 ** 6)
                     if hmac.new(hashlib.sha256(f"{guess:06d}".encode()).digest(), message, hashlib.sha256).hexdigest() == captured)
        self.assertEqual(found, code)
        # The attacker (who dropped the phone's request) can now pair its own device with a fresh nonce.
        _, attacker_public = new_key()
        fresh = connect_pairing.begin()
        proof = connect_pairing.proof_for("code", found, FP, fresh["nonce"], base64.b64decode(attacker_public))
        paired = connect_pairing.redeem_proof(kind="code", proof=proof, nonce=fresh["nonce"], listener_fingerprint=FP,
                                              public_key=attacker_public)
        self.assertTrue(paired["device_key"])

    def test_the_qr_secret_cannot_be_guessed_from_a_captured_proof(self):
        started = connect_pairing.start()
        begun = connect_pairing.begin()
        captured = connect_pairing.proof_for("secret", started["secret"], FP, begun["nonce"], self.der)
        message = connect_pairing.proof_message("secret", FP, begun["nonce"], self.der)
        import hmac

        # A 192-bit secret: the only thing a test can show is that the six-digit space contains nothing that matches.
        for guess in range(0, 10 ** 6, 997):
            self.assertNotEqual(hmac.new(hashlib.sha256(f"{guess:06d}".encode()).digest(), message,
                                         hashlib.sha256).hexdigest(), captured)
        self.assertGreaterEqual(len(started["secret"]), 32)

    def test_audit_never_holds_the_code_the_secret_a_proof_or_a_nonce(self):
        seen = []
        with mock.patch.object(state, "audit", side_effect=lambda *a, **k: seen.append(repr((a, k)))):
            started = connect_pairing.start()
            begun = connect_pairing.begin()
            bad = "0" * 64
            with self.assertRaises(connect_pairing.PairingError):
                connect_pairing.redeem_proof(kind="code", proof=bad, nonce=begun["nonce"], listener_fingerprint=FP,
                                             public_key=self.public)
            self.attempt(started["code"])
        text = " ".join(seen)
        self.assertIn("paired", text)
        for secret in (started["code"], started["secret"], begun["nonce"], connect_pairing._hash(started["code"])):
            self.assertNotIn(secret, text)


class ProofRoutes(LanBase):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(connect_pairing, "_current", {}))
        self.enterContext(mock.patch.object(connect_pairing, "_fails", []))
        self.enterContext(mock.patch.object(connect_pairing, "_nonces", {}))
        self.enterContext(mock.patch.object(connect_lan, "fingerprint", return_value=FP))
        self.new_private, self.new_public = new_key()

    def tailnet(self):
        from starlette.testclient import TestClient

        return TestClient(self.server.build_app(), base_url="https://jarvis-pc.example.ts.net")

    def test_pairing_at_the_home_address_works_with_a_proof_and_reports_the_check_code(self):
        code = connect_pairing.start()["code"]
        payload, begun = lan_pair_payload(self.lan, code, self.new_public)
        self.assertEqual(begun.json()["fingerprint_check"], connect_pairing.check_code(FP))
        reply = self.lan.post("/connect/pair", json=payload)
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(len(app_devices.devices()), 2)

    def test_a_bare_code_is_refused_at_the_home_address(self):
        """Downgrade: a phone (or an attacker's client) sending the code itself gets nothing, and the code is not spent."""
        code = connect_pairing.start()["code"]
        reply = self.lan.post("/connect/pair", json={"code": code, "name": "x", "public_key": self.new_public})
        self.assertEqual(reply.status_code, 400, reply.text)
        self.assertIn("protected form", reply.json()["error"])
        reply = self.lan.post("/connect/pair", json={"secret": "s" * 30, "name": "x", "public_key": self.new_public})
        self.assertEqual(reply.status_code, 400)
        self.assertEqual(connect_pairing.seconds_left() > 0, True)             # still open
        self.assertEqual(connect_pairing._current.get("tries", 0), 0)           # and nothing was counted against it
        self.assertEqual(lan_pair(self.lan, code, self.new_public).status_code, 200)

    def test_a_proof_is_not_accepted_where_the_server_does_not_own_the_certificate(self):
        code = connect_pairing.start()["code"]
        payload, _ = lan_pair_payload(self.lan, code, self.new_public)
        reply = self.tailnet().post("/connect/pair", json=payload, headers={"Tailscale-User-Login": "me@example.com"})
        self.assertEqual(reply.status_code, 400, reply.text)
        begun = self.tailnet().post("/connect/pair/begin", json={}, headers={"Tailscale-User-Login": "me@example.com"})
        self.assertEqual(begun.status_code, 400, begun.text)

    def test_the_existing_certificate_checked_path_is_unchanged(self):
        """Over Tailscale (a certificate the phone checks) the 6-digit code still works as before."""
        code = connect_pairing.start()["code"]
        reply = self.tailnet().post("/connect/pair", json={"code": code, "name": "Pixel", "public_key": self.new_public},
                                    headers={"Tailscale-User-Login": "me@example.com"})
        self.assertEqual(reply.status_code, 200, reply.text)

    def test_begin_with_no_pairing_open_is_gone(self):
        self.assertEqual(self.lan.post("/connect/pair/begin", json={}).status_code, 410)

    def test_the_routes_are_open_on_the_lan_listener_and_closed_on_the_vpn_listener(self):
        from jarvis_core import connect_vpn

        for path in ("/connect/pair", "/connect/pair/begin"):
            self.assertIn(path, connect_vpn.CLOSED)
        self.assertIn(("POST", "/connect/pair/begin"), connect_lan.OPEN)

    def test_the_vpn_transport_is_refused_in_the_handler_too(self):
        from jarvis_server import phone_app
        from starlette.requests import Request

        scope = {"type": "http", "method": "POST", "path": "/connect/pair/begin", "headers": [], "jarvis_transport": "vpn",
                 "query_string": b""}
        for handler in (phone_app.connect_pair_begin, phone_app.connect_pair):
            import asyncio

            reply = asyncio.run(handler(Request(scope)))
            self.assertEqual(reply.status_code, 403)

    def test_a_wrong_proof_counts_against_the_pairing_and_five_burn_it(self):
        code = connect_pairing.start()["code"]
        wrong = "000000" if code != "000000" else "000001"
        for _ in range(connect_pairing.MAX_TRIES):
            self.assertEqual(lan_pair(self.lan, wrong, self.new_public).status_code, 403)
        self.assertEqual(lan_pair(self.lan, code, self.new_public).status_code, 410)

    def test_a_proof_over_another_certificate_is_refused_at_the_listener(self):
        code = connect_pairing.start()["code"]
        reply = lan_pair(self.lan, code, self.new_public, fp="CD" * 32)
        self.assertEqual(reply.status_code, 403, reply.text)
        self.assertEqual(len(app_devices.devices()), 1)

    def test_the_pairing_start_response_carries_the_check_code_and_a_v2_link_only_with_a_listener(self):
        from urllib.parse import parse_qs, urlsplit

        from jarvis_server import api_v1

        running = {"enabled": True, "running": True, "port": 8766, "addresses": ["192.168.1.20"], "fingerprint": FP,
                   "discovery": False, "error": ""}
        with mock.patch.object(connect_lan, "status", return_value=running):
            link = api_v1.pairing_link("S" * 32)
        query = parse_qs(urlsplit(link).query)
        self.assertEqual((query["v"], query["fp"], query["a"]), (["2"], [FP], ["192.168.1.20:8766"]))
        self.assertEqual(query["s"], ["S" * 32])
        with mock.patch.object(connect_lan, "status", return_value={**running, "running": False}):
            with mock.patch("jarvis_core.remote_access.status", return_value={"address": ""}):
                self.assertIn("v=1", api_v1.pairing_link("S" * 32))
            # A new phone knows no address: with Tailscale ready the code carries it (and then never the secret).
            with mock.patch("jarvis_core.remote_access.status", return_value={"address": "https://pc.example.ts.net"}):
                link = api_v1.pairing_link("S" * 32)
        self.assertEqual(parse_qs(urlsplit(link).query)["a"], ["pc.example.ts.net"])
        self.assertNotIn("S" * 32, link)


class Links(unittest.TestCase):
    def test_a_link_without_a_listener_is_the_old_link(self):
        link = connect_pairing.link(secret="S" * 30, pc="PC-1")
        self.assertEqual(link, "jarvis-connect://pair?v=1&s=" + "S" * 30 + "&pc=PC-1")

    def test_an_address_link_has_no_secret(self):
        link = connect_pairing.link(addresses=["https://192.168.1.20:8766"], fingerprint=FP.lower(), pc="PC")
        self.assertNotIn("s=", link.replace("pc=", "").replace("&a=", ""))
        self.assertIn("fp=" + FP, link)
        self.assertIn("a=192.168.1.20%3A8766", link)


class LinkVectors(unittest.TestCase):
    """The exact links the PC makes; the Android PairLinkVectors test parses the same strings."""
    SECRET = "S" * 32

    def test_the_links_the_pc_makes(self):
        self.assertEqual(connect_pairing.link(secret=self.SECRET, pc="PC-1", fingerprint=FP, addresses=["192.168.1.20:8766"]),
                         "jarvis-connect://pair?v=2&s=" + self.SECRET + "&pc=PC-1&fp=" + FP + "&a=192.168.1.20%3A8766")
        self.assertEqual(connect_pairing.link(pc="PC-1", fingerprint=FP, addresses=["https://192.168.1.20:8766"]),
                         "jarvis-connect://pair?v=2&pc=PC-1&fp=" + FP + "&a=192.168.1.20%3A8766")
        self.assertEqual(connect_pairing.link(pc="PC-1", addresses=["https://my-pc.tail1.ts.net"]),
                         "jarvis-connect://pair?v=2&pc=PC-1&a=my-pc.tail1.ts.net")
        self.assertEqual(connect_pairing.link(pc="PC-1", fingerprint=FP, addresses=["https://pc.example.net"]),
                         "jarvis-connect://pair?v=2&pc=PC-1&fp=" + FP + "&a=pc.example.net%3A443")


class Addresses(IsolatedState):

    def test_typed_lan_addresses_and_typos(self):
        self.assertEqual(phone_addresses.normalize("192.168.1.20:8766"), "https://192.168.1.20:8766")
        for typo in ("192.168.1.256:8766", "192.168.1:8766", "192.168.1.20:99999", "192.168.1.20:8766/x", "192.168.1.20 :8766",
                     "http://192.168.1.20:8766", "192.168.1.20:", "0xC0A80114", "3232235796"):
            with self.assertRaises(phone_addresses.AddressError, msg=typo):
                phone_addresses.normalize(typo)

    def test_the_list_view_probes_nothing(self):
        with mock.patch.object(phone_addresses, "_probe", side_effect=AssertionError("network probe")), \
                mock.patch.object(phone_addresses, "_tcp", side_effect=AssertionError("network probe")), \
                mock.patch("jarvis_core.remote_access.status", return_value={"address": "", "next": []}), \
                mock.patch.object(connect_lan, "status", return_value={"running": False, "addresses": [], "port": 8766,
                                                                       "fingerprint": ""}):
            phone_addresses.add_custom("192.168.1.30:8766")
            item = {i["id"]: i for i in phone_addresses.candidates()}["custom:https://192.168.1.30:8766"]
        self.assertEqual(item["pair_here"], "check")                    # only the live Check can say yes

    def probe_sequence(self, *answers):
        return mock.patch.object(phone_addresses, "_probe", side_effect=list(answers))

    def test_a_custom_address_that_answers_with_this_pcs_own_certificate_pairs_pinned(self):
        running = {"running": True, "addresses": ["192.168.1.20"], "port": 8766, "fingerprint": FP}
        with mock.patch.object(connect_lan, "fingerprint", return_value=FP), \
                mock.patch.object(connect_lan, "status", return_value=running), \
                self.probe_sequence(("cert", "", {}), ("ok", FP, {"ok": True, "pair": True})):
            result = phone_addresses._check_custom("192.168.1.30", 8766)
        self.assertEqual((result["pair"]["pair_here"], result["pair"]["pair_mode"], result["pair"]["fingerprint"]),
                         ("yes", "pinned", FP))

    def test_a_custom_address_with_someone_elses_certificate_cannot_pair(self):
        running = {"running": True, "addresses": ["192.168.1.20"], "port": 8766, "fingerprint": FP}
        with mock.patch.object(connect_lan, "fingerprint", return_value=FP), \
                mock.patch.object(connect_lan, "status", return_value=running), \
                self.probe_sequence(("cert", "", {}), ("ok", "CD" * 32, {"ok": True})):
            result = phone_addresses._check_custom("evil.example.net", 8766)
        self.assertEqual(result["pair"]["pair_here"], "no")
        self.assertEqual(result["state"], "warn")

    def test_a_custom_name_that_reaches_the_vpn_listener_cannot_pair(self):
        with self.probe_sequence(("ok", "", {"ok": True, "pair": False})):
            result = phone_addresses._check_custom("tunnel.duckdns.org", 443)
        self.assertEqual(result["pair"]["pair_here"], "no")

    def test_what_the_phone_is_told_after_pairing(self):
        running = {"running": True, "addresses": ["192.168.1.20"], "port": 8766, "fingerprint": FP}
        vpn = {"running": True, "address": "https://t.duckdns.org"}
        phone_addresses.add_custom("custom.example.net")
        phone_addresses._told_cache.update(at=0.0, items=[])
        self.addCleanup(phone_addresses._told_cache.update, at=0.0, items=[])
        with mock.patch("jarvis_core.remote_access.status", return_value={"address": "https://pc.ts.net"}), \
                mock.patch.object(connect_lan, "status", return_value=running), \
                mock.patch("jarvis_core.connect_vpn.status", return_value=vpn):
            told = phone_addresses.known_for_phone()
        self.assertEqual(told, [{"address": "https://pc.ts.net", "mode": "ca", "pair": True},
                                {"address": "https://192.168.1.20:8766", "mode": "pinned", "pair": True, "fingerprint": FP},
                                {"address": "https://t.duckdns.org", "mode": "ca", "pair": False}])


if __name__ == "__main__":
    unittest.main()
