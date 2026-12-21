import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from jarvis_core import state  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402
import intelligence_dev_profile as profile  # noqa: E402


class DevProfileTests(IsolatedState):
    def test_apply_turns_the_flags_on_and_undo_restores_the_originals(self):
        state.save_settings({"tool_index": True, "agent_loop": False})
        before = profile.status()["flags"]
        self.assertTrue(before["tool_index"] and not before["agent_loop"])
        after = profile.apply()["flags"]
        self.assertTrue(all(after.values()))
        profile.apply()  # applying twice must not overwrite the saved originals
        restored = profile.undo()["flags"]
        self.assertEqual(restored, before)
        self.assertIn("error", profile.undo())  # nothing left to undo

    def test_status_changes_nothing(self):
        before = state.load_settings()
        profile.status()
        self.assertEqual({k: state.load_settings()[k] for k in profile.FLAGS}, {k: before[k] for k in profile.FLAGS})


if __name__ == "__main__":
    unittest.main()
