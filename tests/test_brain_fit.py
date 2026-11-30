import unittest
from unittest.mock import Mock, patch

from jarvis_core import brain_fit, gpu


LARGE = "qwen3.5:9b"
SMALL = "qwen3.5:4b"
BOTH = (LARGE, SMALL)


class BrainFitTests(unittest.TestCase):
    def test_decision_table(self):
        large = gpu.LLM_MB[LARGE] + gpu.HEADROOM_MB
        small = gpu.LLM_MB[SMALL] + gpu.HEADROOM_MB
        cases = (
            # Chosen, free MiB, total MiB, installed, loaded, expected model.
            (LARGE, large, None, BOTH, (SMALL,), LARGE),
            (LARGE, large - 1, 8192, BOTH, (), SMALL),
            (LARGE, small, None, (SMALL,), (), SMALL),
            (LARGE, small - 1, None, BOTH, (), None),
            (LARGE, large, small, BOTH, (), SMALL),
            (LARGE, 0, 8192, BOTH, (LARGE, SMALL), LARGE),
            (LARGE, 0, 8192, BOTH, (SMALL,), SMALL),
            (LARGE, small, None, (LARGE,), (), None),
            (LARGE, small, None, None, (), None),
            (LARGE, None, 8192, BOTH, None, LARGE),
            (SMALL, 0, 8192, BOTH, (LARGE,), None),
        )
        for chosen, free, total, installed, loaded, expected in cases:
            with self.subTest(chosen=chosen, free=free, total=total, installed=installed, loaded=loaded):
                fit = brain_fit.decide_fit(chosen, free, total, installed=installed, loaded=loaded)
                self.assertEqual(expected, fit.model)
                if expected != chosen:
                    self.assertIn("GPU is busy", fit.reason)
                if expected and expected != chosen:
                    self.assertIn(expected, fit.reason)

    def test_approved_models_only(self):
        sizes = {**gpu.LLM_MB, "colibri": 1}
        fit = brain_fit.decide_fit(LARGE, 400, approved_mb=sizes, installed=("colibri",), loaded=("colibri",))
        self.assertIsNone(fit.model)
        with self.assertRaises(ValueError):
            brain_fit.decide_fit("colibri", 8192, approved_mb=sizes, loaded=("colibri",))

    def test_inventory_requires_local_weights(self):
        with patch("httpx.Client") as factory:
            client = factory.return_value.__enter__.return_value
            client.get.return_value.json.return_value = {"models": [
                {"name": SMALL, "size": 20},
                {"name": "empty", "size": 0},
                {"name": "remote", "size": 20, "remote_model": LARGE},
                {"name": "proxy", "size": 20, "remote_host": "example.invalid"},
                {"name": "unknown-size", "size": None},
                {"size": 20},
            ]}
            self.assertEqual({SMALL}, brain_fit._installed_models())
            factory.assert_called_once_with(base_url=gpu.OLLAMA, timeout=1.5, trust_env=False)
            client.get.assert_called_once_with("/api/tags")

    def test_residency_is_checked_again_each_busy_turn(self):
        with (patch.object(brain_fit._free, "get", return_value=0),
              patch.object(gpu, "loaded_models", side_effect=[[LARGE], [SMALL], []]),
              patch.object(brain_fit, "_installed_models", return_value=BOTH) as tags):
            self.assertEqual(LARGE, brain_fit.fit_for_turn(LARGE).model)
            tags.assert_not_called()
            self.assertEqual(SMALL, brain_fit.fit_for_turn(LARGE).model)
            self.assertIsNone(brain_fit.fit_for_turn(LARGE).model)

    def test_cache_expires_at_ten_seconds_including_unknown_readings(self):
        clock = Mock(return_value=0.0)
        read = Mock(side_effect=[None, 4000, 8000])
        cache = brain_fit.FreeMemoryCache(read, clock)
        for now, expected in ((0, None), (9.99, None), (10, 4000), (19.99, 4000), (20, 8000)):
            with self.subTest(now=now):
                clock.return_value = now
                self.assertEqual(expected, cache.get())
        self.assertEqual(3, read.call_count)
