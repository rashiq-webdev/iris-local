"""Tests for the pure parts of scripts/bench_h264_encoders.py (metrics, option sets, lock staleness).

They need numpy and PyAV only to import the script; both are skipped cleanly when absent. No encoder or GPU is used.
"""

import importlib.util
import os
import tempfile
import time
import unittest
from pathlib import Path

try:
    import av  # noqa: F401
    import numpy as np

    HAVE = True
except ImportError:  # pragma: no cover
    HAVE = False

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "bench_h264_encoders.py"


def load():
    spec = importlib.util.spec_from_file_location("bench_h264_encoders", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(HAVE, "numpy and PyAV are needed to import the benchmark script")
class MetricTests(unittest.TestCase):
    def setUp(self):
        self.m = load()

    def test_identical_frames_are_perfect(self):
        a = np.random.default_rng(1).integers(0, 256, (64, 96), dtype=np.uint8)
        self.assertEqual(self.m.psnr_luma(a, a), 99.0)
        self.assertAlmostEqual(self.m.ssim_luma(a, a), 1.0, places=9)

    def test_psnr_matches_the_definition(self):
        a = np.full((16, 16), 100, dtype=np.uint8)
        b = np.full((16, 16), 110, dtype=np.uint8)  # mse 100
        self.assertAlmostEqual(self.m.psnr_luma(a, b), 10 * np.log10(255.0**2 / 100.0), places=9)

    def test_noise_lowers_ssim_monotonically(self):
        rng = np.random.default_rng(2)
        a = rng.integers(0, 256, (64, 64), dtype=np.uint8)
        mild = np.clip(a.astype(int) + rng.integers(-4, 5, a.shape), 0, 255).astype(np.uint8)
        heavy = np.clip(a.astype(int) + rng.integers(-60, 61, a.shape), 0, 255).astype(np.uint8)
        self.assertGreater(self.m.ssim_luma(a, mild), self.m.ssim_luma(a, heavy))

    def test_clip_is_deterministic_and_has_motion(self):
        one = self.m.make_clip(160, 96, 4)
        two = self.m.make_clip(160, 96, 4)
        self.assertTrue((one == two).all())
        self.assertFalse((one[0] == one[3]).all())

    def test_every_encoder_uses_the_same_rate_settings(self):
        for name in ("qsv", "nvenc", "x264", "mf"):
            o = self.m.encoder_options(name, 30, 4_000_000)
            self.assertEqual((o["g"], o["bf"], o["b"], o["maxrate"]), ("60", "0", "4000000", "4000000"), name)
            if name != "mf":  # h264_mf has no profile option
                self.assertEqual(o["profile"], "high", name)
        self.assertEqual(self.m.encoder_options("nvenc", 30, 4_000_000)["rc"], "cbr")
        with self.assertRaises(ValueError):
            self.m.encoder_options("nope", 30, 1)

    def test_gpu_summary_groups_by_engine_and_adapter(self):
        header = ["t", r"\\H\GPU Engine(pid_1_luid_0x0_0xA_phys_0_eng_0_engtype_VideoEncode)\x", r"\\H\GPU Engine(pid_1_luid_0x0_0xA_phys_0_eng_1_engtype_VideoEncode)\x", r"\\H\GPU Engine(pid_1_luid_0x0_0xB_phys_0_eng_0_engtype_3D)\x"]
        rows = [(header, ["", "2", "3", "0"]), (header, ["", "1", "1", "0"])]
        got = self.m.summarise_gpu(rows)
        self.assertEqual(got, {"VideoEncode@0x0_0xA": {"mean": 3.5, "max": 5.0, "samples": 2}})

    def test_lock_staleness(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("TEMP")
            os.environ["TEMP"] = tmp
            try:
                lock = self.m.BenchLock()
                Path(lock.path).write_text("4294967 %f" % time.time())  # a PID that is not running
                self.assertTrue(lock._stale())
                Path(lock.path).write_text("%d %f" % (os.getpid(), time.time() - 3600))  # alive but older than 20 minutes
                self.assertTrue(lock._stale())
                Path(lock.path).write_text("%d %f" % (os.getpid(), time.time()))  # alive and fresh
                self.assertFalse(lock._stale())
                Path(lock.path).write_text("garbage")
                self.assertTrue(lock._stale())
                os.remove(lock.path)
                with lock:
                    self.assertTrue(os.path.exists(lock.path))
                self.assertFalse(os.path.exists(lock.path))
            finally:
                if old is None:
                    os.environ.pop("TEMP", None)
                else:
                    os.environ["TEMP"] = old


if __name__ == "__main__":
    unittest.main()
