"""A task started from the phone: Claude Code asks about a project's own MCP servers before it reads the task, in a window
nobody sees. Iris starts that session without the ones the user has not approved. No Claude Code is started here."""
from pathlib import Path
from types import SimpleNamespace
import json
import sys
import tempfile
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import tools_misc  # noqa: E402


class StartWithoutUndecidedServers(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home, self.project = Path(folder.name) / "home", Path(folder.name) / "home" / "work"
        (self.project / ".claude").mkdir(parents=True)

    def servers(self, *names):
        (self.project / ".mcp.json").write_text(json.dumps({"mcpServers": {n: {"command": "x"} for n in names}}), "utf-8")

    def undecided(self):
        return tools_misc._undecided_mcp_servers(self.project, self.home)

    def test_only_what_the_user_has_not_approved(self):
        self.assertEqual(self.undecided(), [])
        self.servers("browser", "database")
        self.assertEqual(self.undecided(), ["browser", "database"])
        (self.home / ".claude.json").write_text(json.dumps({"projects": {
            self.project.as_posix(): {"enabledMcpjsonServers": ["database"]}, "C:/other": {"enabledMcpjsonServers": ["browser"]}}}), "utf-8")
        self.assertEqual(self.undecided(), ["browser"])
        (self.project / ".claude" / "settings.local.json").write_text('{"enableAllProjectMcpServers": true}', "utf-8")
        self.assertEqual(self.undecided(), [])

    def test_a_damaged_file_names_nothing(self):
        (self.project / ".mcp.json").write_text("{not json", "utf-8")
        self.assertEqual(self.undecided(), [])

    def argv(self, undecided):
        ran = []
        with mock.patch.object(tools_misc, "_task_folder", return_value=self.project), \
                mock.patch.object(tools_misc, "folder_trusted", return_value=True), \
                mock.patch.object(tools_misc, "_undecided_mcp_servers", return_value=undecided), \
                mock.patch.object(tools_misc, "_claude_command", return_value=["claude.exe"]), \
                mock.patch.object(tools_misc.state, "audit"), \
                mock.patch.object(tools_misc.subprocess, "run", side_effect=lambda argv, **_: ran.append(argv)
                                  or SimpleNamespace(stdout="", stderr="", returncode=0)):
            self.assertTrue(tools_misc.claude_code_start("fix it")["ok"])
        return ran[0]

    def test_the_session_starts_without_them_and_the_task_stays_last(self):
        argv = self.argv(["browser"])
        self.assertEqual(argv[:3], ["claude.exe", "--bg", "--settings"])
        self.assertEqual(json.loads(argv[3]), {"disabledMcpjsonServers": ["browser"]})
        self.assertIn("fix it", argv[4])
        self.assertEqual(len(argv), 5)
        self.assertEqual(len(self.argv([])), 3)      # nothing undecided: the command is as before


if __name__ == "__main__":
    unittest.main()
