"""Stage 1 of lock-screen control: the SYSTEM helper only accepts input that an enrolled phone signed.

The signatures here are made with the `cryptography` library (what a real P-256 key does) and checked by the helper's own code,
which uses Windows' CNG: two independent implementations that must agree. Windows-only (CNG), and the helper is in the owner's
private build only.
"""
import base64
import importlib.util
import json
import secrets
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

available = importlib.util.find_spec("unlock_agent") is not None and sys.platform == "win32"


@unittest.skipUnless(available, "the unlock helper is in the owner's private build only (and uses Windows CNG)")
class ControlHelper(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import unlock_agent

        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        cls.agent, cls.ec, cls.hashes, cls.serialization = unlock_agent, ec, hashes, serialization

    def setUp(self):
        self.key = self.ec.generate_private_key(self.ec.SECP256R1())
        self.spki = self.key.public_key().public_bytes(self.serialization.Encoding.DER,
                                                       self.serialization.PublicFormat.SubjectPublicKeyInfo)
        self.device = self.agent.fingerprint_of(self.spki)  # the id IS the key's fingerprint
        self.trusted = {self.device: self.spki}
        self.agent._control_seen.clear()
        self.agent._control_last[0] = 0.0
        for patch in (mock.patch.object(self.agent, "CONTROL_GAP", 0), mock.patch.object(self.agent, "log"),
                      mock.patch.object(self.agent, "PLAIN_TEXT", True)):  # these tests are about the plain text path itself
            patch.start()
            self.addCleanup(patch.stop)

    def sign(self, message, key=None):
        return (key or self.key).sign(message, self.ec.ECDSA(self.hashes.SHA256()))

    def control(self, action="click", now=None, signer=None, device=None, **fields):
        now = int(time.time() if now is None else now)
        nonce = secrets.token_urlsafe(16)
        device = device or self.device
        payload = fields or {"click": {"x": 500, "y": 400}, "key": {"key": "enter"}, "text": {"hex": "31323334"}}[action]
        try:
            message = self.agent.control_message(device, nonce, now, action, payload)
        except KeyError:  # invalid fields on purpose: sign something, the FIELDS are what the test is about
            message = f"{device}|{nonce}|{now}|{action}|{sorted(payload.items())}".encode()
        return {"device": device, "nonce": nonce, "time": now, "action": action,
                "sig": base64.b64encode(self.sign(message, signer)).decode(), **payload}

    # ------------------------------------------------------------------ the signature check itself (CNG vs cryptography)
    def test_a_real_signature_verifies_and_anything_else_does_not(self):
        message = b"jarvis test message"
        signature = self.sign(message)
        verify = self.agent.p256_verify
        self.assertTrue(verify(self.spki, message, signature))
        self.assertFalse(verify(self.spki, message + b"!", signature))                       # another message
        self.assertFalse(verify(self.spki, message, signature[:-1] + bytes([signature[-1] ^ 1])))  # a flipped bit
        other = self.ec.generate_private_key(self.ec.SECP256R1())
        self.assertFalse(verify(self.spki, message, self.sign(message, other)))               # another key
        self.assertFalse(verify(self.spki, message, signature + b"\x00"))                     # trailing byte
        self.assertFalse(verify(self.spki, message, b""))
        self.assertFalse(verify(b"\x00" * 91, message, signature))                            # not a key
        self.assertFalse(verify(self.spki[:-1], message, signature))

    def test_many_random_signatures_agree_between_the_two_implementations(self):
        for _ in range(40):  # different lengths of r and s (leading zero bytes, high bits) all appear
            message = secrets.token_bytes(secrets.randbelow(80) + 1)
            self.assertTrue(self.agent.p256_verify(self.spki, message, self.sign(message)))

    def test_a_point_that_is_not_on_the_curve_is_refused(self):
        bad = bytearray(self.spki)
        bad[-1] ^= 0x01  # moves Y off the curve
        self.assertFalse(self.agent.p256_verify(bytes(bad), b"m", self.sign(b"m")))

    def test_der_must_be_strict(self):
        raw = self.agent.der_to_raw
        good = self.sign(b"x")
        self.assertEqual(len(raw(good)), 64)
        for bad in (b"", b"\x30\x00", good[:-2], good + b"\x00", b"\x31" + good[1:], bytes([0x30, 0x06, 2, 1, 0, 2, 1, 1]),
                    bytes([0x30, 0x08, 2, 2, 0, 1, 2, 2, 0, 1]),            # needless leading zeros
                    bytes([0x30, 0x06, 2, 1, 0x80, 2, 1, 1])):                 # negative integer
            self.assertIsNone(raw(bad), bad.hex())

    # ------------------------------------------------------------------ what a request must be
    def test_a_good_signed_request_is_accepted_once(self):
        for action, expected in (("click", {"x": 500, "y": 400}), ("key", {"key": "enter"}), ("text", {"hex": "31323334"})):
            found, why = self.agent.check_control(self.control(action), self.trusted)
            self.assertEqual((found, why), ((action, expected), "ok"))

    def test_a_replay_is_refused(self):
        request = self.control()
        self.assertEqual(self.agent.check_control(request, self.trusted)[1], "ok")
        self.assertEqual(self.agent.check_control(request, self.trusted)[1], "replayed")

    def test_a_failed_attempt_does_not_use_up_the_nonce(self):
        request = self.control()
        tampered = {**request, "x": 501}
        self.assertEqual(self.agent.check_control(tampered, self.trusted)[1], "bad signature")
        self.assertEqual(self.agent.check_control(request, self.trusted)[1], "ok")

    def test_the_signature_covers_every_field(self):
        request = self.control("click")
        for change in ({"x": 1}, {"y": 1}, {"device": self.device[:-1] + "Z"}, {"time": request["time"] + 1},
                       {"nonce": secrets.token_urlsafe(16)}, {"action": "key", "key": "enter"}):
            tampered = {k: v for k, v in {**request, **change}.items() if not (change.get("action") == "key" and k in ("x", "y"))}
            found, _ = self.agent.check_control(tampered, {**self.trusted, self.device[:-1] + "Z": self.spki})
            self.assertIsNone(found, change)

    def test_a_signature_from_a_key_that_is_not_enrolled_is_refused(self):
        stranger = self.ec.generate_private_key(self.ec.SECP256R1())
        self.assertEqual(self.agent.check_control(self.control(signer=stranger), self.trusted)[1], "bad signature")
        self.assertEqual(self.agent.check_control(self.control(device="other-device-1"), self.trusted)[1], "not enrolled")
        self.assertEqual(self.agent.check_control(self.control(), {})[1], "not enrolled")

    def test_old_and_future_signatures_are_refused(self):
        now = time.time()
        self.assertEqual(self.agent.check_control(self.control(now=now - 11), self.trusted, now)[1], "stale")
        self.assertEqual(self.agent.check_control(self.control(now=now + 11), self.trusted, now)[1], "stale")
        self.assertEqual(self.agent.check_control(self.control(now=now - 5), self.trusted, now)[1], "ok")

    def test_the_allowed_fields_are_strict(self):
        for action, fields in (
                ("click", {"x": 1001, "y": 5}), ("click", {"x": -1, "y": 5}), ("click", {"x": 5.0, "y": 5}),
                ("click", {"x": True, "y": 5}), ("click", {"x": "5", "y": 5}), ("click", {"x": 5}),
                ("key", {"key": "ctrl+alt+delete"}), ("key", {"key": "F4"}), ("key", {"key": ""}),
                ("text", {"hex": ""}), ("text", {"hex": "zz"}), ("text", {"hex": "41" * 300}),
                ("text", {"hex": "0a"}), ("text", {"hex": "1b5b41"}), ("text", {"hex": "7f"}), ("text", {"hex": "ff"}),
                ("text", {"hex": "41" * 65})):
            request = self.control(action, **fields)  # signed correctly: the FIELDS are what is wrong
            self.assertIsNone(self.agent.check_control(request, self.trusted)[0], (action, fields))
        request = self.control("click")
        request["extra"] = "x"
        self.assertEqual(self.agent.check_control(request, self.trusted)[1], "bad fields")  # unknown fields refused
        for action in ("shell", "unlock", "switch", "type", "", None):
            request = {**self.control("click"), "action": action}
            self.assertIsNone(self.agent.check_control(request, self.trusted)[0], action)

    def test_malformed_requests_are_refused_without_a_crash(self):
        for bad in (None, [], "x", 5, {}, {"device": 1}, {**self.control(), "sig": 5}, {**self.control(), "sig": "!!!"},
                    {**self.control(), "time": "now"}, {**self.control(), "nonce": "short"}, {**self.control(), "device": "a b c d e f g h"}):
            self.assertIsNone(self.agent.check_control(bad, self.trusted)[0], bad)

    def test_text_that_is_long_but_valid_unicode_is_allowed_up_to_the_cap(self):
        ok = self.control("text", hex=("é" * 64).encode().hex())
        self.assertIsNotNone(self.agent.check_control(ok, self.trusted)[0])
        self.assertIsNone(self.agent.check_control(self.control("text", hex=("é" * 65).encode().hex()), self.trusted)[0])

    # ------------------------------------------------------------------ the enrolment list
    def test_the_trust_list_reads_good_entries_and_ignores_bad_ones(self):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "phones.json")
            path.write_text(json.dumps({"phones": [
                {"id": self.device, "public_key": base64.b64encode(self.spki).decode(), "label": "mine"},
                {"id": "bad key one", "public_key": base64.b64encode(self.spki).decode()},
                {"id": "AAAA-BBBB-CCCC-DDDD-EEEE", "public_key": base64.b64encode(self.spki).decode()},  # an id that is not the key's own
                {"id": "dev-notakey1", "public_key": "!!!"},
                {"id": "dev-shortkey", "public_key": base64.b64encode(b"short").decode()},
                {"id": "dev-wrongcurve", "public_key": base64.b64encode(
                    self.ec.generate_private_key(self.ec.SECP384R1()).public_key().public_bytes(
                        self.serialization.Encoding.DER, self.serialization.PublicFormat.SubjectPublicKeyInfo)).decode()},
            ]}), encoding="utf-8")
            self.assertEqual(self.agent.trusted_phones(path), {self.device: self.spki})
            path.write_text("not json")
            self.assertEqual(self.agent.trusted_phones(path), {})
            self.assertEqual(self.agent.trusted_phones(Path(folder, "missing.json")), {})

    def test_stage2_an_id_that_is_not_the_keys_fingerprint_is_never_trusted(self):
        import tempfile

        other = self.ec.generate_private_key(self.ec.SECP256R1()).public_key().public_bytes(
            self.serialization.Encoding.DER, self.serialization.PublicFormat.SubjectPublicKeyInfo)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "phones.json")
            path.write_text(json.dumps({"phones": [
                # a made-up id on a real key, and one phone's id on another phone's key: both refused
                {"id": "SOME-MADE-UP-ID-1234", "public_key": base64.b64encode(self.spki).decode()},
                {"id": self.device, "public_key": base64.b64encode(other).decode()},
            ]}), encoding="utf-8")
            self.assertEqual(self.agent.trusted_phones(path), {})
            path.write_text(json.dumps({"phones": [{"id": self.device.lower(), "public_key": base64.b64encode(self.spki).decode()}]}),
                            encoding="utf-8")
            self.assertEqual(list(self.agent.trusted_phones(path)), [self.device])  # case does not matter, the stored id is canonical

    def test_stage2_a_good_entry_survives_next_to_a_bad_one_of_every_kind(self):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "phones.json")
            path.write_text(json.dumps({"phones": [None, 5, "x", [], {"id": 1}, {"public_key": 2},
                                                   {"id": self.device, "public_key": base64.b64encode(self.spki).decode()}]}),
                            encoding="utf-8")
            self.assertEqual(self.agent.trusted_phones(path), {self.device: self.spki})
            path.write_text(json.dumps({"phones": "not a list"}), encoding="utf-8")
            self.assertEqual(self.agent.trusted_phones(path), {})

    # ------------------------------------------------------------------ handle_input: nothing runs without a verified signature
    def test_nothing_is_performed_for_a_request_that_does_not_verify(self):
        runner = mock.Mock()
        for bad in (self.control(device="other-device-1"), {**self.control(), "x": 7}, None, {}):
            self.assertEqual(self.agent.handle_input(bad, trusted=self.trusted, runner=runner), {"ok": False, "detail": "not authorised"})
        runner.assert_not_called()

    def test_a_verified_request_is_performed_with_exactly_its_fields(self):
        runner = mock.Mock(return_value={"ok": True, "detail": "clicked"})
        result = self.agent.handle_input(self.control("click"), trusted=self.trusted, runner=runner)
        self.assertEqual(result, {"ok": True, "detail": "clicked"})
        runner.assert_called_once_with("click", {"x": 500, "y": 400})

    def test_typed_text_never_reaches_the_log(self):
        secret = "S3cretPIN-9"
        runner = mock.Mock(return_value={"ok": True, "detail": "typed 11 characters"})
        with mock.patch.object(self.agent, "log") as log:
            self.agent.handle_input(self.control("text", hex=secret.encode().hex()), trusted=self.trusted, runner=runner)
            self.agent.handle_input({**self.control("text", hex=secret.encode().hex()), "sig": "AAAA"}, trusted=self.trusted, runner=runner)
        logged = " ".join(str(call.args[0]) for call in log.call_args_list)
        self.assertNotIn(secret, logged)
        self.assertNotIn(secret.encode().hex(), logged)
        self.assertIn("input text", logged)

    def test_events_are_limited_to_ten_a_second(self):
        runner = mock.Mock(return_value={"ok": True, "detail": "clicked"})
        with mock.patch.object(self.agent, "CONTROL_GAP", 0.1):
            self.agent._control_last[0] = 0.0
            started = time.time()
            for _ in range(4):
                self.agent.handle_input(self.control("click"), trusted=self.trusted, runner=runner)
            self.assertGreaterEqual(time.time() - started, 0.29)

    # ------------------------------------------------------------------ the child: the lock state is re-checked before every event
    def child(self, action, payload, locked, injected, **extra):
        state = {"locked": list(locked)}

        def lockapp():
            return state["locked"].pop(0) if len(state["locked"]) > 1 else state["locked"][0]

        return self.agent.do_input("unused", action, json.dumps(payload, sort_keys=True).encode().hex(), follow=lambda: True,
                                   desktop_name=lambda: "Default", lockapp=lockapp,
                                   inject=lambda *args: injected.append(args[0] if len(args) == 1 else args), **extra)

    def test_nothing_is_injected_on_the_normal_desktop(self):
        injected = []
        result = self.child("click", {"x": 500, "y": 400}, [False], injected)
        self.assertEqual((result["ok"], result["reason"]), (False, "not_locked"))
        self.assertEqual(injected, [])

    def test_a_click_and_a_key_are_injected_on_the_lock_screen(self):
        injected = []
        self.assertTrue(self.child("click", {"x": 500, "y": 400}, [True], injected)["ok"])
        self.assertTrue(self.child("key", {"key": "enter"}, [True], injected)["ok"])
        self.assertEqual(len(injected), 2)

    def test_typing_stops_when_the_pc_gets_unlocked_midway(self):
        injected = []
        text = "0123456789ABCDEF"
        result = self.child("text", {"hex": text.encode().hex()}, [True, True, True, False], injected)
        self.assertFalse(result["ok"])
        self.assertEqual(injected, list(text[:3]))  # one lock check per character
        self.assertNotIn(text, json.dumps(result))

    def test_the_whole_text_is_typed_while_the_pc_stays_locked_and_the_result_has_no_text(self):
        injected = []
        result = self.child("text", {"hex": "S3cretPIN".encode().hex()}, [True], injected)
        self.assertEqual(("".join(injected), result), ("S3cretPIN", {"ok": True, "detail": "typed"}))
        self.assertNotIn("S3cret", json.dumps(result))

    def test_the_child_checks_the_fields_again(self):
        injected = []
        for action, payload in (("click", {"x": 5000, "y": 1}), ("key", {"key": "win"}), ("text", {"hex": "07"}), ("shell", {})):
            result = self.agent.do_input("unused", action, json.dumps(payload).encode().hex(), follow=lambda: True,
                                         desktop_name=lambda: "Winlogon", lockapp=lambda: True,
                                         inject=lambda *args: injected.append(args))
            self.assertEqual(result, {"ok": False, "detail": "bad input"}, (action, payload))
        self.assertEqual(injected, [])

    # ------------------------------------------------------------------ fixes from the independent review
    def test_review_the_typer_does_not_crash_on_digit_lookalikes(self):
        """'²'.isdigit() is True but int('²') raises: the old code crashed with the character in the message."""
        fake = mock.Mock()
        with mock.patch.object(self.agent, "user32", fake), mock.patch.object(self.agent, "time", mock.Mock()):
            for char in "²³①٣ab9":
                self.agent._type_char(char)  # must not raise
        self.assertGreater(fake.SendInput.call_count, 0)

    def test_review_an_exception_never_puts_typed_text_in_the_result(self):
        import os
        import tempfile

        secret = "S3cretPIN-9"
        with tempfile.TemporaryDirectory() as folder:
            result_file = Path(folder, "r.json")
            payload = {"hex": secret.encode().hex()}
            os.environ["JARVIS_INPUT_ACTION"], os.environ["JARVIS_INPUT_HEX"] = "text", json.dumps(payload).encode().hex()
            boom = mock.Mock(side_effect=ValueError(f"invalid literal {secret}"))
            with mock.patch.object(self.agent, "do_input", boom):
                self.agent.input_child_main(str(result_file))
            written = result_file.read_text()
            self.assertEqual(json.loads(written), {"ok": False, "detail": "input failed"})
            self.assertNotIn(secret, written)
            self.assertNotIn("JARVIS_INPUT_HEX", os.environ)  # taken out of the environment at once

    def test_review_a_failing_runner_gives_a_fixed_answer_and_no_text(self):
        secret = "S3cretPIN-9"
        runner = mock.Mock(side_effect=OSError(f"boom {secret}"))
        result = self.agent.handle_input(self.control("text", hex=secret.encode().hex()), trusted=self.trusted, runner=runner)
        self.assertEqual(result, {"ok": False, "detail": "input failed"})
        logged = " ".join(str(call.args[0]) for call in self.agent.log.call_args_list)
        self.assertNotIn(secret, logged)
        self.assertNotIn(secret.encode().hex(), logged)

    def test_review_nothing_typed_is_on_the_command_line(self):
        secret_hex = b"S3cretPIN-9".hex()
        payload = {"hex": secret_hex}
        command = self.agent.input_command(r"C:\ProgramData\JarvisUnlock\python\pythonw.exe", r"C:\ProgramData\JarvisUnlock\unlock_agent.py",
                                           r"C:\ProgramData\JarvisUnlock\results\input-1.json")
        self.assertNotIn(secret_hex, command)
        self.assertNotIn("S3cret", command)
        self.assertTrue(command.endswith('input "C:\\ProgramData\\JarvisUnlock\\results\\input-1.json"'))
        block = self.agent.input_environment("text", payload).decode("utf-16-le")
        self.assertTrue(block.endswith("\0\0"))
        entries = block.rstrip("\0").split("\0")
        self.assertIn("JARVIS_INPUT_ACTION=text", entries)
        self.assertTrue(any(e.startswith("JARVIS_INPUT_HEX=") for e in entries))
        names = [e.split("=", 1)[0].upper() for e in entries]
        self.assertEqual(names, sorted(names))

    def test_review_the_lock_is_checked_before_every_character(self):
        checks, injected = [], []

        def lockapp():
            checks.append(1)
            return len(checks) <= 3  # locked for the first three checks, then the PC is unlocked

        payload_hex = json.dumps({"hex": b"abcdefgh".hex()}).encode().hex()
        result = self.agent.do_input("unused", "text", payload_hex, follow=lambda: True, desktop_name=lambda: "Default",
                                     lockapp=lockapp, inject=lambda c: injected.append(c))
        self.assertEqual(injected, ["a", "b", "c"])  # not 8: one check per character
        self.assertFalse(result["ok"])
        self.assertIn("stopped", result["detail"])
        self.assertNotRegex(result["detail"], r"\d")

    def test_review_the_desktop_is_followed_again_before_each_event(self):
        follows = []
        self.agent.do_input("unused", "text", json.dumps({"hex": b"abc".hex()}).encode().hex(),
                            follow=lambda: follows.append(1) or True, desktop_name=lambda: "Winlogon", lockapp=lambda: True,
                            inject=lambda c: None)
        self.assertEqual(len(follows), 1 + 3)  # once at the start, then once per character

    def test_review_a_failure_to_follow_the_desktop_stops_everything(self):
        injected = []
        result = self.agent.do_input("unused", "click", json.dumps({"x": 1, "y": 1}).encode().hex(), follow=lambda: False,
                                     desktop_name=lambda: "Winlogon", lockapp=lambda: True, inject=lambda *a: injected.append(a))
        self.assertFalse(result["ok"])
        self.assertEqual(injected, [])

    def test_review_input_is_served_after_unlock_and_switch_like_shot(self):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            for index, action in enumerate(["input", "input", "shot", "unlock", "input", "switch"]):
                Path(folder, f"{index:02d}.json").write_text(json.dumps({"action": action, "n": index}))
            with mock.patch.object(self.agent, "REQUESTS", Path(folder)):
                order = [(r["action"], r["n"]) for r in self.agent.pending_requests()]
        self.assertEqual([a for a, _ in order[:2]], ["unlock", "switch"])
        self.assertEqual(sorted(a for a, _ in order[2:]), ["input", "input", "input", "shot"])

    def test_review_junk_requests_neither_sleep_nor_flood_the_log(self):
        with mock.patch.object(self.agent, "CONTROL_GAP", 0.5):
            self.agent._refused[0], self.agent._refused[1] = 0, 0.0
            started = time.time()
            for _ in range(20):
                self.agent.handle_input({"device": "nobody-here1", "nonce": "n" * 16, "time": int(time.time()), "action": "click",
                                         "sig": "AAAA", "x": 1, "y": 1}, trusted=self.trusted)
            self.assertLess(time.time() - started, 0.4)  # twenty refusals did not wait 0.5 s each
            self.assertEqual(self.agent.log.call_count, 1)  # one note, not twenty

    def test_review_characters_above_the_basic_plane_are_refused(self):
        self.assertIsNone(self.agent.check_control(self.control("text", hex="\U00010041".encode().hex()), self.trusted)[0])
        self.assertIsNone(self.agent.check_control(self.control("text", hex="\U0001F600".encode().hex()), self.trusted)[0])
        self.assertIsNotNone(self.agent.check_control(self.control("text", hex="\u20ac".encode().hex()), self.trusted)[0])

    def test_review_ids_and_nonces_with_a_trailing_newline_are_refused(self):
        self.assertEqual(self.agent.check_control(self.control(device=self.device + "\n"), self.trusted)[1], "malformed")
        request = self.control()
        request["nonce"] = request["nonce"] + "\n"
        self.assertEqual(self.agent.check_control(request, self.trusted)[1], "malformed")

    def test_review_an_absurd_time_is_refused_without_an_exception(self):
        for stamp in (10 ** 400, 10 ** 12, -5, 0):
            request = {**self.control(), "time": stamp}
            self.assertEqual(self.agent.check_control(request, self.trusted)[1], "malformed", stamp)

    def test_review_a_held_signed_tap_is_good_for_ten_seconds_only(self):
        self.assertEqual(self.agent.CONTROL_WINDOW, 10)
        now = time.time()
        self.assertEqual(self.agent.check_control(self.control(now=now - 11), self.trusted, now)[1], "stale")
        self.assertEqual(self.agent.check_control(self.control(now=now - 9), self.trusted, now)[1], "ok")


if __name__ == "__main__":
    unittest.main()
