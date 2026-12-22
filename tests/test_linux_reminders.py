"""Linux reminder loop (jarvis_core/linux_reminders.py): due reminders and watches are delivered without the Windows monitor.

Runs on any system with fakes: no notify-send, desktop session, battery, phone or network is used, and nothing here shows
that a pop-up appears on a real Linux desktop."""
import json
import os
import runpy
import subprocess
import sys
import time
import types
from pathlib import Path
from unittest import mock

import psutil

import jarvis_push
import reminders
from jarvis_core import linux_reminders as lr, state
from jarvis_core.branding import ASSISTANT_NAME
from tests.test_core import IsolatedState

DISK_FULL = OSError(28, "No space left on device")


class Loop(IsolatedState):
    def setUp(self):
        super().setUp()
        self.now = 1000.0
        self.shown = []

    def loop(self, **kwargs):
        kwargs.setdefault("toast", lambda title, message: self.shown.append((title, message)))
        kwargs.setdefault("claude_indicator", mock.Mock(side_effect=AssertionError("no network in tests")))
        return lr.ReminderLoop(clock=lambda: self.now, **kwargs)

    def due(self, message, repeat="none"):
        entry = reminders.add(state.ROOT, "in 5 minutes", message, repeat)["id"]
        with reminders.closing(reminders.connect(state.ROOT)) as conn, conn:
            conn.execute("UPDATE reminders SET due = ? WHERE id = ?", (int(time.time()) - 60, entry))
        return entry

    def rows(self):
        return [(row["source"], row["message"]) for row in reversed(reminders.history(state.ROOT))]


class ReminderTests(Loop):
    def test_a_due_reminder_is_recorded_and_shown_once(self):
        entry = self.due("pay the rent")
        reminders.add(state.ROOT, "in 2 hours", "later")
        loop = self.loop()
        loop.tick()
        loop.tick()
        self.assertEqual(self.rows(), [("reminder", f"#{entry}: pay the rent")])
        self.assertEqual(self.shown, [(f"{ASSISTANT_NAME} reminder", "pay the rent")])

    def test_a_daily_reminder_fires_and_stays_for_tomorrow(self):
        self.due("tablets", "daily")
        self.loop().tick()
        self.assertEqual(len(self.rows()), 1)
        self.assertFalse(reminders.list_reminders(state.ROOT)[0]["delivered"])

    def test_paused_delivers_nothing_and_resuming_does(self):
        self.due("one")
        reminders.add_watch(state.ROOT, "disk_below", 50)
        loop = self.loop(probes={"disk": lambda: 1.0})
        state.pause()
        loop.tick()
        self.assertEqual((self.rows(), self.shown), ([], []))
        (state.ROOT / "paused").unlink()
        loop.tick()
        self.assertEqual([source for source, _ in self.rows()], ["reminder", "watch"])

    def test_with_nothing_saved_no_database_is_created(self):
        self.loop().tick()
        self.assertFalse((state.ROOT / "reminders.sqlite3").exists())

    def test_a_failing_pop_up_or_record_does_not_lose_the_other_reminders(self):
        self.due("one"), self.due("two")
        real, calls = reminders.record, []

        def record(*args):
            calls.append(args)
            if len(calls) == 1:
                raise DISK_FULL
            real(*args)

        def broken(title, message):
            self.shown.append(message)
            raise RuntimeError("no session")

        with mock.patch.object(reminders, "record", record), mock.patch.object(state, "audit", side_effect=DISK_FULL):
            self.loop(toast=broken).tick()
        self.assertEqual(self.shown, ["one", "two"])
        self.assertEqual(len(self.rows()), 1)

    def test_the_loop_survives_an_error_whose_report_also_fails(self):
        loop, ticks = self.loop(), []

        def sleep(_seconds):
            ticks.append(1)
            if len(ticks) > 3:
                raise KeyboardInterrupt

        with mock.patch.object(lr.time, "sleep", sleep), mock.patch.object(loop, "tick", side_effect=DISK_FULL), \
                mock.patch.object(state, "audit", side_effect=DISK_FULL):
            with self.assertRaises(KeyboardInterrupt):
                loop.run_forever()
        self.assertEqual(len(ticks), 4)

    def test_reminder_text_never_reaches_the_audit_log(self):
        self.due("secret appointment")

        def broken(title, message):
            raise RuntimeError(message)

        self.loop(toast=broken).tick()
        log = (state.ROOT / "audit.jsonl").read_text(encoding="utf-8")
        self.assertIn("toast_failed", log)
        self.assertNotIn("secret appointment", log)


class WatchTests(Loop):
    def tick_after(self, loop, seconds=lr.WATCH_SECONDS):
        self.now += seconds
        loop.tick()

    def test_alerts_once_per_change_and_checks_once_a_minute(self):
        reminders.add_watch(state.ROOT, "battery_below", 20)
        level, asked = [10], []
        loop = self.loop(probes={"battery": lambda: (asked.append(1), (level[0], False))[1]})
        loop.tick()
        loop.tick()
        self.assertEqual(len(asked), 1)
        self.tick_after(loop)
        self.assertEqual(self.rows(), [("watch", "#1: Battery is at 10% (below 20%).")])
        level[0] = 80
        self.tick_after(loop)
        level[0] = 5
        self.tick_after(loop)
        self.assertEqual(len(self.rows()), 2)

    def test_a_probe_that_fails_now_and_then_does_not_repeat_the_alert(self):
        reminders.add_watch(state.ROOT, "disk_below", 50)
        rounds = []

        def disk():
            rounds.append(1)
            if len(rounds) % 2 == 0:
                raise OSError("busy")
            return 1.0
        loop = self.loop(probes={"disk": disk})
        for _ in range(6):
            self.tick_after(loop)
        self.assertEqual((len(rounds), len(self.rows())), (6, 1))

    def test_a_probe_that_fails_does_not_stop_the_other_watches(self):
        reminders.add_watch(state.ROOT, "disk_below", 50)
        for kind, threshold, target in (("battery_below", 20, ""), ("process_exit", 0, "build")):
            reminders.add_watch(state.ROOT, kind, threshold, target)
        reminders.add_watch(state.ROOT, "url_down", 0, "http://127.0.0.1:1/")
        broken = mock.Mock(side_effect=AttributeError("windll"))
        self.loop(probes={"battery": broken, "process": broken, "disk": lambda: 1.0, "url": lambda _url: False}).tick()
        self.assertEqual(len(self.rows()), 2)
        self.assertIn("Only 1.0 GiB free", self.rows()[0][1])
        self.assertIn("not responding", self.rows()[1][1])

    def test_the_default_probes_need_no_windows_call(self):
        # The defaults in reminders.py use ctypes.windll; none of them may be reached from this loop.
        for kind, threshold, target in (("battery_below", 20, ""), ("disk_below", 1, ""), ("process_exit", 0, "gone")):
            reminders.add_watch(state.ROOT, kind, threshold, target)
        windows_only = mock.Mock(side_effect=AssertionError("Windows probe"))
        with mock.patch.object(reminders, "_battery_percent", windows_only), \
                mock.patch.object(reminders, "_process_running", windows_only), \
                mock.patch.object(psutil, "sensors_battery", return_value=None, create=True), \
                mock.patch("jarvis_core.linux_system.disk_space", return_value={"free_gib": 100.0}):
            self.loop().tick()
        self.assertEqual(self.rows(), [("watch", "#3: Managed process gone has finished.")])

    def test_claude_status_is_asked_only_for_a_watch_and_at_most_every_five_minutes(self):
        indicator = mock.Mock(return_value="major")
        loop = self.loop(claude_indicator=indicator)
        reminders.add_watch(state.ROOT, "disk_below", 1)
        loop.probes["disk"] = lambda: 100.0
        loop.tick()
        indicator.assert_not_called()
        reminders.add_watch(state.ROOT, "claude_recovers")
        self.tick_after(loop)
        self.tick_after(loop)
        self.assertEqual(indicator.call_count, 1)
        indicator.return_value = "none"
        self.tick_after(loop, lr.CLAUDE_STATUS_SECONDS)
        self.assertEqual(indicator.call_count, 2)
        self.assertIn("All Systems Operational", self.rows()[0][1])

    def test_an_unreachable_claude_status_page_is_not_a_recovery(self):
        reminders.add_watch(state.ROOT, "claude_recovers")
        indicator = mock.Mock(side_effect=[None, RuntimeError("x")])
        loop = self.loop(claude_indicator=indicator)
        loop.tick()
        self.tick_after(loop, lr.CLAUDE_STATUS_SECONDS)
        self.tick_after(loop)  # the failed request is not repeated a minute later
        self.assertEqual((self.rows(), indicator.call_count), ([], 2))


class ProbeTests(Loop):
    def test_battery(self):
        for found, expected in ((None, (None, None)), (types.SimpleNamespace(percent=41.6, power_plugged=False), (42, False)),
                                (types.SimpleNamespace(percent=90, power_plugged=None), (90, False))):
            with mock.patch.object(psutil, "sensors_battery", return_value=found, create=True):
                self.assertEqual(lr.battery(), expected)

    def test_process_running_finished_zombie_and_reused_pid(self):
        def save(created):
            (state.ROOT / "processes.json").write_text(json.dumps({"job": {"pid": os.getpid(), "created": created}}))

        created = psutil.Process(os.getpid()).create_time()
        self.assertFalse(lr.process_running(state.ROOT, "job"))  # no registry
        save(created)
        self.assertTrue(lr.process_running(state.ROOT, "job"))
        self.assertFalse(lr.process_running(state.ROOT, "other"))
        with mock.patch.object(psutil.Process, "status", return_value=psutil.STATUS_ZOMBIE):
            self.assertFalse(lr.process_running(state.ROOT, "job"))
        save(created - 100)  # another program has this pid now
        self.assertFalse(lr.process_running(state.ROOT, "job"))


class ToastTests(Loop):
    def test_no_tool_is_a_quiet_no(self):
        run = mock.Mock()
        self.assertFalse(lr.toast("t", "m", which=lambda _name: None, run=run))
        run.assert_not_called()

    def test_text_is_an_argument_never_an_option_markup_or_escape(self):
        run = mock.Mock(return_value=types.SimpleNamespace(returncode=0))
        self.assertTrue(lr.toast("--help", "<a href='x'>C:\\new & old</a>", which=lambda _name: "/usr/bin/notify-send", run=run))
        argv = run.call_args.args[0]
        self.assertEqual(argv[0], "/usr/bin/notify-send")
        self.assertEqual(argv[argv.index("--") + 1:], ["--help", "&lt;a href='x'&gt;C:\\\\new &amp; old&lt;/a&gt;"])
        self.assertNotIn("shell", run.call_args.kwargs)
        self.assertEqual(run.call_args.kwargs["timeout"], lr.TOAST_TIMEOUT)

    def test_a_failure_is_a_no(self):
        for effect in (subprocess.TimeoutExpired("notify-send", 5), OSError("x"), ValueError("embedded null byte")):
            self.assertFalse(lr.toast("t", "m", which=lambda _name: "/x", run=mock.Mock(side_effect=effect)))
        failed = mock.Mock(return_value=types.SimpleNamespace(returncode=1))
        self.assertFalse(lr.toast("t", "m", which=lambda _name: "/x", run=failed))


class PhonePushTests(Loop):
    def check(self, watcher):
        with mock.patch.object(jarvis_push, "send") as send, \
                mock.patch("jarvis_core.tools_misc.claude_code_sessions", return_value=[]), \
                mock.patch.object(jarvis_push.companion_sources, "tick"):
            watcher.check()
        return [(call.args[0], call.args[2]) for call in send.call_args_list]

    def test_the_first_reminder_ever_reaches_the_phone(self):
        watcher = jarvis_push.Watcher()
        self.assertEqual(self.check(watcher), [])  # a new install: no history file at all
        self.due("first")
        self.assertEqual(self.check(watcher), [])  # the file exists, still no history
        self.loop().tick()
        self.assertEqual(self.check(watcher), [("reminders", "#1: first")])
        self.assertEqual(self.check(watcher), [])

    def test_one_missed_while_the_server_was_off_is_sent_and_old_history_is_not(self):
        reminders.record(state.ROOT, "reminder", "#9: old")
        entry = self.due("missed")
        watcher = jarvis_push.Watcher()
        watcher.prime()          # the launcher's order: note the history, then deliver
        self.loop().tick()
        self.assertEqual(self.check(watcher), [("reminders", f"#{entry}: missed")])


class PhoneFeedTests(Loop):
    def test_a_phone_with_an_id_from_before_the_restart_gets_what_it_missed(self):
        import importlib.util
        from jarvis_core import app_devices

        spec = importlib.util.spec_from_file_location("jarvis_core._fresh_app_devices", app_devices.__file__)
        fresh = importlib.util.module_from_spec(spec)      # a new server process: empty feed, new counter
        spec.loader.exec_module(fresh)
        before = int(time.time()) - 3600                   # an id handed out an hour ago by the old process
        fresh.publish("reminders", "t", "missed while off")
        for since in (57, before):                         # 57: a phone last served by a version that counted from 0
            got = fresh.wait(since, timeout=0.05)
            self.assertEqual([event["body"] for event in got["events"]], ["missed while off"])
            self.assertEqual(fresh.wait(got["latest"], timeout=0.05)["events"], [])

    def test_many_reminders_missed_at_once_are_all_pushed(self):
        watcher = jarvis_push.Watcher()
        watcher.prime()
        for number in range(70):
            reminders.record(state.ROOT, "reminder", f"#{number}: x")
        sent = []
        with mock.patch.object(jarvis_push, "send", lambda kind, title, body, **_: sent.append(body)), \
                mock.patch.object(jarvis_push.companion_sources, "history_entry"):
            watcher._history()
            watcher._history()
            watcher._history()
        self.assertEqual(sent, [f"#{number}: x" for number in range(70)])


class LauncherTests(Loop):
    def test_the_linux_launcher_notes_old_history_then_starts_the_loop(self):
        """Runs scripts/linux/iris_server.py main() with the server, the file lock and the threads replaced."""
        order, started = [], []
        folder = os.getcwd()
        self.addCleanup(os.chdir, folder)
        server = mock.MagicMock()
        fcntl = types.SimpleNamespace(flock=lambda *_: None, LOCK_EX=2, LOCK_NB=4)
        with mock.patch.dict(sys.modules, {"fcntl": fcntl, "uvicorn": mock.MagicMock(), "voice_call_server": server}), \
                mock.patch.object(sys, "path", list(sys.path)), mock.patch.dict(os.environ), \
                mock.patch("jarvis_core.migrations.run", return_value={"status": "nothing-to-do"}), \
                mock.patch("jarvis_core.livekit_server.supervisor"), \
                mock.patch.object(jarvis_push, "public_key"), \
                mock.patch.object(jarvis_push.Watcher, "prime", lambda _self: order.append("prime")):
            os.environ.pop("IRIS_PORT", None)
            launcher = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts" / "linux" / "iris_server.py"))

            def thread(target, daemon, name):
                started.append((name, target))
                return types.SimpleNamespace(start=lambda: order.append(name))

            with mock.patch.object(launcher["threading"], "Thread", thread):
                self.assertEqual(launcher["main"](), 0)
        self.assertEqual(order[0], "prime")
        self.assertIn("jarvis-push-watch", order)
        loop = dict(started)["jarvis-reminders"].__self__
        self.assertIsInstance(loop, lr.ReminderLoop)
        self.assertEqual(loop.root, state.ROOT)
        server.serve_with_lan.assert_called_once()


if __name__ == "__main__":
    import unittest

    unittest.main()
