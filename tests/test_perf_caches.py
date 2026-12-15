"""The status-poll caches must be faster but never stale in a way that matters: a trust change, a new key or a deleted key shows."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import secret_store, tools_misc


class TrustCache(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.home, ignore_errors=True))
        tools_misc._TRUST_CACHE.update(stamp=None, accepted=frozenset())
        patcher = mock.patch.object(Path, "home", return_value=self.home)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, trusted):
        path = self.home / ".claude.json"
        path.write_text(json.dumps({"projects": {str(self.home / "proj"): {"hasTrustDialogAccepted": trusted}}}), encoding="utf-8")
        later = time.time() + self.counter
        os.utime(path, (later, later))
        self.counter += 1

    counter = 1

    def test_trust_granted_and_revoked_show_immediately(self):
        (self.home / "proj" / "sub").mkdir(parents=True)
        self.write(True)
        self.assertTrue(tools_misc.folder_trusted(self.home / "proj" / "sub"))
        self.write(False)
        self.assertFalse(tools_misc.folder_trusted(self.home / "proj" / "sub"))

    def test_missing_or_broken_file_is_untrusted(self):
        self.assertFalse(tools_misc.folder_trusted(self.home))
        (self.home / ".claude.json").write_text("{nope", encoding="utf-8")
        self.assertFalse(tools_misc.folder_trusted(self.home))

    def test_file_is_parsed_once_while_unchanged(self):
        self.write(True)
        tools_misc.folder_trusted(self.home / "proj")
        with mock.patch.object(Path, "read_text", side_effect=AssertionError("re-parsed")):
            self.assertTrue(tools_misc.folder_trusted(self.home / "proj"))

    def test_sibling_folder_is_not_trusted(self):
        self.write(True)
        self.assertFalse(tools_misc.folder_trusted(self.home / "other"))


class SessionHomeCache(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.home, ignore_errors=True))
        tools_misc._HOME_CACHE.clear()
        patcher = mock.patch.object(Path, "home", return_value=self.home)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_found_folder_is_remembered_and_fallback_used_when_missing(self):
        folder = self.home / "projects" / "p"
        folder.mkdir(parents=True)
        (folder / "abc.jsonl").write_text(json.dumps({"cwd": "C:/work"}) + "\n", encoding="utf-8")
        # the transcript lives under ~/.claude/projects
        target = self.home / ".claude" / "projects" / "p"
        target.mkdir(parents=True)
        (target / "abc.jsonl").write_text(json.dumps({"cwd": "C:/work"}) + "\n", encoding="utf-8")
        self.assertEqual(tools_misc.session_home("abc", "fb"), "C:/work")
        (target / "abc.jsonl").unlink()
        self.assertEqual(tools_misc.session_home("abc", "fb"), "C:/work")
        self.assertEqual(tools_misc.session_home("zzz", "fb"), "fb")

    def test_miss_is_retried_after_a_short_time(self):
        self.assertEqual(tools_misc.session_home("late", "fb"), "fb")
        target = self.home / ".claude" / "projects" / "p"
        target.mkdir(parents=True)
        (target / "late.jsonl").write_text(json.dumps({"cwd": "C:/x"}) + "\n", encoding="utf-8")
        tools_misc._HOME_CACHE["late"] = ("", time.monotonic() - 1)
        self.assertEqual(tools_misc.session_home("late", "fb"), "C:/x")

    def test_cache_is_bounded(self):
        for index in range(tools_misc._HOME_MAX + 5):
            tools_misc.session_home(f"s{index}")
        self.assertLessEqual(len(tools_misc._HOME_CACHE), tools_misc._HOME_MAX)


class SecretPresenceCache(unittest.TestCase):
    def setUp(self):
        secret_store._PRESENT.clear()
        self.addCleanup(secret_store._PRESENT.clear)

    def test_answer_is_cached_but_writes_and_deletes_invalidate(self):
        with mock.patch.object(secret_store, "get_secret", return_value=None) as getter:
            self.assertFalse(secret_store.has_secret("k"))
            self.assertFalse(secret_store.has_secret("k"))
            self.assertEqual(getter.call_count, 1)
        with mock.patch.object(secret_store, "_write"):  # the vault itself (Credential Manager / Secret Service) is not touched
            secret_store.set_secret("k", "abcdef")
        with mock.patch.object(secret_store, "get_secret", return_value="abcdef"):
            self.assertTrue(secret_store.has_secret("k"))
        vault = (mock.patch.object(secret_store.win32cred, "CredDelete") if secret_store.win32cred is not None
                 else mock.patch.object(secret_store, "_vault"))
        with vault:
            secret_store.delete_secret("k")
        with mock.patch.object(secret_store, "get_secret", return_value=None):
            self.assertFalse(secret_store.has_secret("k"))

    def test_expiry(self):
        with mock.patch.object(secret_store, "get_secret", return_value=None):
            secret_store.has_secret("e")
        secret_store._PRESENT["e"] = (False, time.monotonic() - 1)
        with mock.patch.object(secret_store, "get_secret", return_value="x"):
            self.assertTrue(secret_store.has_secret("e"))


if __name__ == "__main__":
    unittest.main()
