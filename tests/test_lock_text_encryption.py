"""Encrypted typing for lock-screen control (a PIN on a UAC prompt): the phone encrypts typed text to the SYSTEM helper's own key.

Two independent implementations must agree: the helper (Windows CNG + hashlib) and the `cryptography` library (what the phone's
JCA does). Windows only; the helper is in the owner's private build only. Evidence label: unit tests with real P-256 maths, not a
PIN typed on a real UAC prompt.
"""
import base64
import importlib.util
import json
import secrets
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

available = importlib.util.find_spec("unlock_agent") is not None and sys.platform == "win32"

# A fixed vector, shared with android/.../LockControlTest.kt (the phone's side must produce exactly these bytes).
VECTOR_HELPER_D = bytes.fromhex("1111111111111111111111111111111111111111111111111111111111111111")
VECTOR_PHONE_D = bytes.fromhex("2222222222222222222222222222222222222222222222222222222222222222")
VECTOR = {
    "pub": "040217e617f0b6443928278f96999e69a23a4f2c152bdf6d6cdf66e5b80282d4ed194a7debcb97712d2dda3ca85aa8765a56f45fc758599652f2897c65306e5794",
    "eph": "04d65a93977caa3d1b081852ff57a79e465f1660577304baead505dd3a48589cf350185e895372df6221ea3a137557e473fddb6755f05bd507c3c533fce9c91285",
    "secret": "ccfc261f58193c98ca4ad4a53bbac6f0ee29bc4d48438090446908622ca79af6",
    "ct": "f2be13c697548a77168bd7bc46a6e19abbfe7e3e544b636654fda6b3cd8f91939a2afad64a1306a73caaccddcc655a556e7de310a3a6c37143d56f519b1745e3aba5ee7d5dde01d6c2f294eb83487b78f32133e2eb9f6e8956aef066339f0652109539bca88b3723324507d9efb4e689aa1e55d12002be3c9197f0e37156022617210308008d776ed40c28a9368908c9a3ec84bb8b0524bbfe559ac044fa0a34be35d69868195e9f157280ef5b13feef0600cb90d4adfc78e1d69148142dc06d05cd5a0ed37f37e93320c5263f52978c7c91a27caac5f37020787a25e57d010ab4cee87f186cbd63b8852c21cf6a7cdb4f257b596e910b70c002f1abf080eb17",
    "tag": "762912997cd64ffb5774adfc8a4934c1d270bd8e72050ee255e11a1f0c511819",
}
VECTOR_DEVICE, VECTOR_NONCE, VECTOR_TIME = "1474-B553-A27E-5FB4-791B", "AbCdEfGhIjKlMnOpQrSt", 1796470000


@unittest.skipUnless(available, "the unlock helper is in the owner's private build only (and uses Windows CNG)")
class EncryptedTyping(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import unlock_agent

        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        cls.agent, cls.ec, cls.hashes, cls.serialization = unlock_agent, ec, hashes, serialization

    def setUp(self):
        before = self.agent.KEY_READY[0]
        self.agent.KEY_READY[0] = True  # the key folder was verified private (tests of that set it themselves)
        self.addCleanup(self.agent.KEY_READY.__setitem__, 0, before)

    # -------------------------------------------------------------- helpers: the other implementation
    def private(self, d):
        return self.ec.derive_private_key(int.from_bytes(d, "big"), self.ec.SECP256R1())

    def point(self, key):
        return key.public_key().public_bytes(self.serialization.Encoding.X962, self.serialization.PublicFormat.UncompressedPoint)

    def secret_by_cryptography(self, mine, peer_point):
        peer = self.ec.EllipticCurvePublicKey.from_encoded_point(self.ec.SECP256R1(), peer_point)
        return mine.exchange(self.ec.ECDH(), peer)

    def make_key_file(self, folder, d=VECTOR_HELPER_D):
        key = self.private(d)
        path = Path(folder) / "enc.key"
        path.write_text(json.dumps({"d": d.hex(), "pub": self.point(key).hex()}), encoding="utf-8")
        return path, key

    def phone_request(self, text, helper_point, device=VECTOR_DEVICE, nonce=VECTOR_NONCE, stamp=VECTOR_TIME, phone_d=None):
        phone = self.private(phone_d) if phone_d else self.ec.generate_private_key(self.ec.SECP256R1())
        eph = self.point(phone)
        secret = self.secret_by_cryptography(phone, helper_point)
        ciphertext, tag = self.agent.text_encrypt(secret, device, nonce, stamp, eph, text.encode("utf-8"))
        return {"device": device, "nonce": nonce, "time": stamp}, {"eph": eph.hex(), "ct": ciphertext.hex(), "tag": tag.hex()}

    # -------------------------------------------------------------- CNG against plain arithmetic
    def test_cng_ecdh_matches_the_other_implementation_in_both_directions(self):
        for _ in range(12):  # different leading-zero secrets and byte orders all appear
            a, b = self.ec.generate_private_key(self.ec.SECP256R1()), self.ec.generate_private_key(self.ec.SECP256R1())
            d = a.private_numbers().private_value.to_bytes(32, "big")
            ours = self.agent.ecdh_secret(d, self.point(a), self.point(b))
            self.assertEqual(ours, self.secret_by_cryptography(a, self.point(b)))
            self.assertEqual(ours, self.secret_by_cryptography(b, self.point(a)))

    def test_a_generated_key_is_a_real_p256_pair(self):
        d, point = self.agent.ecdh_generate()
        self.assertEqual(len(d), 32)
        self.assertEqual(point, self.point(self.private(d)))

    def test_a_point_that_is_not_on_the_curve_is_refused(self):
        d, point = self.agent.ecdh_generate()
        self.assertIsNone(self.agent.ecdh_secret(d, point, b"\x04" + b"\x01" * 64))
        self.assertIsNone(self.agent.ecdh_secret(d, point, b"\x02" + b"\x01" * 32))

    # -------------------------------------------------------------- the cipher
    def test_the_fixed_vector_the_phone_must_reproduce(self):
        helper, phone = self.private(VECTOR_HELPER_D), self.private(VECTOR_PHONE_D)
        eph = self.point(phone)
        secret = self.secret_by_cryptography(phone, self.point(helper))
        ciphertext, tag = self.agent.text_encrypt(secret, VECTOR_DEVICE, VECTOR_NONCE, VECTOR_TIME, eph, b"482915")
        self.assertEqual(self.point(helper).hex(), VECTOR["pub"])
        self.assertEqual(eph.hex(), VECTOR["eph"])
        self.assertEqual(secret.hex(), VECTOR["secret"])
        self.assertEqual((ciphertext.hex(), tag.hex()), (VECTOR["ct"], VECTOR["tag"]))  # android LockControlTest.kt must produce these too
        self.assertEqual(len(ciphertext), 256)
        self.assertEqual(self.agent.text_decrypt(secret, VECTOR_DEVICE, VECTOR_NONCE, VECTOR_TIME, eph, ciphertext, tag), b"482915")

    def test_the_ciphertext_does_not_show_the_length_or_the_text(self):
        secret = secrets.token_bytes(32)
        eph = b"\x04" + secrets.token_bytes(64)
        short, _ = self.agent.text_encrypt(secret, "d" * 8, "n" * 16, 1, eph, b"1")
        full, _ = self.agent.text_encrypt(secret, "d" * 8, "n" * 16, 1, eph, b"x" * 64)
        self.assertEqual(len(short), len(full))
        self.assertNotIn(b"x" * 8, full)

    # -------------------------------------------------------------- the helper's decrypt, through its own key file
    def test_the_helper_reads_what_the_phone_encrypted(self):
        with tempfile.TemporaryDirectory() as folder:
            path, key = self.make_key_file(folder)
            for text in ("482915", "1", "p" * 64, "கடவுச்சொல்"):
                control, payload = self.phone_request(text, self.point(key))
                found = self.agent.decrypt_etext(control, payload, key_file=path)
                self.assertEqual(found, {"hex": text.encode("utf-8").hex()}, text)

    def test_any_change_to_what_the_cipher_is_bound_to_makes_it_unreadable(self):
        with tempfile.TemporaryDirectory() as folder:
            path, key = self.make_key_file(folder)
            control, payload = self.phone_request("482915", self.point(key))
            read = lambda c=control, p=payload: self.agent.decrypt_etext(c, p, key_file=path)  # noqa: E731
            self.assertIsNotNone(read())
            for field, value in (("device", "AAAA-BBBB-CCCC-DDDD-EEEE"), ("nonce", "Z" * 20), ("time", control["time"] + 1)):
                self.assertIsNone(read({**control, field: value}), field)
            flipped = payload["ct"][:-2] + ("00" if payload["ct"][-2:] != "00" else "01")
            self.assertIsNone(read(p={**payload, "ct": flipped}))
            self.assertIsNone(read(p={**payload, "tag": "00" * 32}))
            other = self.point(self.private(secrets.token_bytes(31) + b"\x07"))
            self.assertIsNone(read(p={**payload, "eph": other.hex()}))             # another ephemeral key
            self.assertIsNone(read(p={**payload, "eph": "04" + "01" * 64}))         # not on the curve

    def test_a_ciphertext_for_another_helper_key_is_unreadable(self):
        with tempfile.TemporaryDirectory() as folder:
            path, _ = self.make_key_file(folder)
            stranger = self.ec.generate_private_key(self.ec.SECP256R1())
            control, payload = self.phone_request("482915", self.point(stranger))
            self.assertIsNone(self.agent.decrypt_etext(control, payload, key_file=path))

    def test_no_key_file_means_no_typing(self):
        with tempfile.TemporaryDirectory() as folder:
            control, payload = self.phone_request("1", self.point(self.private(VECTOR_HELPER_D)))
            self.assertIsNone(self.agent.decrypt_etext(control, payload, key_file=Path(folder) / "missing.key"))

    # -------------------------------------------------------------- the whole request, signed, through handle_input
    def signed(self, key_file_folder, text="482915", mutate=None):
        path, helper = self.make_key_file(key_file_folder)
        phone_key = self.ec.generate_private_key(self.ec.SECP256R1())
        spki = phone_key.public_key().public_bytes(self.serialization.Encoding.DER, self.serialization.PublicFormat.SubjectPublicKeyInfo)
        device = self.agent.fingerprint_of(spki)
        nonce, stamp = secrets.token_urlsafe(16), int(time.time())
        control, payload = self.phone_request(text, self.point(helper), device=device, nonce=nonce, stamp=stamp)
        if mutate:
            payload = mutate(payload)
        message = self.agent.control_message(device, nonce, stamp, "etext", payload)
        sig = phone_key.sign(message, self.ec.ECDSA(self.hashes.SHA256()))
        request = {**control, "action": "etext", "sig": base64.b64encode(sig).decode(), **payload}
        return request, {device: spki}, path

    def handle(self, request, trusted, path, runner):
        self.agent._control_seen.clear()
        self.agent._control_last[0] = 0.0
        with mock.patch.object(self.agent, "CONTROL_GAP", 0), mock.patch.object(self.agent, "log") as log, \
                mock.patch.object(self.agent, "ENC_KEY", path):
            return self.agent.handle_input(request, trusted=trusted, runner=runner), log

    def test_a_signed_encrypted_text_is_typed_as_plain_text_and_never_logged(self):
        with tempfile.TemporaryDirectory() as folder:
            request, trusted, path = self.signed(folder)
            seen = []
            result, log = self.handle(request, trusted, path, lambda action, payload: seen.append((action, payload)) or {"ok": True, "detail": "typed"})
            self.assertTrue(result["ok"])
            self.assertEqual(seen, [("text", {"hex": b"482915".hex()})])
            logged = " ".join(str(call) for call in log.call_args_list)
            self.assertNotIn("482915", logged)
            self.assertNotIn(b"482915".hex(), logged)

    def test_a_good_ciphertext_with_a_bad_signature_is_never_decrypted_or_typed(self):
        with tempfile.TemporaryDirectory() as folder:
            request, trusted, path = self.signed(folder)
            request["sig"] = base64.b64encode(b"\x30\x06\x02\x01\x01\x02\x01\x01").decode()
            seen = []
            with mock.patch.object(self.agent, "decrypt_etext") as decrypt:
                result, _ = self.handle(request, trusted, path, lambda a, p: seen.append(a) or {"ok": True})
            self.assertFalse(result["ok"])
            decrypt.assert_not_called()
            self.assertEqual(seen, [])

    def test_an_unreadable_text_is_reported_without_typing_anything(self):
        with tempfile.TemporaryDirectory() as folder:
            request, trusted, path = self.signed(folder)
            path.write_text(json.dumps({"d": ("33" * 32), "pub": self.point(self.private(bytes.fromhex("33" * 32))).hex()}), encoding="utf-8")
            seen = []
            result, _ = self.handle(request, trusted, path, lambda a, p: seen.append(a) or {"ok": True})
            self.assertEqual((result["ok"], result["reason"]), (False, "bad_text"))
            self.assertEqual(seen, [])

    def test_a_replayed_encrypted_text_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            request, trusted, path = self.signed(folder)
            first, _ = self.handle(request, trusted, path, lambda a, p: {"ok": True})
            with mock.patch.object(self.agent, "CONTROL_GAP", 0), mock.patch.object(self.agent, "log"), mock.patch.object(self.agent, "ENC_KEY", path):
                second = self.agent.handle_input(request, trusted=trusted, runner=lambda a, p: {"ok": True})
            self.assertTrue(first["ok"])
            self.assertFalse(second["ok"])

    def test_plain_text_from_the_wire_is_refused_even_when_validly_signed(self):
        with tempfile.TemporaryDirectory() as folder:
            path, helper = self.make_key_file(folder)
            phone_key = self.ec.generate_private_key(self.ec.SECP256R1())
            spki = phone_key.public_key().public_bytes(self.serialization.Encoding.DER, self.serialization.PublicFormat.SubjectPublicKeyInfo)
            device, nonce, stamp = self.agent.fingerprint_of(spki), secrets.token_urlsafe(16), int(time.time())
            payload = {"hex": b"482915".hex()}
            sig = phone_key.sign(self.agent.control_message(device, nonce, stamp, "text", payload), self.ec.ECDSA(self.hashes.SHA256()))
            request = {"device": device, "nonce": nonce, "time": stamp, "action": "text", "sig": base64.b64encode(sig).decode(), **payload}
            seen = []
            with mock.patch.object(self.agent, "CONTROL_GAP", 0), mock.patch.object(self.agent, "log"):
                result = self.agent.handle_input(request, trusted={device: spki}, runner=lambda a, p: seen.append(a) or {"ok": True})
            self.assertFalse(result["ok"])
            self.assertEqual(seen, [])

    def test_an_encrypted_text_is_good_for_ten_seconds_only(self):
        with tempfile.TemporaryDirectory() as folder:
            request, trusted, path = self.signed(folder)
            later = request["time"] + 11
            with mock.patch.object(self.agent, "CONTROL_GAP", 0), mock.patch.object(self.agent, "log"), mock.patch.object(self.agent, "ENC_KEY", path):
                self.agent._control_seen.clear()
                stale = self.agent.handle_input(request, trusted=trusted, runner=lambda a, p: {"ok": True}, now=later)
                self.agent._control_seen.clear()
                fresh = self.agent.handle_input(request, trusted=trusted, runner=lambda a, p: {"ok": True}, now=request["time"] + 9)
            self.assertFalse(stale["ok"])
            self.assertTrue(fresh["ok"])

    def test_a_missing_key_is_reported_apart_from_an_unreadable_text(self):
        with tempfile.TemporaryDirectory() as folder:
            request, trusted, path = self.signed(folder)
            path.unlink()
            result, _ = self.handle(request, trusted, path, lambda a, p: {"ok": True})
            self.assertEqual((result["ok"], result["reason"]), (False, "no_key"))

    def test_a_key_in_a_folder_that_was_not_verified_private_is_never_used(self):
        with tempfile.TemporaryDirectory() as folder:
            request, trusted, path = self.signed(folder)
            self.agent.KEY_READY[0] = False
            seen = []
            result, _ = self.handle(request, trusted, path, lambda a, p: seen.append(a) or {"ok": True})
            self.assertEqual((result["ok"], result["reason"]), (False, "no_key"))
            self.assertEqual(seen, [])

    def test_the_fields_are_strict(self):
        clean = self.agent.clean_payload
        good = {"device": "x" * 8, "nonce": "n" * 16, "time": 1, "action": "etext", "sig": "", "eph": "04" + "ab" * 64,
                "ct": "00" * 256, "tag": "11" * 32}
        self.assertIsNotNone(clean("etext", good))
        for field, value in (("eph", "03" + "ab" * 64), ("eph", "04" + "ab" * 63), ("ct", "00" * 255), ("ct", "0G" * 256),
                             ("tag", "11" * 31), ("ct", 5)):
            self.assertIsNone(clean("etext", {**good, field: value}), (field, value))
        self.assertIsNone(clean("etext", {**good, "extra": "x"}))
        self.assertIsNone(clean("etext", {k: v for k, v in good.items() if k != "tag"}))

    # -------------------------------------------------------------- the typing key file
    def key_paths(self, home):
        return (mock.patch.object(self.agent, "HOME", home), mock.patch.object(self.agent, "ENC_DIR", home / "private"),
                mock.patch.object(self.agent, "ENC_KEY", home / "private" / "enc.key"), mock.patch.object(self.agent, "ENC_PUB", home / "enc.pub"),
                mock.patch.object(self.agent, "LOG", home / "unlock.log"))

    def test_the_key_is_born_in_a_folder_that_is_already_private_and_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            calls = []

            def restrict(path, folder=False):
                calls.append((Path(path).name, folder, sorted(p.name for p in Path(path).iterdir()) if Path(path).is_dir() else None))
                return True

            patches = self.key_paths(home) + (mock.patch.object(self.agent, "_restrict", restrict),)
            for patch in patches:
                patch.start()
                self.addCleanup(patch.stop)
            point = self.agent.ensure_text_key()
            self.assertEqual(calls, [("private", True, [])])               # the FOLDER was locked while it was still empty
            self.assertEqual(len(point), 65)
            self.assertTrue((home / "private" / "enc.key").exists())
            self.assertFalse((home / "enc.key").exists())                  # never in the folder that lets Users read
            self.assertEqual((home / "enc.pub").read_text(encoding="utf-8").strip(), point.hex())
            self.assertEqual(self.agent.ensure_text_key(), point)          # kept, not regenerated ...
            self.assertEqual([c[0] for c in calls], ["private", "private"])  # ... and the folder's ACL re-applied on every start

    def test_an_old_key_in_the_helper_folder_is_deleted_at_start(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            (home / "enc.key").write_text("old", encoding="utf-8")
            (home / "enc.key.tmp").write_text("old", encoding="utf-8")
            patches = self.key_paths(home) + (mock.patch.object(self.agent, "_restrict", lambda path, folder=False: True),)
            for patch in patches:
                patch.start()
                self.addCleanup(patch.stop)
            self.assertIsNotNone(self.agent.ensure_text_key())
            self.assertFalse((home / "enc.key").exists() or (home / "enc.key.tmp").exists())
            self.assertTrue(self.agent.KEY_READY[0])

    def test_a_key_folder_that_is_a_link_is_refused_and_nothing_is_made(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            patches = self.key_paths(home) + (mock.patch.object(self.agent, "_restrict", lambda path, folder=False: True),
                                              mock.patch.object(self.agent, "_is_reparse", lambda path: True))
            (home / "private").mkdir()
            for patch in patches:
                patch.start()
                self.addCleanup(patch.stop)
            self.assertIsNone(self.agent.ensure_text_key())
            self.assertFalse(self.agent.KEY_READY[0])
            self.assertFalse((home / "private" / "enc.key").exists())

    def test_if_the_folder_cannot_be_restricted_no_key_is_made(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            patches = self.key_paths(home) + (mock.patch.object(self.agent, "_restrict", lambda path, folder=False: False),)
            for patch in patches:
                patch.start()
                self.addCleanup(patch.stop)
            self.assertIsNone(self.agent.ensure_text_key())
            self.assertEqual(sorted(p.name for p in home.rglob("*") if p.is_file() and p.name != "unlock.log"), [])

    def test_a_failure_while_writing_leaves_no_temporary_key_behind(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            patches = self.key_paths(home) + (mock.patch.object(self.agent, "_restrict", lambda path, folder=False: True),
                                              mock.patch("os.replace", side_effect=OSError("disk full")))
            for patch in patches:
                patch.start()
                self.addCleanup(patch.stop)
            self.assertIsNone(self.agent.ensure_text_key())
            self.assertEqual(sorted(p.name for p in home.rglob("*") if p.is_file() and p.name != "unlock.log"), [])

    def test_restrict_leaves_only_system_and_administrators_on_the_file(self):
        """The folder's own ACL lets every user read (setup-unlock.ps1 grants Users RX): the key file must not inherit that."""
        import subprocess

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "enc.key"
            path.write_text("", encoding="utf-8")
            self.assertTrue(self.agent._restrict(path))  # a file: SYSTEM and Administrators only
            listing = subprocess.run(["icacls", str(path)], capture_output=True, text=True, creationflags=0x08000000).stdout
            entries = [line.strip() for line in listing.replace(str(path), "").splitlines() if ":(" in line]
            self.assertIn(r"NT AUTHORITY\SYSTEM:(F)", entries)
            self.assertIn(r"BUILTIN\Administrators:(F)", entries)
            for entry in entries:  # nobody else can read it and nothing is inherited from the folder (which lets Users read)
                self.assertNotRegex(entry, r"Users|Everyone|\(I\)", entry)

    def test_the_fingerprint_has_the_shape_the_phone_shows(self):
        text = self.agent.fingerprint_of_point(self.point(self.private(VECTOR_HELPER_D)))
        self.assertRegex(text, r"^[0-9A-F]{4}(-[0-9A-F]{4}){4}$")


if __name__ == "__main__":
    unittest.main()
