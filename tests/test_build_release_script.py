"""scripts/build-release.ps1 is never run here (it builds and may sign). These checks only read it: it parses, and the
release tools are wired in the right order with exit-code checks and no signing step added."""
import os
import shutil
import subprocess
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build-release.ps1"
PRIVACY = "scripts\\check_release_privacy.py'"
SCAN = "scripts\\release_privacy_scan.py'"
SUMS_CREATE = "scripts\\make_checksums.py') create"
SUMS_VERIFY = "scripts\\make_checksums.py') verify"


class BuildReleaseScriptTest(unittest.TestCase):
    def setUp(self):
        self.text = SCRIPT.read_text(encoding="utf-8")

    def test_tools_run_in_order_and_are_checked_by_exit_code(self):
        order = [PRIVACY, SCAN, SUMS_CREATE, SUMS_VERIFY]
        positions = [self.text.index(item) for item in order]
        self.assertEqual(positions, sorted(positions))
        for tool in order:
            lines = self.text[self.text.index(tool):].split("\n")
            self.assertIn("$LASTEXITCODE -ne 0", lines[1], tool)

    def test_scan_covers_the_same_outputs_as_the_personal_values_check(self):
        self.assertIn(SCAN + ") @outputs", self.text)
        self.assertIn(PRIVACY + ") @outputs", self.text)

    def test_outputs_are_read_from_the_folder_gradle_builds_into(self):
        # android/build.gradle.kts honours JARVIS_ANDROID_BUILD_DIR; the script must look for the APK there too.
        self.assertIn("JARVIS_ANDROID_BUILD_DIR", self.text)
        self.assertLess(self.text.index("JARVIS_ANDROID_BUILD_DIR"), self.text.index(r"'app\outputs'"))

    def test_the_version_is_checked_before_anything_is_built(self):
        check = self.text.index("jarvis_core\\version.py")
        self.assertIn("$LASTEXITCODE -ne 0", self.text[check:].split("\n")[1])
        self.assertLess(check, self.text.index("cargo build"))
        self.assertLess(self.text.index("The Android build can't carry"), self.text.index("cargo build"))

    def test_unsigned_switch_skips_the_key_lookup(self):
        # A dry run must never read the owner's key: the lookup sits inside "if (-not $Unsigned)".
        self.assertIn("[switch]$Unsigned", self.text)
        lookup = self.text.index("android_signing.py')")
        self.assertIn("if (-not $Unsigned) {", self.text[lookup - 200:lookup])

    def test_no_signing_or_publishing_step_was_added(self):
        for word in ("signtool", "Set-AuthenticodeSignature", "gh release", "git push"):
            self.assertNotIn(word, self.text)

    @unittest.skipUnless(shutil.which("powershell"), "Windows PowerShell not available")
    def test_script_parses(self):
        command = (
            "$e=$null;$t=$null;"
            "[System.Management.Automation.Language.Parser]::ParseFile($env:JARVIS_PS_FILE,[ref]$t,[ref]$e)|Out-Null;"
            "exit $e.Count"
        )
        result = subprocess.run(["powershell", "-NoProfile", "-Command", command],
                                env={**os.environ, "JARVIS_PS_FILE": str(SCRIPT)},
                                capture_output=True, text=True, timeout=60,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
