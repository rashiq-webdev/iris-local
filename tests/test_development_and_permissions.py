import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import development
import permissions
import workspace_files


class PermissionsTests(unittest.TestCase):
    def test_untrusted_capture_requires_confirmation(self):
        prompt = "Describe my screen"
        self.assertTrue(permissions.screen_requested(prompt))
        with patch("sys.stdin.isatty", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "requires confirmation"):
                permissions.confirm_screen(prompt, "different request")
        permissions.confirm_screen(prompt, prompt)

    def test_actions_denied_when_read_only_or_paused(self):
        with self.assertRaisesRegex(RuntimeError, "typed"):
            permissions.require_action("Launching an app", read_only=True, paused=False)
        with self.assertRaisesRegex(RuntimeError, "paused"):
            permissions.require_action("Launching an app", read_only=False, paused=True)
        permissions.require_action("Launching an app", read_only=False, paused=False)


@unittest.skipUnless(shutil.which("git"), "Git is unavailable")
class DevelopmentTests(unittest.TestCase):
    def test_reads_tracked_changes_without_changing_repository(self):
        git = shutil.which("git")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repo = root / "sample"
            repo.mkdir()
            env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}

            def run(*args):
                subprocess.run([git, *args], cwd=repo, check=True, capture_output=True, env=env)

            run("init")
            file = repo / "tracked.txt"
            file.write_text("initial\n", encoding="utf-8")
            run("add", "tracked.txt")
            run("-c", "user.name=Jarvis tests", "-c", "user.email=jarvis@example.invalid",
                "-c", "commit.gpgsign=false", "commit", "--no-verify", "-m", "Initial commit")
            file.write_text("updated\n", encoding="utf-8")
            index_before = (repo / ".git/index").read_bytes()
            with patch.object(workspace_files, "ROOT", root):
                self.assertIn("tracked.txt", development.inspect_repository("status", "sample"))
                self.assertIn("tracked.txt", development.inspect_repository("diff summary", "sample"))
                run("config", "filter.test.clean", "not-a-real-filter")
                with self.assertRaisesRegex(RuntimeError, "worktree filters"):
                    development.inspect_repository("status", "sample")
                with self.assertRaises(ValueError):
                    development.inspect_repository("status", "../outside")
            self.assertEqual(index_before, (repo / ".git/index").read_bytes())
