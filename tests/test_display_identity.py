"""Monitor identity: a worker never captures a different display than the one it first proved."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_core import video_stream, video_worker  # noqa: E402


class FakeCapture:
    width = height = 64
    timing_ms = {}

    def __init__(self, target):
        self.capture_target = target

    def close(self):
        pass


class IdentityPin(unittest.TestCase):
    def worker(self, targets):
        found = iter(targets)
        vs = mock.Mock()
        vs.PROFILES = {"balanced": (1280, 30, 1000)}
        vs.ENCODERS = ["libx264"]
        vs.Capture.side_effect = lambda *a, **k: FakeCapture(next(found))
        w = video_worker.Worker(0, "balanced", identify=True)
        w.vs = vs
        return w

    def test_same_target_reopens(self):
        w = self.worker(["display#a", "display#a"])
        w.open()
        w.open()
        self.assertEqual(w.pinned, "display#a")

    def test_a_different_target_ends_the_session(self):
        w = self.worker(["display#a", "display#b"])
        w.open()
        with self.assertRaises(video_worker.IdentityChanged):
            w.open()

    def test_frame_returns_an_error_not_a_retry(self):
        w = self.worker(["x", "y"])
        w.open()
        w.capture = None
        header, payload = w.frame(False)
        self.assertEqual(header["type"], "error")
        self.assertIn("different display", header["message"])
        self.assertEqual(payload, b"")

    def test_missing_monitor_is_refused_when_identifying(self):
        shown = [{"index": 0, "x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True, "device": "DISPLAY1", "dpi": 96}]
        with mock.patch.object(video_stream, "monitors", return_value=shown), \
                mock.patch.object(video_stream, "_display_generation", return_value=1):
            with self.assertRaises(RuntimeError):
                video_stream.Capture(3, identify=True)


if __name__ == "__main__":
    unittest.main()
