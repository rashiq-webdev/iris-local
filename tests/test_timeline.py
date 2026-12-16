import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import timeline


class TimelineTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        patch = mock.patch.dict(os.environ, {"IRIS_DATA_DIR": self.dir.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.dir.cleanup)
        os.environ.pop("IRIS_TIMELINE", None)

    def test_records_stages_and_replays(self):
        token = object()
        line = timeline.start("terminal", token)
        timeline.begin_stage("routing", token)
        timeline.end_stage("routing", token)
        timeline.begin_stage("tool_dispatch", token)
        timeline.end_stage("tool_dispatch", token, tool="open_app", risk="routine")
        timeline.finish(line, token)
        record = timeline.load("latest")
        self.assertEqual([e["stage"] for e in record["events"]], ["received", "routing", "tool_dispatch", "answer"])
        self.assertEqual(record["events"][2]["tool"], "open_app")
        self.assertIn("tool_dispatch", timeline.table(record))
        self.assertEqual(timeline.load(record["id"][:6])["id"], record["id"])
        self.assertEqual(timeline.replay_main("latest"), 0)
        self.assertEqual(timeline.replay_main("nope"), 1)

    def test_no_secrets_stored(self):
        token = object()
        line = timeline.start("terminal", token)
        timeline.mark("tool_run", token, tool="type_text", ok=True, args={"text": "hunter2"}, text="hunter2",
                      error="password=hunter2", content="screen words")
        timeline.mark("tool_run", token, tool="my password is hunter2", risk="weird")
        timeline.finish(line, token)
        raw = timeline.path().read_text(encoding="utf-8")
        for secret in ("hunter2", "screen words", "password"):
            self.assertNotIn(secret, raw)
        events = json.loads(raw)["events"]
        self.assertEqual(events[2]["tool"], "invalid")
        self.assertEqual(events[2]["risk"], "unknown")

    def test_event_cap_and_unknown_stage(self):
        token = object()
        line = timeline.start("terminal", token)
        for _ in range(200):
            timeline.mark("tool_run", token, tool="x")
        timeline.mark("keystrokes", token)
        timeline.finish(line, token)
        record = timeline.load("latest")
        self.assertLessEqual(len(record["events"]), timeline.MAX_EVENTS + 1)
        self.assertNotIn("keystrokes", [e["stage"] for e in record["events"]])

    def test_size_limit(self):
        with mock.patch.object(timeline, "MAX_BYTES", 4000):
            for _ in range(100):
                timeline.finish(timeline.start("terminal"))
            self.assertLessEqual(timeline.path().stat().st_size, 4000)
            self.assertIsNotNone(timeline.load("latest"))

    def test_age_limit(self):
        old = {"id": "old000000000", "time": "2000-01-01T00:00:00+00:00", "channel": "t", "outcome": "ok",
               "total_ms": 1, "events": []}
        timeline.path().write_text(json.dumps(old) + "\n" + "x" * 100 + "\n", encoding="utf-8")
        with mock.patch.object(timeline, "MAX_BYTES", 150):
            timeline.finish(timeline.start("terminal"))
        self.assertIsNone(timeline.load("old000000000"))

    def test_disabled_and_failures_are_silent(self):
        with mock.patch.dict(os.environ, {"IRIS_TIMELINE": "0"}):
            self.assertIsNone(timeline.start("terminal", object()))
        timeline.finish(None)
        with mock.patch.object(timeline, "_append", side_effect=OSError("disk full")):
            timeline.finish(timeline.start("terminal"))  # must not raise
        with mock.patch.object(timeline, "path", side_effect=OSError("boom")):
            timeline.finish(timeline.start("terminal"))

    def test_broker_and_adapter_record(self):
        from jarvis_core import state
        from jarvis_core.broker import Broker
        from jarvis_core.tooling import ToolDef, to_openjarvis

        tool = ToolDef(name="demo_read", description="d", handler=lambda: {"ok": True}, risk="read")
        token = state.start_request("terminal")
        state.bind_request(token)
        self.addCleanup(state.finish_request, token)
        line = timeline.start("terminal", token)
        broker = Broker([tool], "terminal", cancel=token)
        with mock.patch.object(state, "audit"), mock.patch.object(state, "paused", return_value=False):
            allowed = broker.before_tool_call("demo_read", {})
            result = to_openjarvis(tool, broker).execute()
        timeline.finish(line, token)
        self.assertTrue(allowed)
        self.assertTrue(result.success)
        stages = {e["stage"]: e for e in timeline.load("latest")["events"]}
        self.assertEqual(stages["tool_dispatch"]["risk"], "read")
        self.assertEqual(stages["tool_run"]["tool"], "demo_read")
        self.assertTrue(stages["tool_run"]["ok"])


if __name__ == "__main__":
    unittest.main()
