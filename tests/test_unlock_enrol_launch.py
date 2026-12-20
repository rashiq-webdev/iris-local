"""2026-12-19: enrolling a phone for lock-screen control is a button in Settings (and the phone's text points to it) instead of a
command typed in PowerShell. It must stay exactly as strict: this PC only, the admin-only copy of the script, never silent, and
the person still types the phone's fingerprint (the script asks for it; nothing here supplies one)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import permissions, state, unlock


class LaunchEnrolTests(unittest.TestCase):
    def test_without_the_installed_script_it_says_to_set_up_unlock_first(self):
        with tempfile.TemporaryDirectory() as folder:
            result = unlock.launch_enrol(home=Path(folder))
        self.assertFalse(result["ok"])
        self.assertIn("Set up unlock first", result["detail"])

    def test_it_runs_the_admin_only_copy_with_no_fingerprint_or_answer_supplied(self):
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "trust-phone.ps1"
            script.write_text("# test", encoding="utf-8")
            with mock.patch("subprocess.Popen") as popen, mock.patch.object(state, "audit") as audit:
                result = unlock.launch_enrol(home=Path(folder))
        self.assertTrue(result["ok"])
        arguments = popen.call_args[0][0]
        self.assertEqual(arguments[arguments.index("-File") + 1], str(script))
        self.assertNotIn("-Answers", arguments)        # the script asks the person; nothing is pre-answered
        self.assertNotIn("-SkipElevation", arguments)  # and it elevates itself, with Windows' prompt
        self.assertNotIn("-Remove", arguments)
        self.assertNotIn("-ShowKey", arguments)
        audit.assert_called_once_with("unlock", "enrol_started", {"remove": False, "show_key": False})

    def test_remove_passes_the_remove_switch(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "trust-phone.ps1").write_text("# test", encoding="utf-8")
            with mock.patch("subprocess.Popen") as popen, mock.patch.object(state, "audit"):
                unlock.launch_enrol(remove=True, home=Path(folder))
        self.assertIn("-Remove", popen.call_args[0][0])

    def test_show_key_passes_the_show_key_switch_and_enrols_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "trust-phone.ps1").write_text("# test", encoding="utf-8")
            with mock.patch("subprocess.Popen") as popen, mock.patch.object(state, "audit"):
                unlock.launch_enrol(show_key=True, home=Path(folder))
        self.assertIn("-ShowKey", popen.call_args[0][0])
        self.assertNotIn("-Answers", popen.call_args[0][0])

    def test_a_failed_start_is_reported_not_raised(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "trust-phone.ps1").write_text("# test", encoding="utf-8")
            with mock.patch("subprocess.Popen", side_effect=OSError("nope")):
                result = unlock.launch_enrol(home=Path(folder))
        self.assertFalse(result["ok"])

    def test_the_route_is_this_pc_only_and_asks_for_confirmation(self):
        rule = permissions.ACTIONS["settings.unlock_enrol"]
        self.assertTrue(rule.this_pc_only)
        self.assertTrue(rule.confirm)
        self.assertFalse(rule.in_safe_mode)
        self.assertEqual(permissions.ROUTES["/api/v1/settings/unlock-enrol"], "settings.unlock_enrol")


if __name__ == "__main__":
    unittest.main()
