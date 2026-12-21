"""scripts/bench_voice_offline.py: skips what is missing, never downloads, renders both formats."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bench_voice_offline as bench  # noqa: E402


class Args:
    data_dir, gpu, turbo = None, False, False


class BenchVoiceOfflineTests(unittest.TestCase):
    def test_empty_data_folder_skips_every_model(self):
        with tempfile.TemporaryDirectory() as folder:
            args = Args()
            args.data_dir = folder
            original = bench.MODULES
            bench.MODULES = ["json"]  # keep the test fast: one stdlib import
            try:
                report = bench.build_report(args)
            finally:
                bench.MODULES = original
        self.assertEqual(report["tts"]["status"], "skipped")
        self.assertEqual(report["stt"][0]["status"], "skipped")
        rows = report["vad_wake_speaker"]  # one skipped dict (no data folder / no onnxruntime) or one row per model
        rows = [rows] if "status" in rows else rows.values()
        self.assertTrue(all(row["status"] == "skipped" for row in rows))
        self.assertEqual(report["import_seconds"]["json"]["status"], "measured")
        text = bench.render_markdown(report)
        self.assertIn("Skipped", text)
        self.assertIn("## Not measured", text)

    def test_vram_fit_arithmetic(self):
        rows = bench.vram_fit({"status": "skipped"})
        by_size = {row["documented_mb"]: row["fits"] for row in rows}
        self.assertTrue(by_size[5360])
        self.assertFalse(by_size[8610])

    def test_word_mismatch(self):
        self.assertEqual(bench.word_error_rate("open the door", "Open the door."), 0.0)
        self.assertEqual(bench.word_error_rate("open the door", "open a door"), round(1 - 2 / 3, 3))
        self.assertIsNone(bench.word_error_rate("", "x"))


if __name__ == "__main__":
    unittest.main()
