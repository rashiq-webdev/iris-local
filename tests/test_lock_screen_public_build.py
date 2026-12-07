"""The privileged lock-screen helper is not part of a public build (phase 6 closure, task 4).

What is private: unlock_agent.py (the SYSTEM helper that stores a Windows PIN and types it on the sign-in screen) and the
scripts that install or enrol it. What may ship: the client side (jarvis_core/unlock.py, secure_screen.py, the Android
LockControl files), which does nothing without the helper. Settings and grants for it are off by default."""
import fnmatch
import importlib
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import app_devices, secure_screen, state, unlock
from scripts import export_public_repo, stage_payload

ROOT = Path(__file__).resolve().parent.parent
HELPER_FILES = ["unlock_agent.py", "scripts/setup-unlock.ps1", "scripts/setup-boot-start.ps1", "scripts/secure_desktop_probe.py",
                "scripts/run-secure-desktop-probe.ps1", "scripts/trust-phone.ps1"]


def tracked():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    return [line for line in out.splitlines() if line]


class PublicExportLeavesTheHelperOut(unittest.TestCase):
    def test_the_export_list_names_every_helper_file(self):
        for path in HELPER_FILES:
            self.assertTrue(any(fnmatch.fnmatchcase(path, pattern) for pattern in export_public_repo.PRIVATE), path)

    def test_the_real_export_has_none_of_them_under_any_folder(self):
        names = {Path(path).name for path in export_public_repo.public_files()}
        for path in HELPER_FILES:
            self.assertNotIn(Path(path).name, names, path)
        self.assertEqual([], [path for path in export_public_repo.public_files() if path.startswith("backup/")])

    def test_the_installed_payload_refuses_them_too(self):
        for path in HELPER_FILES:
            self.assertTrue(any(fnmatch.fnmatchcase(path, pattern) for pattern in stage_payload.FORBIDDEN), path)
        for path in ("unlock_agent.py", "scripts/setup-unlock.ps1", "scripts/setup-boot-start.ps1"):
            self.assertTrue(any(fnmatch.fnmatchcase(path, pattern) for pattern in stage_payload.EXCLUDE), path)

    def test_no_shipped_source_imports_the_helper(self):
        importers = []
        for path in export_public_repo.public_files():
            if not path.endswith(".py") or path.startswith("tests/"):
                continue
            text = (ROOT / path).read_text(encoding="utf-8", errors="replace")
            if re.search(r"^\s*(import unlock_agent|from unlock_agent|from \.+ import .*unlock_agent|importlib.*unlock_agent)", text, re.M):
                importers.append(path)
        self.assertEqual([], importers)

    def test_every_test_that_imports_the_helper_skips_when_it_is_absent(self):
        bad = []
        for path in export_public_repo.public_files():
            if not path.startswith("tests/") or not path.endswith(".py"):
                continue
            text = (ROOT / path).read_text(encoding="utf-8", errors="replace")
            if re.search(r"^\s+import unlock_agent", text, re.M) and "skip" not in text.lower():
                bad.append(path)
        self.assertEqual([], bad, "a test imports the private helper without a skip: the public export would fail")

    def test_the_install_script_refuses_a_source_that_holds_the_helper(self):
        text = (ROOT / "scripts" / "install.ps1").read_text(encoding="utf-8")
        self.assertIn("unlock_agent.py", text)
        self.assertIn("throw", text.split("unlock_agent.py", 1)[1][:200])


class DisabledByDefault(unittest.TestCase):
    def test_the_settings_are_off(self):
        self.assertIs(state.DEFAULTS["secure_screen_view"], False)
        self.assertIs(state.DEFAULTS["secure_screen_control"], False)

    def test_secure_screen_grants_are_not_default_grants(self):
        for grant in ("screen.secure", "screen.secure.control"):
            self.assertNotIn(grant, app_devices.DEFAULT_GRANTS)

    def test_without_the_helper_folder_nothing_is_available_and_requests_are_refused(self):
        with tempfile.TemporaryDirectory() as empty:
            home = Path(empty) / "JarvisUnlock"  # does not exist: what a public install has
            self.assertFalse(secure_screen.available(home))
            with mock.patch.object(unlock, "HOME", home), mock.patch.object(secure_screen, "HOME", home):
                self.assertFalse(unlock.available())
                self.assertFalse(secure_screen.available())
                for reply in (unlock.request_unlock(timeout=0.1), secure_screen.request_input({"action": "click"}, timeout=0.1)):
                    self.assertFalse(reply["ok"])

    def test_typing_on_the_lock_screen_stays_off_in_the_shipped_client(self):
        self.assertIs(secure_screen.TEXT_ENABLED, False)

    def test_the_helper_is_never_started_or_installed_by_shipped_code(self):
        # No shipped script/module launches the helper: only the private setup script installs it.
        offenders = []
        for path in export_public_repo.public_files():
            if path.startswith(("tests/", "docs/", "android/", "desktop/")) or not path.endswith((".py", ".ps1")):
                continue
            text = (ROOT / path).read_text(encoding="utf-8", errors="replace")
            if re.search(r"(Start-Process|subprocess\.\w+|schtasks|sc\.exe)[^\n]*unlock_agent", text):
                offenders.append(path)
        self.assertEqual([], offenders)


if __name__ == "__main__":
    unittest.main()
