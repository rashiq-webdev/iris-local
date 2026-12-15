"""Privacy Mode recovery with fake displays, audio, and process liveness."""
import sys as _sys
import unittest as _unittest

if _sys.platform != "win32":
    raise _unittest.SkipTest("Windows-only feature: not available on Linux yet (see docs/linux/LINUX_SUPPORT.md)")
import unittest
from unittest import mock

from jarvis_core import display_topology, privacy_mode, privacy_watchdog
from tests.test_privacy_mode import Fake, PANEL


SECOND = {"name": "Second", "virtual": False, "source": (0, 1, 1), "x": -2560, "y": 180, "w": 2560, "h": 1440}


class RecoveryTests(Fake):
    def run_watchdog(self, server_alive):
        with mock.patch.object(privacy_watchdog, "_alive", return_value=server_alive):
            self.assertEqual(privacy_watchdog.main(["privacy_watchdog", "123", privacy_mode._journal()["session"]]), 0)

    def test_watchdog_restores_displays_when_the_server_dies(self):
        privacy_mode.turn_on("dev1", "phone", parent_pid=123)
        self.assertFalse(display_topology.summary()["physical"])
        self.calls.clear()
        self.run_watchdog(server_alive=False)
        self.assertEqual(self.calls, ["lock", "restore"])
        self.assertEqual(display_topology.summary()["physical"], [PANEL])
        self.assertFalse(privacy_mode.status()["on"])
        self.assertEqual(privacy_mode.status()["end_reason"], "the Iris server stopped")
        self.assertFalse(privacy_mode.recover())

    def test_watchdog_takes_over_when_the_server_dies_while_ending(self):
        privacy_mode.turn_on("dev1", "phone", parent_pid=123)
        journal = privacy_mode._journal()
        privacy_mode._write({**journal, "ending": True, "end_reason": "turned off locally"})
        self.run_watchdog(server_alive=False)
        self.assertEqual(self.calls[-2:], ["lock", "restore"])
        self.assertEqual(privacy_mode.status()["end_reason"], "turned off locally")

    def test_restart_after_interrupted_activation_restores_screen_and_audio(self):
        apply = display_topology.apply_only_virtual

        def interrupt():
            self.assertTrue(privacy_mode._journal()["starting"])
            apply()
            raise KeyboardInterrupt

        with mock.patch.object(display_topology, "apply_only_virtual", side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                privacy_mode.turn_on("dev1", "phone")
        self.assertTrue(self.muted)
        self.calls.clear()
        self.assertTrue(privacy_mode.recover())
        self.assertEqual(self.calls, ["lock", "restore"])
        self.assertEqual(display_topology.summary()["physical"], [PANEL])
        self.assertFalse(self.muted)

    def test_two_monitors_return_in_their_original_arrangement(self):
        self.saved = [PANEL, SECOND]
        self.connected.add(SECOND["name"])
        self.screen["physical"] = self.saved.copy()
        privacy_mode.turn_on("dev1", "phone", parent_pid=123)
        self.assertEqual(display_topology.summary()["physical"], [])
        self.run_watchdog(server_alive=False)
        self.assertEqual(display_topology.summary()["physical"], [PANEL, SECOND])
        self.assertEqual(self.calls[-2:], ["lock", "restore"])

    def test_unplugging_one_monitor_leaves_the_other_available_for_recovery(self):
        self.saved = [PANEL, SECOND]
        self.connected.add(SECOND["name"])
        self.screen["physical"] = self.saved.copy()
        privacy_mode.turn_on("dev1", "phone")
        self.connected.remove(SECOND["name"])
        off = privacy_mode.turn_off("turned off locally")
        self.assertFalse(off["on"])
        self.assertEqual(display_topology.summary()["physical"], [PANEL])
        self.assertEqual(self.calls[-2:], ["lock", "restore"])
        privacy_mode.subprocess.run.assert_not_called()

    def test_win_p_ends_privacy_with_a_live_server_and_fresh_heartbeat(self):
        privacy_mode.turn_on("dev1", "phone", parent_pid=123)
        self.screen["physical"] = [PANEL]
        self.run_watchdog(server_alive=True)
        status = privacy_mode.status()
        self.assertFalse(status["on"])
        self.assertIn("screen came back", status["end_reason"])
        self.assertEqual(self.calls[-2:], ["lock", "restore"])

    def test_audio_returns_to_the_previous_mute_state(self):
        for initially_muted in (False, True):
            with self.subTest(initially_muted=initially_muted):
                self.muted = initially_muted
                privacy_mode.turn_on("dev1", "phone")
                self.assertTrue(self.muted)
                privacy_mode.turn_off()
                self.assertIs(self.muted, initially_muted)

    def test_unavailable_audio_does_not_block_the_local_emergency_control(self):
        privacy_mode.turn_on("dev1", "phone")
        with mock.patch.object(privacy_mode, "_endpoint_mute", side_effect=OSError("endpoint unavailable")):
            self.assertFalse(privacy_mode.turn_off("turned off locally")["on"])
            self.assertEqual(self.calls[-2:], ["lock", "restore"])
        self.assertTrue(self.muted)
        self.assertFalse(privacy_mode.recover())
        self.assertFalse(self.muted)
        self.assertEqual(privacy_mode._journal()["audio"], [])


if __name__ == "__main__":
    unittest.main()
