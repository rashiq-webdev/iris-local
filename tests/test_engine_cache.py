"""The local engine is built once per performance profile and reused (it cost ~0.42 s per model turn, 2026-11-30)."""
import unittest
from types import SimpleNamespace
from unittest import mock

from jarvis_core import models


class EngineCacheTests(unittest.TestCase):
    def test_one_engine_per_profile(self):
        built = []
        with mock.patch.dict(models._engines, clear=True), \
                mock.patch.object(models, "_local_engine", side_effect=lambda profile: built.append(profile) or SimpleNamespace()):
            first = models.make_engine("qwen3.5:9b", "balanced")
            self.assertIs(models.make_engine("qwen3.5:9b", "balanced"), first)
            other = models.make_engine("qwen3.5:9b", "performance")
        self.assertIsNot(other, first)
        self.assertEqual(built, ["balanced", "performance"])

    def test_the_shared_engine_survives_release_after_each_turn(self):
        # Real engines (no network: nothing is sent). assistant and describe_screen release the engine after a turn;
        # closing the shared one broke every later local turn (2026-11-30).
        with mock.patch.dict(models._engines, clear=True):
            shared = models.make_engine("qwen3.5:9b", "balanced")
            for _ in range(2):
                models.release_engine(models.make_engine("qwen3.5:9b", "balanced"))
            self.assertFalse(shared._client.is_closed)
            shared._client.close()
        own = models._local_engine("balanced")
        models.release_engine(own)
        self.assertTrue(own._client.is_closed)


if __name__ == "__main__":
    unittest.main()
