"""scripts/trust-phone.ps1: the admin step that enrols a phone for lock-screen control. Its functions are run (not elevated) in
PowerShell, and checked against Python: the fingerprint must equal the one Jarvis shows, and the list it writes must be read
correctly by the SYSTEM helper's own parser."""
import base64
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "trust-phone.ps1"
sys.path.insert(0, str(ROOT))

windows = sys.platform == "win32" and SCRIPT.exists()  # the script is in the owner's private build only


def ps(command):
    """Run PowerShell with the script dot-sourced (functions only, no elevation, nothing changed on the machine)."""
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", f". '{SCRIPT}'; {command}"],
                          capture_output=True, text=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return done.returncode, done.stdout.strip(), done.stderr.strip()


def new_key():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    return ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


@unittest.skipUnless(windows, "PowerShell script for Windows, owner's private build only")
class TrustPhoneScript(unittest.TestCase):
    def test_the_script_parses(self):
        code, out, err = ps("'ok'")
        self.assertEqual((code, out), (0, "ok"), err)

    def test_the_fingerprint_is_the_one_jarvis_shows(self):
        from jarvis_core import connect_identity

        for _ in range(5):
            spki = new_key()
            code, out, err = ps(f"Get-Fingerprint ([Convert]::FromBase64String('{base64.b64encode(spki).decode()}'))")
            self.assertEqual(out, connect_identity.fingerprint(base64.b64encode(spki).decode()), err)

    def test_only_a_p256_key_passes_the_check(self):
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        good = new_key()
        p384 = ec.generate_private_key(ec.SECP384R1()).public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        for key, expected in ((good, "True"), (p384, "False"), (good[:-1], "False"), (b"\x00" * 91, "False"), (b"", "False")):
            b64 = base64.b64encode(key).decode()
            code, out, err = ps(f"Test-P256Spki ([Convert]::FromBase64String('{b64}'))")
            self.assertEqual(out, expected, (len(key), err))

    def test_normalising_ignores_dashes_case_and_spaces(self):
        code, out, err = ps("ConvertTo-Normal '3f2a-91c0 aaaa-BBBB-cccc'")
        self.assertEqual(out, "3F2A91C0AAAABBBBCCCC", err)

    def test_the_paired_phone_list_keeps_valid_keys_and_drops_the_rest(self):
        good, other = new_key(), new_key()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "app-devices.json")
            path.write_text(json.dumps([
                {"id": "a1", "name": "Pixel", "public_key": base64.b64encode(good).decode()},
                {"id": "a2", "name": "no key"},
                {"id": "a3", "name": "junk key", "public_key": "!!!"},
                {"id": "a4", "name": "short key", "public_key": base64.b64encode(b"short").decode()},
                {"id": "a5", "name": "Tablet", "public_key": base64.b64encode(other).decode()},
            ]), encoding="utf-8")
            code, out, err = ps(f"(Get-PairedPhones '{path}') | ForEach-Object {{ $_.name + '|' + $_.fingerprint }}")
        names = [line.split("|")[0] for line in out.splitlines()]
        self.assertEqual(names, ["Pixel", "Tablet"], err)

    @unittest.skipUnless(importlib.util.find_spec("unlock_agent"), "the unlock helper is in the owner's private build only")
    def test_the_list_powershell_writes_is_read_by_the_helpers_own_parser(self):
        import unlock_agent

        keys = [new_key(), new_key()]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "phones.json")
            for index, spki in enumerate(keys):
                b64 = base64.b64encode(spki).decode()
                # Enrol one at a time, as the script does: read, add, write.
                command = (f"$f = (Get-Fingerprint ([Convert]::FromBase64String('{b64}'))); "
                           f"$list = @(Read-PhoneList '{path}'); "
                           f"$list += [pscustomobject][ordered]@{{ id = $f; public_key = '{b64}'; label = 'phone {index}'; enrolled = '2026-12-05T18:00:00' }}; "
                           f"Write-PhoneList '{path}' $list")
                code, out, err = ps(command)
                self.assertEqual(code, 0, err)
            trusted = unlock_agent.trusted_phones(path)
            self.assertEqual(set(trusted.values()), set(keys))
            for ident, spki in trusted.items():
                self.assertEqual(ident, unlock_agent.fingerprint_of(spki))  # the id PowerShell wrote is the key's own fingerprint

    @unittest.skipUnless(importlib.util.find_spec("unlock_agent"), "the unlock helper is in the owner's private build only")
    def test_a_single_enrolled_phone_is_still_a_list_not_a_bare_object(self):
        import unlock_agent

        spki = new_key()
        b64 = base64.b64encode(spki).decode()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "phones.json")
            code, out, err = ps(f"$f = (Get-Fingerprint ([Convert]::FromBase64String('{b64}'))); "
                                f"Write-PhoneList '{path}' @([pscustomobject]@{{ id = $f; public_key = '{b64}'; label = 'one' }})")
            self.assertEqual(code, 0, err)
            self.assertIsInstance(json.loads(path.read_text(encoding="utf-8"))["phones"], list)
            self.assertEqual(list(unlock_agent.trusted_phones(path).values()), [spki])

    def test_an_empty_or_broken_list_reads_as_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            missing, broken = Path(folder, "none.json"), Path(folder, "broken.json")
            broken.write_text("{not json", encoding="utf-8")
            for path in (missing, broken):
                code, out, err = ps(f"@(Read-PhoneList '{path}').Count")
                self.assertEqual(out, "0", err)


def trust(folder, answers, *flags, name="Pixel", extra=None, pub=None):
    """Run Invoke-Trust for real (not elevated, nothing outside `folder` touched) with canned answers. Returns (stdout, phones list)."""
    import os

    folder = Path(folder)
    spki = new_key() if extra is None else extra
    b64 = base64.b64encode(spki).decode()
    devices = folder / "app-devices.json"
    devices.write_text(json.dumps([{"id": "d1", "name": name, "model": "Test\u001b[2Jphone", "public_key": b64}]), encoding="utf-8")
    home = folder / "JarvisUnlock"
    home.mkdir(exist_ok=True)
    if pub:
        (home / "enc.pub").write_text(pub, encoding="utf-8")
    quoted = ",".join("'" + a.replace("'", "''") + "'" for a in answers)
    command = (f". '{SCRIPT}' -SkipElevation -Folder '{home}' -DevicesFile '{devices}' -Answers {quoted} {' '.join(flags)}; Invoke-Trust")
    env = {**os.environ, "PUBLIC": str(folder)}
    done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bash".replace("Bash", "Bypass"), "-Command", command],
                          capture_output=True, text=True, timeout=90, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    phones = home / "phones.json"
    listed = json.loads(phones.read_text(encoding="utf-8"))["phones"] if phones.exists() else []
    return done.stdout + done.stderr, listed, b64


@unittest.skipUnless(windows, "PowerShell script for Windows, owner's private build only")
class TrustPhoneFlow(unittest.TestCase):
    def fingerprint_of(self, b64):
        from jarvis_core import connect_identity

        return connect_identity.fingerprint(b64)

    def test_the_right_fingerprint_and_a_yes_enrols_and_nothing_prints_the_fingerprint(self):
        spki = new_key()
        fp = self.fingerprint_of(base64.b64encode(spki).decode())
        with tempfile.TemporaryDirectory() as folder:
            out, listed, b64 = trust(folder, [fp.lower().replace("-", " "), "yes"], extra=spki)
        self.assertEqual([p["id"] for p in listed], [fp], out)
        self.assertNotIn(fp, out.replace("Type the fingerprint", ""))  # the script never shows it
        self.assertNotIn(fp.replace("-", ""), out)

    def test_a_wrong_or_short_fingerprint_enrols_nothing(self):
        spki = new_key()
        fp = self.fingerprint_of(base64.b64encode(spki).decode())
        for typed in ("0000-0000-0000-0000-0000", fp[:9], "", "-"):
            with tempfile.TemporaryDirectory() as folder:
                out, listed, _ = trust(folder, [typed, "yes"], extra=spki)
            self.assertEqual(listed, [], (typed, out))

    def test_anything_but_yes_enrols_nothing(self):
        spki = new_key()
        fp = self.fingerprint_of(base64.b64encode(spki).decode())
        for answer in ("no", "y", "YES!", ""):
            with tempfile.TemporaryDirectory() as folder:
                out, listed, _ = trust(folder, [fp, answer], extra=spki)
            self.assertEqual(listed, [], (answer, out))

    def test_a_device_name_cannot_carry_control_characters_or_be_long(self):
        spki = new_key()
        fp = self.fingerprint_of(base64.b64encode(spki).decode())
        with tempfile.TemporaryDirectory() as folder:
            out, listed, _ = trust(folder, [fp, "yes"], extra=spki, name="Pi\u001b[31mxel\r\nINJECTED " + "x" * 200)
        self.assertNotIn("\x1b", out)
        self.assertLessEqual(len(listed[0]["label"]), 40)
        self.assertNotIn("\n", listed[0]["label"])

    def test_remove_one_and_all(self):
        spki = new_key()
        fp = self.fingerprint_of(base64.b64encode(spki).decode())
        with tempfile.TemporaryDirectory() as folder:
            trust(folder, [fp, "yes"], extra=spki)
            out, listed, _ = trust(folder, ["9"], "-Remove", extra=spki)
            self.assertEqual(len(listed), 1, out)  # a bad number changes nothing
            out, listed, _ = trust(folder, ["1"], "-Remove", extra=spki)
            self.assertEqual(listed, [], out)

    def test_a_copy_outside_the_admin_folder_refuses_to_run_elevated_work(self):
        import os

        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder, "JarvisUnlock")
            home.mkdir()
            command = f". '{SCRIPT}' -Folder '{home}' -Answers 'x'; Invoke-Trust"
            done = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", command], capture_output=True,
                                  text=True, timeout=60, env={**os.environ, "PUBLIC": folder}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.assertIn("Run the copy in", done.stdout + done.stderr)
            self.assertFalse(Path(home, "phones.json").exists())

    def test_the_script_refuses_when_ordinary_users_could_write_the_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder, "JarvisUnlock")
            home.mkdir()
            subprocess.run(["icacls", str(home), "/grant", "*S-1-5-32-545:(OI)(CI)M"], capture_output=True, check=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            spki = new_key()
            fp = self.fingerprint_of(base64.b64encode(spki).decode())
            out, listed, _ = trust(folder, [fp, "yes"], extra=spki)
            self.assertEqual(listed, [], out)
            self.assertIn("can change", out)


@unittest.skipUnless(windows, "PowerShell script for Windows, owner's private build only")
class HelperKeyFingerprint(unittest.TestCase):
    PUB = "04" + "ab" * 64

    def expected(self):
        from jarvis_core import secure_screen

        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "enc.pub").write_text(self.PUB, encoding="utf-8")
            return secure_screen.text_key(Path(folder))["fingerprint"]

    def test_the_enrolment_window_prints_the_same_key_fingerprint_the_server_gives_the_phone(self):
        with tempfile.TemporaryDirectory() as folder:
            out, phones, _ = trust(folder, ["x"], pub=self.PUB)  # a wrong answer: nothing is enrolled, the key line was still shown
        self.assertIn(self.expected(), out)
        self.assertEqual(phones, [])

    def test_show_key_prints_it_and_enrols_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            out, phones, _ = trust(folder, ["x"], "-ShowKey", pub=self.PUB)
        self.assertIn(self.expected(), out)
        self.assertEqual(phones, [])

    def test_without_a_typing_key_it_says_how_to_get_one(self):
        with tempfile.TemporaryDirectory() as folder:
            out, _, _ = trust(folder, ["x"], "-ShowKey")
        self.assertIn("No typing key yet", out)

    def test_a_malformed_key_file_is_not_shown(self):
        with tempfile.TemporaryDirectory() as folder:
            out, _, _ = trust(folder, ["x"], "-ShowKey", pub="04" + "ab" * 63)
        self.assertIn("No typing key yet", out)


if __name__ == "__main__":
    unittest.main()