"""Offline tests for the local brain evaluation."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
import unittest
from unittest import mock


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import eval_brains  # noqa: E402


class BrainEvalTests(unittest.TestCase):
    def test_tool_score(self):
        good = {"name": "media_key", "arguments": '{"key":"volume_down","times":3}'}
        self.assertTrue(eval_brains.score_tool([good], "media_key", {"key": "volume_down", "times": 3}))
        for arguments in ('{"key":"volume_up","times":3}', '{"key":"volume_down","times":3.0}',
                          '{"key":"volume_down"}', "{}", "[]", "{"):
            with self.subTest(arguments=arguments):
                call = {**good, "arguments": arguments}
                self.assertFalse(eval_brains.score_tool([call], "media_key", {"key": "volume_down", "times": 3}))
        self.assertFalse(eval_brains.score_tool([good], "open_app", {"name": "calculator"}))
        self.assertFalse(eval_brains.score_tool([good, good], "media_key", {"key": "volume_down", "times": 3}))
        self.assertTrue(eval_brains.score_tool(
            [{"name": "open_app", "arguments": '{"name":"Calculator"}'}], "open_app", {"name": "calculator"}
        ))
        self.assertFalse(eval_brains.score_tool(
            [{"name": "lock_computer", "arguments": '{"extra":true}'}], "lock_computer", {}
        ))

    def test_reasoning_score(self):
        self.assertTrue(eval_brains.score_answer(" ANA.\n", [], "Ana"))
        self.assertFalse(eval_brains.score_answer("17", [], "7"))
        self.assertFalse(eval_brains.score_answer("7", [{"name": "disk_space"}], "7"))

    def test_dry_run_uses_the_real_catalog_without_connecting_or_writing(self):
        output = StringIO()
        with mock.patch.object(eval_brains, "endpoint", side_effect=AssertionError("endpoint read")), \
                mock.patch.object(eval_brains, "write_report", side_effect=AssertionError("report write")), \
                redirect_stdout(output):
            self.assertEqual(eval_brains.main(["--dry-run", "--engine", "colibri"]), 0)
        self.assertIn("Validated 6 tool cases and 10 reasoning cases.", output.getvalue())


if __name__ == "__main__":
    unittest.main()
