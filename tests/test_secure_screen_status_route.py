"""2026-12-19: the desktop's "Let an enrolled phone tap and type there" switch always showed off, because GET
/api/v1/settings/secure-screen never said whether control was on. Pressing it only re-saved "on"."""
import unittest
from unittest import mock

import anyio

from jarvis_core import secure_screen, state, unlock
from jarvis_server import api_v1, web


class StatusRouteTests(unittest.TestCase):
    def get(self, settings):
        with mock.patch.object(web, "authorized", lambda _r: True), \
                mock.patch.object(state, "load_settings", lambda: settings), \
                mock.patch.object(secure_screen, "available", lambda home=None: True), \
                mock.patch.object(unlock, "helper_state", lambda: "running"):
            response = anyio.run(api_v1.secure_screen_status, object())
        import json
        return json.loads(response.body)

    def test_control_is_reported_on_when_both_settings_are_on(self):
        body = self.get({"secure_screen_view": True, "secure_screen_control": True})
        self.assertTrue(body["on"])
        self.assertIs(body["control"], True)

    def test_control_is_off_when_it_is_off_or_viewing_is_off(self):
        self.assertIs(self.get({"secure_screen_view": True, "secure_screen_control": False})["control"], False)
        self.assertIs(self.get({"secure_screen_view": False, "secure_screen_control": True})["control"], False)

    def test_a_copy_without_the_unlock_helper_says_so_and_names_no_script(self):
        from pathlib import Path

        for script, offered in ((Path(__file__), True), (Path(__file__).with_name("missing.ps1"), False)):
            with self.subTest(offered=offered), mock.patch.object(unlock, "SETUP", script):
                self.assertIs(self.get({})["can_set_up"], offered)
                self.assertEqual("press the unlock button" in unlock.how_to_set_up(), offered)
                home = Path(__file__).with_name("no-such-folder")
                for result in (unlock.request_unlock(home=home), secure_screen.request_shot(home=home), secure_screen.request_input({}, home=home)):
                    self.assertFalse(result["ok"])
                    self.assertIn(unlock.how_to_set_up(), result["detail"])
                    self.assertNotIn(".ps1", result["detail"])


if __name__ == "__main__":
    unittest.main()
