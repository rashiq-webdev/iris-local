import unittest
from contextlib import nullcontext
from unittest.mock import patch

from jarvis_core import display_topology, privacy_mode


class PrivacyAudioStatusTests(unittest.TestCase):
    def test_status_reports_audio_for_each_journal_state(self):
        speaker = {"endpoint": "speakers", "muted": False}
        cases = (
            ("empty journal", {}, False, False),
            ("legacy pending restore", {"on": False, "audio": [speaker]}, False, True),
            ("legacy active session", {"on": True, "audio": [speaker]}, False, False),
            ("starting", {"on": True, "starting": True, "audio": [speaker]}, False, False),
            ("muted", {"on": True, "audio_muted": True, "audio": [speaker]}, True, False),
            ("ending", {"on": True, "ending": True, "audio_muted": True}, False, False),
            ("earlier restore owed", {"on": True, "pending_restore": True}, False, True),
            ("restored", {"on": False, "audio": []}, False, False),
        )
        with patch.object(privacy_mode, "support", return_value=(True, "")):
            for name, journal, audio_muted, pending_restore in cases:
                with self.subTest(name=name), patch.object(privacy_mode, "_journal", return_value=journal):
                    result = privacy_mode.status()
                    self.assertIs(result["audio_muted"], audio_muted)
                    self.assertIs(result["pending_restore"], pending_restore)

    def test_turn_on_reports_new_mute_and_earlier_restore_together(self):
        earlier = {"endpoint": "unplugged-speakers", "muted": False}
        with (
            patch.object(privacy_mode, "_operation_lock", return_value=nullcontext()),
            patch.object(privacy_mode, "support", return_value=(True, "")),
            patch.object(privacy_mode, "_write") as write,
            patch.object(privacy_mode, "_journal", side_effect=lambda: (
                write.call_args.args[0] if write.called else {"on": False, "audio": [earlier]}
            )),
            patch.object(privacy_mode, "_endpoint_mute", side_effect=[
                OSError("endpoint unavailable"), ("current-speakers", False), None,
            ]),
            patch.object(privacy_mode, "heartbeat"),
            patch.object(privacy_mode, "start_watchdog"),
            patch.object(display_topology, "apply_only_virtual"),
            patch.object(privacy_mode.state, "audit"),
        ):
            result = privacy_mode.turn_on()
        self.assertIs(result["audio_muted"], True)
        self.assertIs(result["pending_restore"], True)


if __name__ == "__main__":
    unittest.main()
