"""The diagnostics bundle never carries secrets (Jarvis 2.0 8.4: jarvis_core/diagnostics.py)."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import diagnostics, state, storage  # noqa: E402


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for patch in (mock.patch.object(state, "ROOT", root), mock.patch.object(state, "SETTINGS", root / "s.json"),
                      mock.patch.object(state, "AUDIT", root / "audit.jsonl"),
                      mock.patch.object(diagnostics, "health", return_value={"server_status": {"status": 200}}),
                      mock.patch.object(diagnostics, "versions", return_value={"python": "3.11"})):
            patch.start()
            self.addCleanup(patch.stop)
        storage._ready.clear()
        self.root = root

    def test_no_pin_key_email_user_name_or_typed_text_in_the_bundle(self):
        state.save_settings({"call_pin": "482916", "mode": "advanced"})
        user = os.environ.get("USERNAME") or __import__("getpass").getuser()  # USERNAME is a Windows variable
        # An old audit line from before redaction (v2 2.5) with a command and a key in it.
        with state.AUDIT.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"time": "2026-11-20T10:00:00+05:30", "kind": "approval", "outcome": "allowed",
                                     "details": json.dumps({"tool": "run_shell", "args": {"command": "set KEY=hunter2"}})})
                         + "\n")
        (self.root / "voice-call.log").write_text(
            f"started for {user} at C:\\Users\\{user}\\x\nkey sk-ant-api03-abcdefghijklmnop1234 used\n"
            "login from owner@example.com\nAuthorization: Bearer abcdefghijklmnopqrstuvwxyz123456\n", encoding="utf-8")
        path = diagnostics.build(self.root / "out")
        with zipfile.ZipFile(path) as bundle:
            names = bundle.namelist()
            text = "\n".join(bundle.read(name).decode("utf-8") for name in names)
        for leak in ("482916", "hunter2", "sk-ant-api03", "owner@example.com", "abcdefghijklmnopqrstuvwxyz123456"):
            self.assertNotIn(leak, text, leak)
        if len(user) >= 3:
            self.assertNotIn(user, text)
        with zipfile.ZipFile(path) as bundle:
            settings = json.loads(bundle.read("settings.json"))
        self.assertIn(settings["call_pin"], ("<set>", "<redacted>"))  # never the PIN itself
        self.assertEqual(settings["mode"], "advanced")       # useful settings stay readable
        self.assertIn("logs/voice-call.log", names)
        self.assertNotIn("conversation", " ".join(names))


class PrivacyGuardTests(unittest.TestCase):
    def test_openjarvis_analytics_never_starts(self):
        # License audit 2026-11-27: OpenJarvis ships a PostHog client (on by default) that starts only inside its own
        # web server. Jarvis must never load that server or the analytics SDK while handling a request.
        import subprocess

        code = "\n".join([
            "import sys; sys.path.insert(0, '.')",
            "import assistant",
            "from jarvis_core import runtime",
            "runtime.build('what is the weather', runtime.MODELS[0], 'json')",
            "prefixes = ('posthog', 'openjarvis.server', 'openjarvis.analytics')",
            "print([name for name in sys.modules if name.startswith(prefixes)])",
        ])
        result = subprocess.run([sys.executable, "-c", code], cwd=str(PROJECT), capture_output=True, text=True,
                                timeout=120)
        self.assertEqual(result.stdout.strip().splitlines()[-1], "[]", result.stderr[-800:])


if __name__ == "__main__":
    unittest.main()
