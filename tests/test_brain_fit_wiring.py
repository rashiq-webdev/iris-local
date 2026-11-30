import unittest
from unittest.mock import patch

from openjarvis.engine.ollama import OllamaEngine

from jarvis_core import brain_fit, gpu, models


LARGE = "qwen3.5:9b"
SMALL = "qwen3.5:4b"


class BrainFitWiringTests(unittest.TestCase):
    def setUp(self):
        self.engine = models.make_engine(LARGE)
        self.addCleanup(self.engine._client.close)
        self.tags = self.enterContext(patch.object(self.engine._client, "get"))
        self.inventory = [{"name": LARGE, "size": 90}, {"name": SMALL, "size": 40}]
        self.tags.return_value.json.return_value = {"models": self.inventory}
        self.loaded = self.enterContext(patch.object(gpu, "loaded_models", return_value=[]))
        self.room = self.enterContext(patch.object(gpu, "make_room"))
        self.free = self.enterContext(patch.object(gpu, "free_mb", return_value=gpu.LLM_MB[SMALL] + gpu.HEADROOM_MB))
        self.settings = self.enterContext(patch.object(models.state, "load_settings", return_value={}))
        self.request = self.enterContext(patch.object(models.state, "current_request", return_value=object()))
        self.enterContext(patch.object(models.state, "paused", return_value=False))
        self.audit = self.enterContext(patch.object(models.state, "audit"))
        self.generate = self.enterContext(patch.object(OllamaEngine, "generate", side_effect=lambda *a, **kw: {}))

    def answer(self, expected):
        reply = self.engine.generate([], model=LARGE)
        self.assertEqual(expected, self.generate.call_args.kwargs["model"])
        return reply

    def test_room_is_made_before_fit_is_measured(self):
        self.free.return_value = 0

        def release(need):
            self.assertEqual(gpu.LLM_MB[LARGE], need)
            self.free.return_value = need + gpu.HEADROOM_MB

        self.room.side_effect = release
        with patch.object(brain_fit, "decide_fit", wraps=brain_fit.decide_fit) as decide:
            self.answer(LARGE)
            decide.assert_called_once_with(LARGE, self.free.return_value, installed={LARGE, SMALL}, loaded=[])
        self.room.assert_called_once()
        self.audit.assert_not_called()

    def test_loaded_or_unknown_residency_skips_adaptation(self):
        for loaded in ([LARGE], None):
            with self.subTest(loaded=loaded):
                self.loaded.return_value = loaded
                self.answer(LARGE)
        self.room.assert_not_called()
        self.free.assert_not_called()

    def test_nothing_fits_still_loads_chosen_model(self):
        self.free.return_value = gpu.LLM_MB[SMALL] + gpu.HEADROOM_MB - 1
        self.answer(LARGE)
        self.room.assert_called_once_with(gpu.LLM_MB[LARGE])
        self.audit.assert_not_called()

    def test_smaller_installed_model_answers_and_is_reported(self):
        reply = self.answer(SMALL)
        self.assertEqual(SMALL, reply["model"])
        self.tags.assert_called_once_with("/api/tags")
        event = self.audit.call_args.args
        self.assertEqual(("engine", "gpu_fallback"), event[:2])
        self.assertEqual(LARGE, event[2]["requested"])
        self.assertEqual(SMALL, event[2]["model"])
        self.assertIn(f"{self.free.return_value} MiB free", event[2]["reason"])

    def test_resident_fallback_is_reused_only_for_this_request(self):
        self.answer(SMALL)
        self.loaded.return_value = [SMALL]
        self.free.return_value = gpu.LLM_MB[LARGE] + gpu.HEADROOM_MB
        self.answer(SMALL)
        self.room.assert_called_once()
        self.request.return_value = object()
        self.answer(LARGE)

    def test_fallback_requires_installed_local_weights(self):
        for attrs in ({"size": 0}, {"size": 1, "remote_host": "example.invalid"}, {"size": 1, "remote_model": SMALL}):
            with self.subTest(attrs=attrs):
                self.inventory[1] = {"name": SMALL, **attrs}
                self.answer(LARGE)
        self.audit.assert_not_called()

    def test_disabled_setting_preserves_make_room_and_skips_fit(self):
        self.settings.return_value = {"adapt_to_gpu": False}
        self.answer(LARGE)
        self.room.assert_called_once_with(gpu.LLM_MB[LARGE])
        self.free.assert_not_called()
