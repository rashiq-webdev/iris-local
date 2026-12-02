"""The Codex card reads each session log again only when it changed (2026-12-01: re-reading every recent log every
10 s cost ~0.45 s of CPU a round, ~40% of the idle server's CPU)."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import codex_status

START = [{"type": "turn_context", "payload": {"cwd": "C:\\dev\\Project"}},
         {"type": "event_msg", "payload": {"type": "task_started"}},
         {"type": "event_msg", "payload": {"type": "item_completed", "item": {
             "type": "UserMessage", "content": [{"type": "text", "text": "Fix the bug"}]}}}]


class CodexScanCache(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.home / ".codex" / "sessions" / "2026" / "12" / "01"
        self.folder.mkdir(parents=True)
        self.enterContext(mock.patch.dict(codex_status._parsed, clear=True))
        self.parse = self.enterContext(mock.patch.object(codex_status, "_parse", wraps=codex_status._parse))

    def write(self, name, events, age=0):
        path = self.folder / f"rollout-2026-12-01T10-00-00-{name}.jsonl"
        path.write_text("\n".join(json.dumps(event) for event in events), encoding="utf-8")
        os.utime(path, (time.time() - age, time.time() - age))
        return path

    def rows(self):
        return {row["session"].split("-")[-1]: row for row in codex_status.sessions(self.home)}

    def test_an_unchanged_log_is_read_once(self):
        self.write("a", START)
        self.write("b", START, age=60)
        self.rows()
        self.assertEqual(self.parse.call_count, 2)
        self.rows()
        self.rows()
        self.assertEqual(self.parse.call_count, 2)

    def test_working_turns_quiet_as_time_passes_without_a_change(self):
        self.write("a", START)
        self.assertEqual(self.rows()["a"]["state"], "working")
        later = time.time() + codex_status.ACTIVE_SECONDS + 5
        with mock.patch.object(codex_status.time, "time", return_value=later):
            row = self.rows()["a"]
        self.assertEqual(row["state"], "quiet")
        self.assertGreater(row["seconds_ago"], codex_status.ACTIVE_SECONDS)
        self.assertEqual(self.parse.call_count, 1)

    def test_a_changed_log_is_read_again(self):
        path = self.write("a", START)
        self.rows()
        done = {"type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": "Done."}}
        path.write_text("\n".join(json.dumps(e) for e in START + [done]), encoding="utf-8")
        row = self.rows()["a"]
        self.assertEqual((row["state"], row["last_message"]), ("idle", "Done."))
        self.assertEqual(self.parse.call_count, 2)

    def test_logs_that_are_no_longer_recent_are_forgotten(self):
        path = self.write("a", START)
        self.rows()
        self.assertIn(str(path), codex_status._parsed)
        os.utime(path, (time.time() - 30 * 24 * 3600,) * 2)
        self.rows()
        self.assertNotIn(str(path), codex_status._parsed)


if __name__ == "__main__":
    unittest.main()
