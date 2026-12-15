"""Backup, restore, update, rollback and uninstall helpers (Jarvis 2.0 milestone 8.6: jarvis_core/maintenance.py)."""
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import zipfile

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from contextlib import closing  # noqa: E402

from jarvis_core import maintenance, state, storage  # noqa: E402

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # 0x08000000 on Windows


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True,
                          creationflags=NO_WINDOW).stdout.strip()


class Isolated(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "data"
        self.root.mkdir()
        for patch in (mock.patch.object(state, "ROOT", self.root),
                      mock.patch.object(state, "SETTINGS", self.root / "settings.json"),
                      mock.patch.object(state, "AUDIT", self.root / "audit.jsonl")):
            patch.start()
            self.addCleanup(patch.stop)
        storage._ready.clear()
        self.addCleanup(storage._ready.clear)


class BackupTests(Isolated):
    def populate(self):
        state.save_settings({"mode": "advanced"})
        with closing(sqlite3.connect(self.root / "memory.sqlite3")) as db, db:
            db.execute("CREATE TABLE notes (text TEXT)")
            db.execute("INSERT INTO notes VALUES ('the spare key is with Ravi')")
        (self.root / "voiceprint.json").write_text('{"v": 1}', "utf-8")
        (self.root / "skills" / "coding-day").mkdir(parents=True)
        (self.root / "skills" / "coding-day" / "SKILL.md").write_text("skill", "utf-8")
        (self.root / "mcp" / "work" / "files").mkdir(parents=True)
        (self.root / "mcp" / "servers.json").write_text("{}", "utf-8")
        (self.root / "mcp" / "work" / "files" / "scratch.txt").write_text("scratch", "utf-8")
        (self.root / "wake-training" / "20261127").mkdir(parents=True)
        (self.root / "wake-training" / "20261127" / "wake-1.wav").write_bytes(b"RIFF")
        (self.root / "local-hud-token").write_text("secret-token", "utf-8")
        (self.root / "web-sessions.json").write_text("{}", "utf-8")
        (self.root / "venv").mkdir()
        (self.root / "venv" / "python.exe").write_bytes(b"MZ")

    def test_backup_holds_user_data_only(self):
        self.populate()
        path = maintenance.backup()
        with zipfile.ZipFile(path) as bundle:
            names = set(bundle.namelist())
            manifest = json.loads(bundle.read("manifest.json"))
        for wanted in ("settings.json", "memory.sqlite3", "voiceprint.json", "skills/coding-day/SKILL.md",
                       "mcp/servers.json", "jarvis.sqlite3"):
            self.assertIn("data/" + wanted, names)
        for unwanted in ("local-hud-token", "web-sessions.json", "venv/python.exe", "mcp/work/files/scratch.txt",
                         "wake-training/20261127/wake-1.wav", "audit.jsonl"):
            self.assertNotIn("data/" + unwanted, names)
        self.assertEqual(set(manifest["files"]), {name[5:] for name in names if name.startswith("data/")})
        with zipfile.ZipFile(maintenance.backup(with_recordings=True, label="voice")) as bundle:
            self.assertIn("data/wake-training/20261127/wake-1.wav", bundle.namelist())

    def test_restore_round_trip_with_a_safety_backup(self):
        self.populate()
        path = maintenance.backup()
        state.save_settings({"mode": "safe"})
        (self.root / "voiceprint.json").unlink()
        with closing(sqlite3.connect(self.root / "memory.sqlite3")) as db, db:
            db.execute("DELETE FROM notes")
        with self.assertRaises(PermissionError):
            maintenance.restore(path, "yes")
        safety = maintenance.restore(path, True)
        storage._ready.clear()
        self.assertEqual(state.load_settings()["mode"], "advanced")
        self.assertTrue((self.root / "voiceprint.json").exists())
        with closing(sqlite3.connect(self.root / "memory.sqlite3")) as db, db:
            self.assertEqual(db.execute("SELECT text FROM notes").fetchall(), [("the spare key is with Ravi",)])
        self.assertTrue(safety.exists())                        # what was there before the restore is kept
        self.assertIn("before-restore", safety.name)

    def test_damaged_or_malicious_backups_are_refused(self):
        self.populate()
        good = maintenance.backup()
        with zipfile.ZipFile(good) as bundle:
            manifest = json.loads(bundle.read("manifest.json"))
            contents = {name: bundle.read(name) for name in bundle.namelist()}

        def variant(name, change):
            path = self.base / f"{name}.zip"
            files, meta = dict(contents), json.loads(json.dumps(manifest))
            change(files, meta)
            files["manifest.json"] = json.dumps(meta).encode()
            with zipfile.ZipFile(path, "w") as bundle:
                for member, data in files.items():
                    bundle.writestr(member, data)
            return path

        def tampered(files, meta):
            files["data/settings.json"] = b'{"mode": "advanced", "grants": ["everything"]}'

        def traversal(files, meta):
            files["data/../../evil.ps1"] = b"bad"
            meta["files"]["../../evil.ps1"] = {"sha256": maintenance._sha(b"bad"), "bytes": 3}

        def not_allowed(files, meta):
            files["data/venv/Scripts/python.exe"] = b"MZ"
            meta["files"]["venv/Scripts/python.exe"] = {"sha256": maintenance._sha(b"MZ"), "bytes": 2}

        def unlisted(files, meta):
            files["data/startup.lnk"] = b"x"

        for name, change in (("tampered", tampered), ("traversal", traversal), ("not_allowed", not_allowed),
                             ("unlisted", unlisted)):
            with self.assertRaises(ValueError, msg=name):
                maintenance.restore(variant(name, change), True)
        self.assertFalse((self.base / "evil.ps1").exists())
        self.assertEqual(state.load_settings()["mode"], "advanced")   # untouched by the refused restores


class UpdateTests(Isolated):
    def setUp(self):
        super().setUp()
        self.origin = self.base / "origin.git"
        self.live = self.base / "live"
        git(self.base, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(self.base, "clone", "-q", str(self.origin), str(self.live))
        for args in (("config", "user.email", "t@example.invalid"), ("config", "user.name", "t")):
            git(self.live, *args)
        (self.live / "app.txt").write_text("v1", "utf-8")
        git(self.live, "add", ".")
        git(self.live, "commit", "-q", "-m", "v1")
        git(self.live, "push", "-q", "origin", "main")
        self.v1 = git(self.live, "rev-parse", "HEAD")
        # A newer version arrives on GitHub (pushed from another checkout).
        other = self.base / "other"
        git(self.base, "clone", "-q", str(self.origin), str(other))
        for args in (("config", "user.email", "t@example.invalid"), ("config", "user.name", "t")):
            git(other, *args)
        (other / "app.txt").write_text("v2", "utf-8")
        git(other, "commit", "-q", "-am", "v2")
        git(other, "push", "-q", "origin", "main")
        self.v2 = git(other, "rev-parse", "HEAD")
        patch = mock.patch.object(maintenance, "PROJECT", self.live)
        patch.start()
        self.addCleanup(patch.stop)
        state.save_settings({"mode": "assistant"})

    def test_update_then_rollback_code_and_data(self):
        plan = maintenance.pending_update()
        self.assertEqual(len(plan["commits"]), 1)
        with self.assertRaises(PermissionError):
            maintenance.update(False)
        with mock.patch.object(maintenance, "verify_install", return_value=(True, "ok")):
            result = maintenance.update(True)
        self.assertTrue(result["updated"])
        self.assertEqual((self.live / "app.txt").read_text("utf-8"), "v2")
        state.save_settings({"mode": "advanced"})                # data changed after the update
        maintenance.rollback(True)
        self.assertEqual(git(self.live, "rev-parse", "HEAD"), self.v1)
        storage._ready.clear()
        self.assertEqual(state.load_settings()["mode"], "assistant")  # the data from just before the update
        with self.assertRaises(LookupError):
            maintenance.rollback(True)                           # nothing left to undo

    def test_failed_checks_go_straight_back(self):
        with mock.patch.object(maintenance, "verify_install", return_value=(False, "compile error")):
            result = maintenance.update(True)
        self.assertFalse(result["updated"])
        self.assertIn("compile error", result["why"])
        self.assertEqual(git(self.live, "rev-parse", "HEAD"), self.v1)
        self.assertEqual((self.live / "app.txt").read_text("utf-8"), "v1")

    def test_local_changes_stop_an_update(self):
        (self.live / "app.txt").write_text("edited by hand", "utf-8")
        with self.assertRaises(RuntimeError):
            maintenance.pending_update()


class UninstallHelperTests(Isolated):
    def test_only_jarvis_hooks_are_removed(self):
        path = self.base / "settings.json"
        settings = {"model": "opus", "hooks": {
            "Stop": [{"hooks": [{"type": "command", "command": "pyw -3.11 -I C:/x/claude_code_hook.py"},
                                {"type": "command", "command": "prettier --write"}]}],
            "Notification": [{"matcher": "", "hooks": [{"type": "command",
                                                        "command": "pyw C:/x/claude_code_hook.py"}]}]}}
        path.write_text(json.dumps(settings), "utf-8")
        self.assertEqual(maintenance.remove_claude_hooks(apply=False, path=path), 2)
        self.assertEqual(json.loads(path.read_text("utf-8")), settings)          # report only: unchanged
        self.assertEqual(maintenance.remove_claude_hooks(apply=True, path=path), 2)
        after = json.loads(path.read_text("utf-8"))
        self.assertEqual(after["model"], "opus")
        self.assertEqual(after["hooks"], {"Stop": [{"hooks": [{"type": "command", "command": "prettier --write"}]}]})
        self.assertTrue((self.base / "settings.json.before-jarvis-uninstall").exists())

    def test_credentials_report_names_only(self):
        fake = mock.MagicMock()
        fake.CredEnumerate.return_value = [{"TargetName": "local-jarvis/groq-api-key", "CredentialBlob": "x"}]
        with mock.patch.dict(sys.modules, {"win32cred": fake}):
            self.assertEqual(maintenance.remove_credentials(apply=False), ["groq-api-key"])
            fake.CredDelete.assert_not_called()
            maintenance.remove_credentials(apply=True)
            fake.CredDelete.assert_called_once()


if __name__ == "__main__":
    unittest.main()
