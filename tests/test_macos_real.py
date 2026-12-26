"""The commands of jarvis_core/macos_system.py on a real Mac. Skipped everywhere else, and never run so far. Standard library
only. Run it by hand on a Mac with:  python3.11 -m unittest -v tests.test_macos_real
It overwrites the clipboard, shows one notification and moves one file it made itself to the Trash."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jarvis_core import macos_system


@unittest.skipUnless(sys.platform == "darwin", "needs a real Mac")
class RealMac(unittest.TestCase):
    def test_clipboard_there_and_back(self):
        text = "caf\u00e9 \u0ba4\u0bae\u0bbf\u0bb4\u0bcd \"quotes\" $(x)\nsecond line"
        macos_system.clipboard_write(text)
        self.assertEqual(macos_system.clipboard_read(), {"text": text})

    def test_macos_accepts_a_notification_with_awkward_text(self):
        self.assertTrue(macos_system.notify("Iris test", 'quotes " \\ and $(x)'))

    def test_apps_are_found(self):
        self.assertIn("Safari", [app["Name"] for app in macos_system.installed_apps()])

    def test_volume_script_is_understood(self):
        # Compiled, not run: the volume of the machine is left alone.
        for source in (*macos_system._VOLUME.values(), macos_system.NOTIFY):
            with tempfile.TemporaryDirectory() as temp:
                result = subprocess.run(["/usr/bin/osacompile", "-o", f"{temp}/x.scpt", "-"], input=source.encode(), capture_output=True,
                                        timeout=30, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_trash(self):
        if not os.path.isfile(macos_system.TRASH):
            self.skipTest("this macOS has no trash command")
        folder = Path(tempfile.mkdtemp(dir=Path.home()))
        target = folder / "iris-test.txt"
        target.write_text("x", encoding="utf-8")
        macos_system.move_to_trash(target)
        self.assertFalse(target.exists())
        folder.rmdir()

    def test_caffeinate_is_there(self):
        self.assertTrue(os.access("/usr/bin/caffeinate", os.X_OK))


if __name__ == "__main__":
    unittest.main()
