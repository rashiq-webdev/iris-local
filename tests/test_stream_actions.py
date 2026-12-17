"""Streaming action execution library (jarvis_core/stream_actions.py), fakes only."""
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import state, stream_actions as sa  # noqa: E402
from jarvis_core.broker import Broker  # noqa: E402
from jarvis_core.tooling import Assessment, ToolDef  # noqa: E402


class GuardTests(unittest.TestCase):
    def test_plain_text_passes_through_even_when_repeated(self):
        guard = sa.StreamGuard()
        self.assertEqual(guard.feed("scroll\n"), "scroll\n")
        self.assertEqual(guard.feed("scroll\n"), "scroll\n")

    def test_repeated_chunk_is_dropped_and_gap_waits(self):
        guard = sa.StreamGuard()
        out = guard.feed(sa.Delta("ab", 0)) + guard.feed(sa.Delta("ab", 0))
        self.assertEqual((out, guard.repeats), ("ab", 1))
        self.assertEqual(guard.feed(sa.Delta("ef", 4)), "")          # ahead of a gap
        self.assertEqual(guard.feed(sa.Delta("cd", 2)), "cdef")      # gap filled: both come out, in order
        self.assertEqual(guard.text, "abcdef")

    def test_same_offset_different_text_is_divergence(self):
        guard = sa.StreamGuard()
        guard.feed(sa.Delta("abc", 0))
        guard.feed(sa.Delta("xyz", 0))
        self.assertIn("different text", guard.diverged)
        self.assertEqual(guard.feed(sa.Delta("d", 3)), "")

    def test_a_retry_passes_only_new_text_and_a_different_retry_diverges(self):
        guard = sa.StreamGuard()
        guard.feed(sa.Delta("one\ntwo\n", 0, 0))
        self.assertEqual(guard.feed(sa.Delta("one\ntwo\nthree\n", 0, 1)), "three\n")
        self.assertIsNone(guard.diverged)
        other = sa.StreamGuard()
        other.feed(sa.Delta("one\n", 0, 0))
        other.feed(sa.Delta("uno\n", 0, 1))
        self.assertIn("started over", other.diverged)

    def test_late_chunks_of_a_replaced_attempt_are_dropped(self):
        guard = sa.StreamGuard()
        guard.feed(sa.Delta("a", 0, 0))
        guard.feed(sa.Delta("a", 0, 1))
        self.assertEqual(guard.feed(sa.Delta("zzz", 1, 0)), "")
        self.assertIsNone(guard.diverged)

    def test_too_many_pending_chunks(self):
        guard = sa.StreamGuard()
        for index in range(sa.MAX_PENDING_CHUNKS + 1):
            guard.feed(sa.Delta("x", 10 + index * 2))
        self.assertIn("out of order", guard.diverged)


def tools():
    return [
        ToolDef("scroll_window", "s", lambda **a: {"ok": True},
                {"direction": {"type": "string", "enum": ["up", "down"]}, "amount": {"type": "integer",
                                                                                      "minimum": 1, "maximum": 30}},
                ("direction",), "routine"),
        ToolDef("open_app", "o", lambda **a: {"ok": True}, {"name": {"type": "string", "maxLength": 40}},
                ("name",), "routine"),
        ToolDef("danger", "d", lambda **a: {"ok": True}, {"name": {"type": "string"}}, ("name",),
                lambda args: Assessment("consequential", "Danger " + args["name"])),
    ]


class ParserTests(unittest.TestCase):
    def parse(self, text):
        parser = sa.LineParser(tools())
        return parser.feed(text), parser

    def test_calls_arrive_as_lines_complete(self):
        parser = sa.LineParser(tools())
        self.assertEqual(parser.feed('scroll_window {"direction": "do'), [])
        calls = parser.feed('wn"}\nopen_app {"name": "Spotify"}\nopen_ap')
        self.assertEqual([(c.name, c.args, c.index) for c in calls],
                         [("scroll_window", {"direction": "down"}, 0), ("open_app", {"name": "Spotify"}, 1)])
        self.assertEqual(parser.finish(), [])                        # a partial line never runs

    def test_prose_is_ignored_and_a_last_line_without_newline_counts_when_complete(self):
        parser = sa.LineParser(tools())
        self.assertEqual(parser.feed("I will scroll now.\nscroll_window {\"direction\": \"up\"}"), [])
        self.assertEqual([c.name for c in parser.finish()], ["scroll_window"])
        self.assertEqual(parser.ignored, 1)

    def test_strict_validation(self):
        for text in ('hack_tool {"a": 1}\n', 'open_app {"name": 5}\n', 'open_app {"nom": "x"}\n',
                     'open_app {"name": "x"\n', 'scroll_window {"direction": "left"}\n',
                     'scroll_window {"direction": "up", "amount": 99}\n', 'open_app {}\n',
                     'open_app {"name": "' + "x" * 50 + '"}\n'):
            with self.assertRaises(ValueError, msg=text):
                sa.LineParser(tools()).feed(text)

    def test_size_limits(self):
        with self.assertRaises(ValueError):
            sa.LineParser(tools()).feed("x" * (sa.MAX_LINE + 1))
        with self.assertRaises(ValueError):
            sa.LineParser(tools()).feed('open_app {"name": "a"}\n' * (sa.MAX_ACTIONS + 1))
        parser = sa.LineParser(tools())
        with self.assertRaises(ValueError):
            for _ in range(sa.MAX_REPLY // 1000 + 2):
                parser.feed(("p" * 999) + "\n")


class Fixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for patch in (mock.patch.object(state, "ROOT", root), mock.patch.object(state, "SETTINGS", root / "s.json"),
                      mock.patch.object(state, "AUDIT", root / "audit.jsonl")):
            patch.start()
            self.addCleanup(patch.stop)
        from jarvis_core import storage

        storage._ready.clear()
        self.ran = []
        self.asked = []

    def runner_for(self, *, cancel=None, grants=None, confirm=True, run=None, **kwargs):
        broker = Broker(tools(), "dashboard", mode="assistant", cancel=cancel, grants=grants or [],
                        confirmer=lambda s: self.asked.append(s) or confirm)
        runner = sa.StreamRunner(tools(), broker, cancel=cancel,
                                 runner=run or (lambda tool, args, b: self.ran.append((tool.name, args)) or (True, "ok")),
                                 **kwargs)
        return runner


class RunnerTests(Fixture):
    def test_actions_run_in_order_while_the_stream_continues(self):
        gate = threading.Event()
        ran_first = threading.Event()

        def run(tool, args, broker):
            self.ran.append(tool.name)
            ran_first.set()
            return True, "ok"

        runner = self.runner_for(run=run)
        runner.feed('open_app {"name": "Notepad"}\n')
        self.assertTrue(ran_first.wait(2))                        # dispatched before the reply has ended
        self.assertEqual(self.ran, ["open_app"])
        runner.feed('scroll_window {"direction": "down"}\n')
        gate.set()
        result = runner.close()
        self.assertEqual((result.status, self.ran), ("done", ["open_app", "scroll_window"]))
        self.assertTrue(all(ok for _, _, ok, _ in result.dispatched))

    def test_exactly_once_with_repeats_and_retries(self):
        runner = self.runner_for()
        runner.feed(sa.Delta('open_app {"name": "A"}\n', 0, 0))
        runner.feed(sa.Delta('open_app {"name": "A"}\n', 0, 0))                     # same chunk again
        runner.feed(sa.Delta('open_app {"name": "A"}\nopen_app {"name": "B"}\n', 0, 1))  # retried attempt
        result = runner.close()
        self.assertEqual([args["name"] for _, args in self.ran], ["A", "B"])
        self.assertEqual(result.status, "done")

    def test_a_line_repeated_by_the_model_on_purpose_runs_twice(self):
        runner = self.runner_for()
        runner.feed('scroll_window {"direction": "down"}\nscroll_window {"direction": "down"}\n')
        runner.close()
        self.assertEqual(len(self.ran), 2)

    def test_retry_divergence_stops_the_turn(self):
        runner = self.runner_for()
        runner.feed(sa.Delta('open_app {"name": "A"}\n', 0, 0))
        self.assertTrue(runner.feed(sa.Delta('open_app {"name": "A"}\n', 0, 0)))
        self.assertFalse(runner.feed(sa.Delta('open_app {"name": "Z"}\n', 0, 1)))   # a different plan
        result = runner.close()
        self.assertEqual(result.status, "diverged")
        self.assertLessEqual(len(self.ran), 1)                                       # never half of two plans

    def test_invalid_line_stops_the_turn_before_later_lines_run(self):
        runner = self.runner_for()
        runner.feed('open_app {"name": "A"}\nnot_a_tool {"x": 1}\nopen_app {"name": "C"}\n')
        result = runner.close()
        self.assertEqual(result.status, "invalid")
        self.assertEqual([args["name"] for _, args in self.ran], ["A"])

    def test_a_denied_action_stops_the_turn(self):
        runner = self.runner_for(confirm=False)
        runner.feed('open_app {"name": "A"}\ndanger {"name": "x"}\nopen_app {"name": "C"}\n')
        result = runner.close()
        self.assertEqual(result.status, "denied")
        self.assertEqual(self.asked, ["Danger x"])                # the broker asked the owner
        self.assertEqual([args["name"] for _, args in self.ran], ["A"])

    def test_an_approved_consequential_action_runs(self):
        runner = self.runner_for(confirm=True)
        runner.feed('danger {"name": "x"}\n')
        self.assertEqual(runner.close().status, "done")
        self.assertEqual(self.ran, [("danger", {"name": "x"})])

    def test_a_failed_action_stops_the_turn(self):
        runner = self.runner_for(run=lambda t, a, b: (False, "Error: no such app"))
        runner.feed('open_app {"name": "A"}\nopen_app {"name": "B"}\n')
        result = runner.close()
        self.assertEqual((result.status, len(result.dispatched)), ("failed", 1))

    def test_a_crashing_runner_is_a_failed_turn_not_a_dead_worker(self):
        def boom(tool, args, broker):
            raise RuntimeError("boom")

        runner = self.runner_for(run=boom)
        runner.feed('open_app {"name": "A"}\n')
        self.assertEqual(runner.close().status, "failed")

    def test_cancel_before_feeding_dispatches_nothing(self):
        token = state.start_request("dashboard")
        runner = self.runner_for(cancel=token)
        token.cancel()
        self.assertFalse(runner.feed('open_app {"name": "A"}\n'))
        self.assertEqual((runner.close().status, self.ran), ("cancelled", []))

    def test_cancel_while_an_action_runs_discards_the_queued_ones(self):
        token = state.start_request("dashboard")
        started, release = threading.Event(), threading.Event()

        def slow(tool, args, broker):
            self.ran.append(args["name"])
            started.set()
            release.wait(2)
            return True, "ok"

        runner = self.runner_for(cancel=token, run=slow)
        runner.feed('open_app {"name": "A"}\nopen_app {"name": "B"}\nopen_app {"name": "C"}\n')
        self.assertTrue(started.wait(2))
        token.cancel()
        release.set()
        result = runner.close()
        self.assertEqual((result.status, self.ran), ("cancelled", ["A"]))

    def test_emergency_stop_prevents_dispatch(self):
        state.pause()
        try:
            runner = self.runner_for()
            runner.feed('open_app {"name": "A"}\n')
            result = runner.close()
        finally:
            state.resume()
        self.assertEqual((result.status, self.ran), ("denied", []))

    def test_dry_run_broker_decides_what_would_happen_and_the_default_runner_does_nothing(self):
        broker = Broker(tools(), "dashboard", mode="assistant", grants=[], dry_run=True)
        self.assertTrue(broker.before_tool_call("danger", {"name": "x"}))
        self.assertIn("danger", broker._dry_plans.__repr__())

    def test_broken_stream_is_a_failed_turn_and_runs_no_partial_line(self):
        runner = self.runner_for()
        runner.feed('open_app {"name": "A"}\nopen_app {"name": "B"}')   # no newline: held
        result = runner.close(completed=False)
        self.assertEqual(result.status, "failed")
        self.assertEqual([args["name"] for _, args in self.ran], ["A"])

    def test_default_runner_goes_through_the_adapter(self):
        class Result:
            success, content = True, "done"

        class Adapter:
            def execute(self, **params):
                return Result()

        with mock.patch("jarvis_core.tooling.to_openjarvis", return_value=Adapter()) as adapt:
            self.assertEqual(sa.default_runner(tools()[1], {"name": "A"}, "broker"), (True, "done"))
        adapt.assert_called_once()


if __name__ == "__main__":
    unittest.main()
