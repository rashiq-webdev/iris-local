"""Hardware tiers and what they recommend (Jarvis 2.0 milestone 5.1: jarvis_core/hardware.py)."""
from pathlib import Path
import sys
import unittest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import hardware  # noqa: E402


class TierTests(unittest.TestCase):
    def test_tiers(self):
        cases = [
            ({"vram_gb": 8.0, "ram_gb": 31.7, "cores": 24}, "performance"),   # this PC (RTX 4070 Laptop 8 GB)
            ({"vram_gb": 12.0, "ram_gb": 32, "cores": 8}, "pro"),
            ({"vram_gb": 24.0, "ram_gb": 64, "cores": 16}, "pro"),
            ({"vram_gb": 6.0, "ram_gb": 16, "cores": 6}, "balanced"),
            ({"vram_gb": None, "ram_gb": 32, "cores": 12}, "balanced"),       # no GPU, strong CPU
            ({"vram_gb": None, "ram_gb": 8, "cores": 4}, "lite"),
            ({"vram_gb": 4.0, "ram_gb": 8, "cores": 4}, "lite"),              # a small GPU doesn't count
            ({}, "lite"),                                                      # nothing could be read
        ]
        for found, expected in cases:
            self.assertEqual(hardware.tier(found), expected, found)

    def test_recommendation_says_what_differs_and_changes_nothing(self):
        this_pc = {"vram_gb": 8.0, "ram_gb": 31.7, "cores": 24, "gpu": "NVIDIA GeForce RTX 4070 Laptop GPU"}
        advice = hardware.recommendation(this_pc, {"performance_profile": "balanced"})
        self.assertEqual((advice["tier"], advice["model"], advice["profile"]), ("performance", "qwen3.5:9b", "balanced"))
        self.assertEqual(advice["differs"], [])
        advice = hardware.recommendation(this_pc, {"performance_profile": "performance"})
        self.assertEqual(advice["differs"], ["profile is performance; balanced suits this PC"])
        small = hardware.recommendation({"vram_gb": None, "ram_gb": 8, "cores": 4}, {"performance_profile": "balanced"})
        self.assertEqual(small["model"], "qwen3.5:4b")
        self.assertTrue(any("qwen3.5:4b suits" in line for line in small["differs"]))

    def test_probe_reads_this_pc_without_failing(self):
        found = hardware.probe()
        self.assertEqual(set(found), {"ram_gb", "cpu", "cores", "gpu", "vram_gb", "driver"})
        self.assertTrue(found["cores"])


if __name__ == "__main__":
    unittest.main()
