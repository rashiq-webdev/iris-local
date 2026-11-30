"""Session ACK window bounds and fallback rules."""
import unittest

from jarvis_server import screen


class AckWindowTests(unittest.TestCase):
    def test_both_sources_accept_the_endpoints(self):
        for value in (1, 12):
            with self.subTest(value=value):
                self.assertEqual(screen._video_ack_window({"video_ack_window": value}, None), value)
                self.assertEqual(screen._video_ack_window({"video_ack_window": 4}, str(value)), value)

    def test_invalid_query_keeps_the_configured_window(self):
        for requested in ("", "0", "-1", "13", "6.5", "1_2", "six"):
            with self.subTest(requested=requested):
                self.assertEqual(screen._video_ack_window({"video_ack_window": 5}, requested), 5)

    def test_invalid_setting_uses_three(self):
        for configured in (None, True, "6", 6.5, 0, 13):
            with self.subTest(configured=configured):
                self.assertEqual(screen._video_ack_window({"video_ack_window": configured}, None), 3)
