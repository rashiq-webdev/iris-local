"""Device request signatures cover the body (security review item 7): v2, and v1 only for devices paired before it."""
import asyncio
import hashlib
import json
import secrets
import unittest
from unittest import mock

from jarvis_core import app_devices, connect_identity, state
from tests.test_connect_lan import LanBase
from tests.test_connect_pairing import new_key, sign, sign2
from tests.test_connect_vpn import VpnBase

PUB = "MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAEhAVoa5LGy33SsgQz1ncCUl0PywQ+HnS61HYJ+aU1+csxpGry6imhcHy89oBDY4KlZzL43gu6QgCW0K9vyQ5XUg=="
HASH = "96be94e0ff812fb80fb0eea7b8fed8cb815fd099f2111db82f1393fae7f0fcc6"
SIG = "MEUCIQCi/hf+tpCj9QpFUtG2DcCYoa5RT0DaMEgjgGI9nl50DAIgRp1rmaSdMYOJVC0Us3TtXvBay9NiV4axk1b/qEMAloY="
PATH = "/app/status"
BODY = b'{"battery": 50}'


class MessageTests(unittest.TestCase):
    def setUp(self):
        connect_identity._seen.clear()
        self.private, self.public = new_key()

    def test_the_phones_vector_verifies_here_too(self):
        """The same vector is in ConnectTest.kt."""
        header = f"1795700000.vector-nonce-123456.{HASH}.{SIG}"
        self.assertEqual(HASH, hashlib.sha256(b'{"action":"tap"}').hexdigest())
        self.assertEqual(connect_identity.verify_v2(PUB, "POST", "/screen/input?x=1", header, now=1795700000), (True, "", HASH))

    def test_it_covers_method_path_time_and_the_body_hash_and_works_once(self):
        header = sign2(self.private, "POST", PATH, BODY)
        stamp, nonce, digest, signature = header.split(".")
        other = hashlib.sha256(b"other").hexdigest()
        for method, path, changed in (("GET", PATH, header), ("POST", "/x", header), ("POST", PATH, f"{stamp}.{nonce}.{other}.{signature}"),
                                      ("POST", PATH, f"{int(stamp) + 1}.{nonce}.{digest}.{signature}")):
            self.assertEqual(connect_identity.verify_v2(self.public, method, path, changed)[:2], (False, "bad signature"))
        self.assertTrue(connect_identity.verify_v2(self.public, "POST", PATH, header)[0])
        self.assertEqual(connect_identity.verify_v2(self.public, "POST", PATH, header)[1], "replayed")
        self.assertEqual(connect_identity.verify_v2(self.public, "GET", "/", sign2(self.private, "GET", "/", stamp=1))[1], "expired")

    def test_a_v1_signature_is_not_a_v2_one_or_the_other_way_round(self):
        one, two = sign(self.private, "GET", "/"), sign2(self.private, "GET", "/")
        self.assertFalse(connect_identity.verify_v2(self.public, "GET", "/", one)[0])
        self.assertFalse(connect_identity.verify(self.public, "GET", "/", two)[0])


class ListenerRules:
    """The same rules on both listeners."""

    def paired_before(self):
        items = json.loads(app_devices.FILE.read_text(encoding="utf-8"))
        items[0].pop("sig", None)
        app_devices.FILE.write_text(json.dumps(items), encoding="utf-8")
        getattr(connect_identity, "_old_audited", {}).clear()

    def post(self, body=BODY, **headers):
        return self.listener().post(PATH, content=body, headers={"X-Jarvis-Device": self.key, "content-type": "application/json",
                                                                 **{name.replace("_", "-"): value for name, value in headers.items()}})

    def v1(self):
        return sign(self.private, "POST", PATH, nonce=secrets.token_urlsafe(18))

    def test_a_signed_body_arrives_and_a_changed_one_does_not(self):
        self.assertEqual(self.post(x_jarvis_sig2=sign2(self.private, "POST", PATH, BODY)).status_code, 200)
        self.assertEqual(app_devices.devices()[0]["status"].get("battery"), 50)
        reply = self.post(b'{"battery": 99}', x_jarvis_sig2=sign2(self.private, "POST", PATH, BODY))
        self.assertEqual(reply.status_code, 401, reply.text)
        self.assertEqual(app_devices.devices()[0]["status"].get("battery"), 50)  # no route saw it
        self.assertEqual(self.post(b"", x_jarvis_sig2=sign2(self.private, "POST", PATH, BODY)).status_code, 401)
        self.assertIn("isn't the signed one", state.AUDIT.read_text(encoding="utf-8"))

    def test_a_body_on_a_get_must_be_signed_too(self):
        reply = self.listener().request("GET", "/api/v1/status", content=b"extra", headers={
            "X-Jarvis-Device": self.key, "X-Jarvis-Sig2": sign2(self.private, "GET", "/api/v1/status")})
        self.assertEqual(reply.status_code, 401)

    def test_a_device_paired_before_v2_may_still_use_v1_and_it_is_audited_without_flooding(self):
        self.paired_before()
        for _ in range(5):
            self.assertEqual(self.post(x_jarvis_sig=self.v1()).status_code, 200)
        self.assertEqual(state.AUDIT.read_text(encoding="utf-8").count("old_signature"), 1)

    def test_the_first_v2_signature_ends_v1_for_that_device(self):
        self.paired_before()
        self.assertEqual(self.post(x_jarvis_sig2=sign2(self.private, "POST", PATH, BODY)).status_code, 200)
        reply = self.post(x_jarvis_sig=self.v1())
        self.assertEqual((reply.status_code, reply.json()["error"]), (401, "Update the Iris app on this phone."))

    def test_a_newly_paired_device_must_use_v2(self):
        self.assertEqual(self.post(x_jarvis_sig=self.v1()).status_code, 401)

    def test_a_key_the_owner_accepts_now_must_use_v2_too(self):
        """A phone paired with the PIN has no key; one it offers and the owner accepts at the PC is a new pinned key."""
        self.private, public = new_key()
        self.key = app_devices.register("Old phone")
        device_id = app_devices.device(self.key)["id"]
        app_devices.offer_key(device_id, public)
        app_devices.update(device_id, accept_key=True)
        self.assertEqual(self.post(x_jarvis_sig=self.v1()).status_code, 401)
        self.assertEqual(self.post(x_jarvis_sig2=sign2(self.private, "POST", PATH, BODY)).status_code, 200)

    def test_a_bad_v2_header_never_falls_back_to_v1(self):
        self.paired_before()
        for bad in (sign2(new_key()[0], "POST", PATH, BODY), "", "1.2.3", sign2(self.private, "POST", "/other", BODY)):
            self.assertEqual(self.post(x_jarvis_sig=self.v1(), x_jarvis_sig2=bad).status_code, 401, bad)

    def test_the_phones_pair_of_headers_with_one_nonce_works_once(self):
        self.paired_before()
        nonce = secrets.token_urlsafe(18)
        both = {"x_jarvis_sig": sign(self.private, "POST", PATH, nonce=nonce), "x_jarvis_sig2": sign2(self.private, "POST", PATH, BODY, nonce=nonce)}
        self.assertEqual([self.post(**both).status_code, self.post(**both).status_code], [200, 401])

    def test_two_v2_headers_are_refused(self):
        good = sign2(self.private, "POST", PATH, BODY)
        reply = self.listener().post(PATH, content=BODY, headers=[
            ("X-Jarvis-Device", self.key), ("content-type", "application/json"), ("X-Jarvis-Sig2", good), ("X-Jarvis-Sig2", good)])
        self.assertEqual(reply.status_code, 400)

    def test_a_body_past_the_limit_is_refused_before_it_is_read(self):
        with mock.patch.object(connect_identity, "MAX_BODY", 10):
            self.assertEqual(self.post(x_jarvis_sig2=sign2(self.private, "POST", PATH, BODY)).status_code, 413)


class LanSignatureTests(ListenerRules, LanBase):
    def listener(self):
        return self.lan


class VpnSignatureTests(ListenerRules, VpnBase):
    def listener(self):
        return self.vpn


class StreamedBodyTests(unittest.TestCase):
    def read(self, chunks, digest, headers=()):
        events = [{"type": "http.request", "body": chunk, "more_body": n < len(chunks) - 1} for n, chunk in enumerate(chunks)]
        events.append({"type": "http.disconnect"})

        async def receive():
            return events.pop(0)

        async def run():
            again, bad = await connect_identity.signed_body({"headers": list(headers)}, receive, digest)
            return (await again(), await again()) if again else bad

        return asyncio.run(run())

    def test_a_large_upload_in_pieces_is_checked_and_handed_on_whole(self):
        chunks = [bytes([n]) * 65536 for n in range(128)]  # 8 MB, the largest file piece the phone sends
        whole = b"".join(chunks)
        first, then = self.read(chunks, hashlib.sha256(whole).hexdigest())
        self.assertEqual((first["body"] == whole, first["more_body"], then["type"]), (True, False, "http.disconnect"))

    def test_a_streamed_body_past_the_limit_or_cut_short_is_refused(self):
        with mock.patch.object(connect_identity, "MAX_BODY", 100):
            self.assertEqual(self.read([b"x" * 60, b"x" * 60], "0" * 64)[0], 413)
            self.assertEqual(self.read([b"x"], "0" * 64, headers=[(b"content-length", b"101")])[0], 413)
        self.assertEqual(self.read([], "0" * 64)[0], 400)


if __name__ == "__main__":
    unittest.main()
