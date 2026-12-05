"""The Tamil recogniser is started in the background so a Tamil question on an English-start call is not empty
(2026-12-04: 7 of 10 Tamil phrases came back empty with lang=en while the Tamil model was not loaded)."""
import threading
import unittest
from unittest import mock

import numpy

from jarvis_core import speech


class WarmTamilTests(unittest.TestCase):
    def setUp(self):
        speech._cache.pop("tamil", None)
        self.addCleanup(speech._cache.pop, "tamil", None)

    def test_starts_one_background_load_when_missing(self):
        done = threading.Event()
        with mock.patch.object(speech, "tamil_recognizer", side_effect=lambda: done.set()) as load, \
                mock.patch.object(speech.state, "audit"), \
                mock.patch.object(speech.Path, "is_file", return_value=True):
            self.assertTrue(speech.warm_tamil_async())
            self.assertTrue(done.wait(5))
        load.assert_called_once()

    def test_no_op_when_loaded_or_loading_or_not_installed(self):
        with mock.patch.object(speech.Path, "is_file", return_value=True):
            speech._cache["tamil"] = object()
            self.assertFalse(speech.warm_tamil_async())
            speech._cache.pop("tamil")
            with speech._tamil_load_lock:
                self.assertFalse(speech.warm_tamil_async())
        with mock.patch.object(speech.Path, "is_file", return_value=False):
            self.assertFalse(speech.warm_tamil_async())

    def test_recognizer_returns_cached_model_without_loading(self):
        model = object()
        speech._cache["tamil"] = model
        with mock.patch.object(speech, "recognizer") as general:
            self.assertIs(speech.tamil_recognizer(), model)
        general.assert_not_called()

    def test_loading_does_not_hold_the_english_recognition_lock(self):
        entered, release = threading.Event(), threading.Event()

        def slow_load(*args, **kwargs):
            entered.set()
            release.wait(5)
            return object()

        fake_module = mock.Mock(WhisperModel=slow_load)
        result = []
        with mock.patch.object(speech.Path, "is_file", return_value=True), \
                mock.patch.object(speech, "recognizer"), \
                mock.patch.dict("sys.modules", {"faster_whisper": fake_module}), \
                mock.patch("jarvis_core.gpu.optional"), mock.patch("jarvis_core.gpu.touch"):
            speech._cache["whisper_device"] = "cpu"
            self.addCleanup(speech._cache.pop, "whisper_device", None)
            thread = threading.Thread(target=lambda: result.append(speech.tamil_recognizer()))
            thread.start()
            self.assertTrue(entered.wait(5))
            self.assertTrue(speech._hear_lock.acquire(timeout=1), "English recognition must not wait for the load")
            speech._hear_lock.release()
            release.set()
            thread.join(5)
        self.assertEqual(len(result), 1)
        self.assertIs(speech._cache["tamil"], result[0])


class RecognizeKicksWarmTests(unittest.TestCase):
    def test_unsure_english_without_tamil_model_starts_the_load_and_keeps_old_result(self):
        from jarvis_core import voiceprint
        from jarvis_server import live_voice

        speech._cache.pop("tamil", None)
        pcm = (numpy.ones(16000) * 8000).astype("<i2").tobytes()  # loud enough to pass the quiet gate
        with mock.patch.object(voiceprint, "gate", return_value={"ok": True, "speech": 1}), \
                mock.patch.object(voiceprint, "verify", return_value={"ok": True}), \
                mock.patch.object(speech, "recognizer"), \
                mock.patch.object(speech, "_decode", return_value=("", None, "no believable speech")), \
                mock.patch.object(speech, "warm_tamil_async") as warm:
            self.assertEqual(live_voice._recognize(pcm, "en", "desktop"), ("", "en"))
        warm.assert_called_once()

    def test_confident_english_does_not_touch_the_tamil_model(self):
        from jarvis_core import voiceprint
        from jarvis_server import live_voice

        speech._cache.pop("tamil", None)
        pcm = (numpy.ones(16000) * 8000).astype("<i2").tobytes()
        with mock.patch.object(voiceprint, "gate", return_value={"ok": True, "speech": 1}), \
                mock.patch.object(voiceprint, "verify", return_value={"ok": True}), \
                mock.patch.object(speech, "recognizer"), \
                mock.patch.object(speech, "_decode", return_value=("What time is it?", -0.3, None)), \
                mock.patch.object(speech, "warm_tamil_async") as warm:
            self.assertEqual(live_voice._recognize(pcm, "en", "desktop"), ("What time is it?", "en"))
        warm.assert_not_called()


if __name__ == "__main__":
    unittest.main()
