"""GPU memory budget (Jarvis 2.0 milestone 4.4: jarvis_core/gpu.py), with the sizes measured on the owner's PC."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import gpu, runtime, state  # noqa: E402


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for patch in (mock.patch.object(state, "ROOT", root), mock.patch.object(state, "SETTINGS", root / "s.json"),
                      mock.patch.object(state, "AUDIT", root / "audit.jsonl")):
            patch.start()
            self.addCleanup(patch.stop)
        gpu._optional.clear()
        self.addCleanup(gpu._optional.clear)

    def test_speech_goes_on_the_gpu_only_if_the_local_model_still_fits(self):
        with mock.patch.object(runtime, "cloud_for_all", return_value=False), \
                mock.patch.object(gpu, "loaded_models", return_value=[]):
            # Nothing loaded: room is kept for the Voice model (qwen3.5:4b, 3600 MB), which is what a spoken turn loads.
            self.assertEqual(gpu.llm_reserve(), gpu.LLM_MB["qwen3.5:4b"])
            with mock.patch.object(gpu, "free_mb", return_value=4300):  # Tamil (850) + 4B (3600) + headroom don't fit
                self.assertEqual(gpu.place("tamil_whisper", 850), "cpu")
            # 5300 MB free (the 2026-11-27 case) used to send Tamil to the CPU because the 9B was reserved: now it fits.
            with mock.patch.object(gpu, "free_mb", return_value=5300):
                self.assertEqual(gpu.place("tamil_whisper", 850), "cuda")
            with mock.patch.object(gpu, "free_mb", return_value=7300):
                self.assertEqual(gpu.place("tamil_whisper", 850), "cuda")
        # The model is already in memory (free memory already accounts for it): only the speech model must fit.
        with mock.patch.object(runtime, "cloud_for_all", return_value=False), \
                mock.patch.object(gpu, "loaded_models", return_value=[runtime.MODELS[0]]), \
                mock.patch.object(gpu, "free_mb", return_value=1300):
            self.assertEqual(gpu.place("tamil_whisper", 850), "cuda")
        # The cloud brain handles every request: no reservation for the local model.
        with mock.patch.object(runtime, "cloud_for_all", return_value=True), \
                mock.patch.object(gpu, "free_mb", return_value=1300):
            self.assertEqual(gpu.place("tamil_whisper", 850), "cuda")
        # No NVIDIA driver: as before (the loader falls back to the CPU itself).
        with mock.patch.object(gpu, "free_mb", return_value=None):
            self.assertEqual(gpu.place("tamil_whisper", 850), "cuda")
        import json

        placed = [json.loads(json.loads(line)["details"]) for line in state.AUDIT.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([entry["device"] for entry in placed], ["cpu", "cuda", "cuda", "cuda", "cuda"])  # all logged

    def test_any_loaded_local_model_means_no_reservation(self):
        with mock.patch.object(runtime, "cloud_for_all", return_value=False):
            for loaded in (["qwen3.5:4b"], ["qwen3.5:9b"], ["qwen3.5:4b", "qwen3.5:9b"]):
                with mock.patch.object(gpu, "loaded_models", return_value=loaded):
                    self.assertEqual(gpu.llm_reserve(), 0, loaded)
            # Ollama unreachable (None) and nothing known: keep the Voice model's room, not nothing.
            with mock.patch.object(gpu, "loaded_models", return_value=None):
                self.assertEqual(gpu.llm_reserve(), gpu.LLM_MB["qwen3.5:4b"])

    def test_speech_model_follows_the_voice_profile_and_falls_back_safely(self):
        from jarvis_core import brain_profiles

        self.assertEqual(gpu.speech_model(), brain_profiles.VOICE_DEFAULT_MODEL)
        with mock.patch.object(brain_profiles, "get", side_effect=RuntimeError("unreadable")):
            self.assertEqual(gpu.speech_model(), runtime.MODELS[0])

    def test_idle_optional_models_are_released(self):
        released = []
        gpu.optional("tamil_whisper", lambda: released.append("tamil_whisper"))
        self.assertEqual(gpu.sweep(), [])                                       # just used
        gpu.touch("tamil_whisper")
        future = gpu._optional["tamil_whisper"]["used"] + gpu.IDLE_SECONDS + 1
        self.assertEqual(gpu.sweep(now=future), ["tamil_whisper"])
        self.assertEqual(released, ["tamil_whisper"])
        self.assertEqual(gpu.sweep(now=future), [])                             # only once

    def test_room_is_made_for_the_local_model_least_recently_used_first(self):
        released = []
        free = {"mb": 5000}
        gpu.optional("tamil_whisper", lambda: (released.append("tamil"), free.update(mb=free["mb"] + 800)))
        gpu.optional("other", lambda: (released.append("other"), free.update(mb=free["mb"] + 700)))
        gpu.touch("other")  # used more recently than Tamil
        with mock.patch.object(gpu, "free_mb", side_effect=lambda: free["mb"]):
            # 5000 free, 6000 + 350 headroom needed: Tamil (older) goes first (5800), still short, then the other.
            self.assertEqual(gpu.make_room(6000), ["tamil_whisper", "other"])
        self.assertEqual(released, ["tamil", "other"])
        with mock.patch.object(gpu, "free_mb", return_value=9000):
            gpu.optional("tamil_whisper", lambda: released.append("again"))
            self.assertEqual(gpu.make_room(6000), [])                           # enough room: nothing released

    @unittest.skipUnless(__import__("importlib.util").util.find_spec("faster_whisper"), "optional package faster_whisper is not installed")
    def test_tamil_whisper_loads_on_demand_where_the_budget_says(self):
        from jarvis_core import speech

        made = []

        class Model:
            def __init__(self, folder, device, compute_type, local_files_only, **extra):
                made.append((device, compute_type))

        with mock.patch.object(speech, "TAMIL_DIR", Path(self.temp.name)), \
                mock.patch.object(speech, "recognizer"), mock.patch.dict(speech._cache, {"whisper_device": "cuda"}), \
                mock.patch("faster_whisper.WhisperModel", Model), \
                mock.patch.object(gpu, "place", return_value="cpu"):
            (Path(self.temp.name) / "model.bin").write_bytes(b"x")
            speech._cache.pop("tamil", None)
            self.assertIsNotNone(speech.tamil_recognizer())
            self.assertEqual(made, [("cpu", "int8")])
            self.assertIn("tamil_whisper", gpu._optional)
            gpu._optional["tamil_whisper"]["release"]()
            self.assertNotIn("tamil", speech._cache)                             # released: loads again when needed

    def test_the_local_engine_makes_room_before_the_model_loads(self):
        engine = runtime.make_engine(runtime.MODELS[0])
        with mock.patch.object(engine._client, "get") as tags, \
                mock.patch.object(gpu, "loaded_models", return_value=[]), \
                mock.patch.object(gpu, "make_room") as room, \
                mock.patch("openjarvis.engine.ollama.OllamaEngine.generate", return_value={"content": "hi"}):
            tags.return_value.json.return_value = {"models": [{"name": runtime.MODELS[0], "size": 1}]}
            engine.generate([], model=runtime.MODELS[0])
        room.assert_called_once_with(gpu.LLM_MB[runtime.MODELS[0]])


if __name__ == "__main__":
    unittest.main()
