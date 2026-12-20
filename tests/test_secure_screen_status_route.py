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


if __name__ == "__main__":
    unittest.main()
