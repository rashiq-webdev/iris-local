"""Video ACK window defaults and overrides for the session's starting profile."""
import unittest

from jarvis_server import screen


class AckWindowProfileTests(unittest.TestCase):
    def test_defaults_by_starting_profile(self):
        for profile, expected in (("smooth", 6), ("high", 3), ("balanced", 3), ("low", 3), ("saver", 3)):
            with self.subTest(profile=profile):
                self.assertEqual(screen._video_ack_window({}, None, profile), expected)

    def test_owner_setting_overrides_profile_default(self):
        for profile, configured in (("smooth", 3), ("balanced", 6)):
            with self.subTest(profile=profile):
                self.assertEqual(screen._video_ack_window({"video_ack_window": configured}, None, profile), configured)

    def test_query_overrides_setting_and_profile(self):
        for settings in ({}, {"video_ack_window": 3}):
            with self.subTest(settings=settings):
                self.assertEqual(screen._video_ack_window(settings, "12", "smooth"), 12)

    def test_invalid_query_keeps_owner_setting(self):
        for query in ("", "0", "13", "6.5", "six"):
            with self.subTest(query=query):
                self.assertEqual(screen._video_ack_window({"video_ack_window": 4}, query, "smooth"), 4)

    def test_invalid_setting_and_query_use_smooth_default(self):
        for configured in (None, True, "3", 3.5, 0, 13):
            with self.subTest(configured=configured):
                self.assertEqual(screen._video_ack_window({"video_ack_window": configured}, "bad", "smooth"), 6)
