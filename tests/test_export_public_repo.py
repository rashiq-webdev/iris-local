import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import export_public_repo


class UpdatePublicRepoTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.source = root / "source"
        self.source.mkdir()
        (self.source / "old.txt").write_text("updated\n", encoding="utf-8")
        self.clone = root / "clone"
        self.clone.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Public Test")
        self.git("config", "user.email", "public-test@example.com")
        self.git("remote", "add", "origin", "https://github.com/rashiq-webdev/iris-local.git")
        (self.clone / "old.txt").write_text("old\n", encoding="utf-8")
        (self.clone / "stale.txt").write_text("stale\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "Initial public commit")
        self.initial_head = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.clone, capture_output=True, text=True, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout

    def update(self):
        with (
            mock.patch.object(export_public_repo, "ROOT", self.source),
            mock.patch.object(export_public_repo, "public_files", return_value=["old.txt"]),
            mock.patch.object(export_public_repo, "check_export", return_value=0),
        ):
            return export_public_repo.main(["--update", str(self.clone), "--author", "Test <test@example.com>"])

    def test_update_commits_once_and_second_run_is_a_no_op(self):
        self.assertEqual(self.update(), 0)
        self.assertFalse((self.clone / "stale.txt").exists())
        self.assertEqual((self.clone / "old.txt").read_text(encoding="utf-8"), "updated\n")
        self.assertEqual(self.git("rev-list", "--count", "HEAD").strip(), "2")
        self.assertEqual(self.git("rev-parse", "HEAD^"), self.initial_head)
        self.assertEqual(
            self.git("log", "-1", "--format=%B").rstrip("\n"),
            "Jarvis update\n\nold.txt\nstale.txt",
        )
        updated_head = self.git("rev-parse", "HEAD")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(self.update(), 0)
        self.assertEqual(output.getvalue(), "No changes.\n")
        self.assertEqual(self.git("rev-parse", "HEAD"), updated_head)

    def test_refuses_different_origin(self):
        self.git("remote", "set-url", "origin", "https://github.com/example/jarvis.git")
        with self.assertRaisesRegex(SystemExit, "origin ending"):
            self.update()

    def test_refuses_dirty_tree(self):
        (self.clone / "untracked.txt").write_text("untracked\n", encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "clean working tree"):
            self.update()

    def test_refuses_another_branch(self):
        self.git("checkout", "-q", "-b", "other")
        with self.assertRaisesRegex(SystemExit, "branch main"):
            self.update()


class PublicExportIncludesWorkflowsTests(unittest.TestCase):
    """The public repository must carry .github/ (workflows and the SignPath artifact configuration): SignPath
    checks the public source, and the release workflow has to exist there to run."""

    def test_github_folder_is_in_the_public_export(self):
        files = set(export_public_repo.public_files())
        for path in (".github/workflows/release-windows.yml", ".github/signpath/artifact-configuration.xml",
                     ".github/workflows/tests.yml"):
            self.assertIn(path, files)
