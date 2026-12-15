"""Privacy recovery boundaries, using the existing in-process hardware fakes."""
import sys as _sys
import unittest as _unittest

if _sys.platform != "win32":
    raise _unittest.SkipTest("Windows-only feature: not available on Linux yet (see docs/linux/LINUX_SUPPORT.md)")
import subprocess
import unittest
from unittest import mock

from jarvis_core import display_topology, privacy_mode, privacy_watchdog
from tests.test_privacy_mode import Fake, PANEL, layout


class HardeningTests(Fake):
    def test_failed_lock_and_dark_panel_retry_only_the_restore(self):
        privacy_mode.turn_on()
        self.connected.clear()
        observed = []

        def failed_lock():
            observed.append(privacy_mode._journal()["lock_requested"])
            self.calls.append("lock")
            raise OSError("lock unavailable")

        with mock.patch.object(privacy_mode, "lock_pc", side_effect=failed_lock) as lock:
            self.assertTrue(privacy_mode.turn_off("local exit")["on"])
            self.assertTrue(privacy_mode._journal()["ending"])
            self.assertEqual(self.calls[-2:], ["lock", "restore"])
            self.connected.add(PANEL["name"])
            self.assertFalse(privacy_mode.turn_off("retry")["on"])
        lock.assert_called_once_with()
        self.assertEqual(observed, [True])
        privacy_mode.subprocess.run.assert_called_once_with(
            ["DisplaySwitch.exe", "/extend"], check=True, timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def test_panel_arrives_during_poll_after_extend_times_out(self):
        privacy_mode.turn_on()
        with mock.patch.object(display_topology, "summary", side_effect=[
                OSError("layout changing"), layout(physical=False), layout(), layout()]), \
                mock.patch.object(privacy_mode.subprocess, "run",
                                  side_effect=subprocess.TimeoutExpired("DisplaySwitch.exe", 5)):
            self.assertFalse(privacy_mode.turn_off()["on"])
        privacy_mode.time.sleep.assert_called_with(0.25)

    def test_late_activation_cannot_commit_or_replace_the_end_decision(self):
        apply = display_topology.apply_only_virtual

        def interrupted_apply():
            self.assertTrue(privacy_mode.turn_off("local exit")["on"])
            self.assertTrue(privacy_mode._journal()["ending"])
            return apply()  # Windows completes the detached layout after the first restore.

        with mock.patch.object(display_topology, "apply_only_virtual", side_effect=interrupted_apply):
            with self.assertRaises(RuntimeError):
                privacy_mode.turn_on()
        self.assertEqual(self.calls.count("lock"), 1)
        self.assertEqual(self.calls[-2:], ["apply", "restore"])
        self.assertFalse(privacy_mode.status()["on"])
        self.assertEqual(privacy_mode.status()["end_reason"], "local exit")
        self.assertEqual(display_topology.summary()["physical"], [PANEL])

    def test_live_server_with_expired_start_is_recovered(self):
        privacy_mode.turn_on()
        data = privacy_mode._journal()
        privacy_mode._write({**data, "starting": True, "start_deadline": 0})
        with mock.patch.object(privacy_watchdog, "_alive", return_value=True):
            self.assertEqual(privacy_watchdog.main(["watchdog", "123", data["session"]]), 0)
        self.assertEqual(self.calls[-2:], ["lock", "restore"])
        self.assertFalse(privacy_mode.status()["on"])

    def test_watchdog_rechecks_errors_and_backs_off_until_session_replaced(self):
        ending = {"on": True, "ending": True, "session": "s"}
        reads = [OSError("sharing violation"), {}, *([ending] * 7), {**ending, "session": "new"}]
        with mock.patch.object(privacy_mode, "_journal", side_effect=reads), \
                mock.patch.object(privacy_mode, "turn_off") as end:
            self.assertEqual(privacy_watchdog.main(["watchdog", "123", "s"]), 0)
        self.assertEqual(end.call_count, 7)
        self.assertTrue(all(call.kwargs["session"] == "s" for call in end.call_args_list))
        self.assertEqual([call.args[0] for call in privacy_mode.time.sleep.call_args_list],
                         [1, 1, 2, 4, 8, 16, 32, 60, 60])

    def test_audio_retries_only_due_endpoints_and_drops_successes(self):
        entries = [{"endpoint": name, "muted": False} for name in ("headset", "speakers")]
        privacy_mode._write({"on": False, "audio": entries})
        with mock.patch.object(privacy_mode, "_endpoint_mute",
                               side_effect=[OSError("disconnected"), None, None]) as mute, \
                mock.patch.object(privacy_mode.time, "time", return_value=100) as now:
            privacy_mode._audio_tick()
            self.assertEqual([e["endpoint"] for e in privacy_mode._journal()["audio"]], ["headset"])
            now.return_value = 159
            privacy_mode._audio_tick()
            self.assertEqual(mute.call_count, 2)
            now.return_value = 160
            privacy_mode._audio_tick()
            self.assertEqual(mute.call_args_list, [mock.call("headset", False), mock.call("speakers", False),
                                                  mock.call("headset", False)])
            self.assertEqual(privacy_mode._journal()["audio"], [])

    def test_audio_timer_leaves_active_endpoint_muted(self):
        privacy_mode.turn_on()
        privacy_mode._audio_tick()
        self.assertTrue(self.muted)

    def test_heartbeat_replaces_from_the_same_directory(self):
        privacy_mode.turn_on()
        with mock.patch.object(privacy_mode.os, "replace", wraps=privacy_mode.os.replace) as replace:
            privacy_mode.heartbeat()
        source, target = replace.call_args.args
        self.assertEqual(target, privacy_mode.HEARTBEAT)
        self.assertEqual(source.parent, target.parent)
        self.assertNotEqual(source, target)
        self.assertFalse(source.exists())
        self.assertLess(privacy_mode.heartbeat_age(), 5)


if __name__ == "__main__":
    unittest.main()
