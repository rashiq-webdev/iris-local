import unittest
from copy import deepcopy

from jarvis_core.model_catalog import PURPOSES, estimate_gb, load
from jarvis_core.recommend import classify, recommend, reflex_only


def hw(ram, vram=None, vendor="nvidia", integrated=False, avx2=True,
       disk=500, battery=False):
    gpu = {
        "name": vendor.upper(), "vendor": vendor, "dedicated_vram_gb": vram,
        "shared_memory_gb": 64, "integrated": integrated, "free_vram_gb": 0,
    }
    return {
        "schema": 1,
        "cpu": {"arch": "x64", "features": {"avx2": avx2}},
        "memory": {"total_gb": ram, "available_gb": ram},
        "gpus": [] if vram is None else [gpu],
        "primary_gpu": None if vram is None else 0,
        "storage": {"free_gb": disk}, "power": {"on_battery": battery},
        "engines": {"ollama": {"running": True}},
    }


class RecommendationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entries = load()["models"]
        cls.index = {entry["id"]: entry for entry in cls.entries}

    def assert_reason(self, result):
        self.assertRegex(result["reasons"][0], r"\d")

    def test_profiles(self):
        profiles = [hw(ram) for ram in (4, 8, 16, 32, 64, 128)]
        profiles.append(hw(32, 8, vendor="intel", integrated=True))
        profiles.extend(hw(32, size) for size in (4, 6, 8, 12, 16, 24, 32))
        for pc in profiles:
            with self.subTest(memory=pc["memory"], gpu=pc["gpus"]):
                discrete = bool(pc["gpus"] and not pc["gpus"][0]["integrated"])
                self.assertEqual(reflex_only(self.entries, pc), pc["memory"]["total_gb"] == 4)
                for entry in self.entries:
                    result = classify(entry, pc)
                    self.assert_reason(result)
                    if not discrete:
                        self.assertNotIn(result["placement"], ("gpu", "hybrid"))
                    if result["placement"] == "gpu":
                        self.assertLessEqual(result["need_gb"], result["gpu_budget_gb"])
                for purpose in PURPOSES:
                    for result in recommend(self.entries, pc, purpose=purpose):
                        self.assert_reason(result)
                        self.assertEqual(result["class"], "recommended")
                        self.assertTrue(result["reasons"][0].startswith(f"Recommended for {purpose}: "))

    def test_specific_gpu_fits(self):
        for vram, model in ((7.8, "qwen3.5-9b"), (24, "qwen3.5-27b")):
            with self.subTest(vram=vram):
                result = classify(self.index[model], hw(32, vram))
                self.assertEqual((result["class"], result["placement"], result["context_tokens"]),
                                 ("compatible", "gpu", 4096))
        result = classify(self.index["gemma3-27b"], hw(32, 7.8))
        self.assertNotEqual(result["placement"], "gpu")

    def test_cpu_balanced(self):
        results = recommend(self.entries, hw(16), purpose="balanced")
        self.assertTrue(results)
        for result in results:
            entry = self.index[result["id"]]
            self.assertEqual(result["placement"], "cpu")
            self.assertLessEqual(entry["active_params_b"] or entry["params_b"], 4.5)

    def test_storage(self):
        entry = self.index["qwen3.5-9b"]
        pc = hw(32, 12, disk=5)
        blocked = classify(entry, pc)
        self.assert_reason(blocked)
        self.assertEqual(blocked["class"], "insufficient_storage")
        self.assertEqual(classify(entry, pc, installed=True)["class"], "compatible")

    def test_measured_and_battery(self):
        entry = self.index["qwen3.5-9b"]
        pc = hw(32, 12, battery=True)
        measured = {"context_tokens": 4096, "vram_gb": 7.1, "ram_gb": 3.0, "tokens_per_s": 24}
        result = classify(entry, pc, measured=measured)
        self.assertEqual(result["class"], "compatible")
        self.assertTrue(result["measured"])
        self.assertFalse(result["estimate"])
        self.assertAlmostEqual(result["need_gb"], 7.1, places=1)
        self.assertIn("On battery: larger models drain the battery quickly", result["warnings"])
        cpu = classify(entry, hw(16), measured=measured)
        self.assertAlmostEqual(cpu["need_gb"], 3.0, places=1)
        other = classify(entry, pc, context_tokens=2048, measured=measured)
        self.assertTrue(other["estimate"])
        self.assertFalse(other["measured"])

    def test_reduced_context_and_reserves(self):
        entry = self.index["gemma3-4b"]
        full = estimate_gb(entry, 4096)
        reduced = estimate_gb(entry, 2048)
        self.assertLess(reduced, full)
        pc = hw(32, (full + reduced) / 2 + 0.35 + 1.8)
        result = classify(entry, pc)
        self.assertEqual((result["class"], result["context_tokens"], result["placement"]),
                         ("compatible_reduced_context", 2048, "gpu"))
        self.assertAlmostEqual(result["need_gb"], reduced, places=1)
        busy = classify(entry, pc, workload={
            "streaming": True, "tamil_speech": True, "other_model_gb": 0.5,
        })
        self.assertAlmostEqual(result["gpu_budget_gb"] - busy["gpu_budget_gb"], 1.7, places=1)
        self.assertEqual(busy["placement"], "hybrid")

    def test_policy_filters(self):
        entry = self.index["qwen2.5-coder-3b"]
        pc = hw(32, 16)
        self.assertEqual(classify(entry, pc)["class"], "compatible")
        self.assertEqual(recommend([entry], pc, purpose="coding"), [])
        allowed = recommend([entry], pc, purpose="coding", allow_noncommercial=True)
        self.assertEqual([r["id"] for r in allowed], [entry["id"]])
        no_tools = deepcopy(self.index["gemma3-270m"])
        no_tools["purposes"] = ["voice"]
        results = recommend([no_tools, *self.entries], pc, purpose="voice", limit=100)
        self.assertTrue(results)
        self.assertTrue(all(self.index[r["id"]]["capabilities"]["tools"] for r in results))

    def test_ranking_and_slow_fallback(self):
        small = self.index["qwen3.5-2b"]
        medium = self.index["qwen3.5-4b"]
        large = self.index["qwen3.5-9b"]
        entries = [large, medium, small]
        # Voice keeps the model proven in Jarvis Live calls (qwen3.5:9b) when it fits; balanced takes the largest.
        for purpose, expected in (("voice", large), ("balanced", large)):
            with self.subTest(purpose=purpose):
                result = recommend(entries, hw(32, 24), purpose=purpose, limit=1)
                self.assertEqual(result[0]["id"], expected["id"])
        self.assertEqual(classify(large, hw(32))["class"], "slow")
        for pool, expected in (([large], large), ([large, medium], medium)):
            result = recommend(pool, hw(32), purpose="balanced")
            self.assertEqual([r["id"] for r in result], [expected["id"]])

    def test_arch_engine_and_missing_inventory(self):
        entry = self.index["qwen3.5-2b"]
        pc = hw(16, avx2=False)
        pc["engines"]["ollama"]["running"] = False
        pc["memory"]["available_gb"] = 0.5
        result = classify(entry, pc)
        self.assertEqual(result["class"], "cpu_fallback")
        self.assertIn("Ollama isn't running yet", result["warnings"])
        self.assertIn("This CPU lacks AVX2, so the processor runs local models slowly",
                      result["warnings"])
        self.assertTrue(any("0.5 GB" in warning for warning in result["warnings"]))
        pc["cpu"]["arch"] = "x86"
        self.assertEqual(classify(entry, pc)["class"], "incompatible")
        missing = classify(entry, {key: None for key in pc})
        self.assertEqual(missing["ram_budget_gb"], 0)
        self.assertIn("Couldn't read this PC's memory", missing["reasons"])
        self.assert_reason(missing)
        self.assertEqual(classify(dict(entry, engines={}), hw(32))["class"], "incompatible")

    def test_experimental_keeps_placement(self):
        entry = dict(self.index["qwen3.5-2b"], status="experimental")
        result = classify(entry, hw(16))
        self.assertEqual((result["class"], result["placement"]), ("experimental", "cpu"))
        self.assertEqual(recommend([entry], hw(16), purpose="voice"), [])
        self.assertTrue(reflex_only([entry], hw(16)))


class VoiceFallbackTests(unittest.TestCase):
    def test_voice_falls_back_to_a_smaller_tools_model_when_the_proven_one_does_not_fit(self):
        entries = [entry for entry in load()["models"] if entry["id"] in ("qwen3.5-2b", "qwen3.5-4b", "qwen3.5-9b")]
        result = recommend(entries, hw(32, 6), purpose="voice", limit=1)  # 6 GB GPU: the 9B doesn't fit
        self.assertIn(result[0]["id"], ("qwen3.5-2b", "qwen3.5-4b"))
        self.assertEqual(result[0]["placement"], "gpu")
