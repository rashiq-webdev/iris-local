"""Loading the Tamil voice must not hold up English speech (first Jarvis Live reply waited 20-27 s, 2026-11-30)."""
import sys
import threading
import types
import unittest
from unittest import mock

from jarvis_core import speech


class TamilLoadLockTests(unittest.TestCase):
    def test_english_lock_is_free_while_the_tamil_voice_loads(self):
        loading, release = threading.Event(), threading.Event()

        def slow_load(*args, **kwargs):
            loading.set()
            release.wait(5)
            return mock.Mock()

        fake_transformers = types.SimpleNamespace(
            VitsModel=types.SimpleNamespace(from_pretrained=slow_load),
            AutoTokenizer=types.SimpleNamespace(from_pretrained=lambda *a, **k: mock.Mock()))
        fake_torch = types.SimpleNamespace(set_num_threads=lambda n: None)
        with mock.patch.dict(sys.modules, {"transformers": fake_transformers, "torch": fake_torch}), \
                mock.patch.dict(speech._cache, {}, clear=False):
            speech._cache.pop("mms", None)
            worker = threading.Thread(target=speech._mms_tamil)
            worker.start()
            try:
                self.assertTrue(loading.wait(5))
                free = speech._lock.acquire(timeout=1)  # what English synthesis takes
                self.assertTrue(free, "English speech was blocked by the Tamil voice load")
                speech._lock.release()
            finally:
                release.set()
                worker.join(5)
            self.assertIn("mms", speech._cache)


if __name__ == "__main__":
    unittest.main()
