"""Viewer-selected 720p60 video quality."""
import sys as _sys
import unittest as _unittest

if _sys.platform != "win32":
    raise _unittest.SkipTest("Windows-only feature: not available on Linux yet (see docs/linux/LINUX_SUPPORT.md)")
from pathlib import Path
import unittest

from jarvis_core import video_stream
from jarvis_core.video_worker import Synthetic


class SmoothVideoTests(unittest.TestCase):
    def test_profile(self):
        self.assertEqual(video_stream.PROFILES["smooth"], (1280, 60, 6_000_000))

    def test_server_quality_ladders(self):
        from jarvis_server.screen import _video_ladder

        automatic = ("high", "balanced", "low", "saver")
        self.assertEqual(video_stream.LADDER, automatic)
        for requested, expected in (
            ("smooth", ("smooth", "low", "saver")),
            ("high", automatic),
            ("sharp", automatic),
            ("balanced", automatic[1:]),
            ("", automatic[1:]),
            ("nonsense", automatic[1:]),
            ("low", automatic[2:]),
            ("saver", automatic[3:]),
        ):
            with self.subTest(q=requested):
                self.assertEqual(_video_ladder(requested), expected)

    def test_720p60_keyframe_signals_level_32_or_higher(self):
        longest, fps, bitrate = video_stream.PROFILES["smooth"]
        width, height = video_stream.scaled_size(1920, 1080, longest)
        self.assertEqual((width, height), (1280, 720))
        encoder = video_stream.Encoder("libx264", width, height, fps, bitrate)
        self.addCleanup(encoder.close)
        frame = Synthetic(width, height, encoder.pix_fmt).read()
        keyframe = b"".join(bytes(packet) for packet in encoder.encode(frame, key=True))
        codec = video_stream.codec_string(keyframe)
        self.assertIsNotNone(codec)
        self.assertGreaterEqual(int(codec[-2:], 16), 32)

    def test_live_quality_offers_smooth_after_sharp(self):
        page = (Path(__file__).resolve().parents[1] / "voice_call.html").read_text(encoding="utf-8")
        select = page.split('<select id="liveQuality"', 1)[1].split("</select>", 1)[0]
        self.assertRegex(select, r'<option value="high">Sharp</option>\s*'
                                 r'<option value="smooth">Smooth \(720p 60\)</option>')
