"""Versioned migrations with a backup first (IRIS program P2b: jarvis_core/migrations.py)."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import companion_prefs, migrations, state, storage  # noqa: E402
from jarvis_core.branding import ASSISTANT_NAME, LEGACY_NAME  # noqa: E402

PC = "pc"
PHONE = "phone:abc123"


class Isolated(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "data"
        self.root.mkdir()
        for patch in (mock.patch.object(state, "ROOT", self.root),
                      mock.patch.object(state, "SETTINGS", self.root / "settings.json"),
                      mock.patch.object(state, "AUDIT", self.root / "audit.jsonl")):
            patch.start()
            self.addCleanup(patch.stop)
        storage._ready.clear()
        self.addCleanup(storage._ready.clear)
        # never the owner's real data folder
        self.assertNotIn("OpenJarvisLocal", str(state.ROOT))
        self.assertTrue(str(state.ROOT).startswith(self.temp.name))

    def write_document(self, owner, name, extra_state=None):
        """A Companion document as an OLD build saved it (the stored name is the old default unless given)."""
        document = companion_prefs._empty(owner)
        document["prefs"]["assistant_name"] = name
        document["memory"] = [{"key": "city", "value": "Chennai"}]
        document["state"] = dict(extra_state or {})
        path = companion_prefs._path(owner)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
        return path

    def read_document(self, owner):
        return json.loads(companion_prefs._path(owner).read_text(encoding="utf-8"))

    def tree(self):
        """Every file under the data folder with its bytes, except the migration bookkeeping itself."""
        skip = {"migrations", "migration-backups"}
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in sorted(self.root.rglob("*"))
                if p.is_file() and not (set(p.relative_to(self.root).parts) & skip) and p.name != "audit.jsonl"
                and not p.name.startswith("jarvis.sqlite3")}


class UpgradeFromOldState(Isolated):
    def test_never_customised_name_moves_and_custom_names_stay(self):
        self.write_document(PC, LEGACY_NAME)
        self.write_document(PHONE, "Friday")
        state.save_settings({"mode": "advanced", "approved_roots": []})
        result = migrations.run()
        self.assertEqual(result["status"], "applied")
        moved = self.read_document(PC)
        self.assertEqual(moved["prefs"]["assistant_name"], ASSISTANT_NAME)
        self.assertEqual(moved["state"]["brand"]["assistant_name"], "migrated")      # the explicit marker
        self.assertEqual(moved["state"]["brand"]["previous"], LEGACY_NAME)
        self.assertEqual(moved["memory"], [{"key": "city", "value": "Chennai"}])     # everything else untouched
        self.assertEqual(self.read_document(PHONE)["prefs"]["assistant_name"], "Friday")
        self.assertEqual(state.load_settings()["mode"], "advanced")
        schema = migrations.read_schema()
        self.assertEqual(schema["schema_version"], 1)
        self.assertEqual([item["id"] for item in schema["applied"]], ["2026-12-companion-assistant-name"])
        self.assertIsNone(schema["pending"])

    def test_the_marker_survives_the_documents_own_round_trip(self):
        self.write_document(PC, LEGACY_NAME)
        migrations.run()
        companion_prefs.update(PC, {"language": "ta"})       # load() + save() rewrite the file
        self.assertEqual(self.read_document(PC)["state"]["brand"]["assistant_name"], "migrated")

    def test_an_explicit_choice_of_the_old_name_is_never_rewritten(self):
        self.write_document(PC, "Friday")
        companion_prefs.update(PC, {"assistant_name": LEGACY_NAME})      # the user picks it on purpose
        self.assertEqual(self.read_document(PC)["state"]["brand"]["assistant_name"], "user")
        migrations.run()
        self.assertEqual(self.read_document(PC)["prefs"]["assistant_name"], LEGACY_NAME)

    def test_unreadable_documents_are_skipped_and_kept(self):
        broken = companion_prefs.folder() / "broken.json"
        broken.parent.mkdir(parents=True)
        broken.write_text("{not json", encoding="utf-8")
        self.write_document(PC, LEGACY_NAME)
        self.assertEqual(migrations.run()["status"], "applied")
        self.assertEqual(broken.read_text(encoding="utf-8"), "{not json")

    def test_nothing_deleted_and_a_second_run_changes_nothing(self):
        self.write_document(PC, LEGACY_NAME)
        state.save_settings({"mode": "safe"})
        before = self.tree()
        migrations.run()
        after_first = self.tree()
        self.assertTrue(set(before) <= set(after_first))                       # no file removed
        self.assertEqual({k: v for k, v in after_first.items() if k != "settings.json"}.keys(),
                         {k: v for k, v in before.items() if k != "settings.json"}.keys())
        schema_before = migrations.schema_path().read_bytes()
        backups_before = migrations.backups()
        again = migrations.run()
        self.assertEqual(again["status"], "nothing-to-do")
        self.assertEqual(self.tree(), after_first)                              # byte-identical
        self.assertEqual(migrations.schema_path().read_bytes(), schema_before)
        self.assertEqual(migrations.backups(), backups_before)                  # and no new backup

    def test_nothing_pending_creates_no_backup_and_no_files(self):
        self.assertEqual(migrations.run()["status"], "applied")     # a fresh install: registry runs once, nothing to change
        folders = migrations.backups()
        self.assertEqual(folders, [])                               # nothing existed to copy, so no empty backup folder
        self.assertEqual(migrations.run()["status"], "nothing-to-do")
        self.assertEqual(migrations.backups(), folders)

    def test_importing_the_module_does_nothing(self):
        # the module was imported by this test file: no migration folder exists in the isolated data folder
        self.assertFalse((self.root / "migrations").exists())
        self.assertFalse((self.root / "migration-backups").exists())

    def test_the_backup_is_made_before_the_first_change_and_verifies(self):
        path = self.write_document(PC, LEGACY_NAME)
        original = path.read_bytes()
        seen = {}
        real = migrations.MIGRATIONS[0]

        def apply_and_look():
            seen["backups"] = migrations.backups()
            seen["pending"] = migrations.read_schema()["pending"]
            real.apply()

        patched = [migrations.Migration(real.id, real.description, apply_and_look, real.verify, real.files,
                                        real.settings_keys)]
        with mock.patch.object(migrations, "MIGRATIONS", patched):
            migrations.run()
        self.assertEqual(len(seen["backups"]), 1)                     # existed before apply ran
        self.assertEqual(seen["pending"]["backup"], seen["backups"][0])   # and was on record
        folder = migrations.backups_folder() / seen["backups"][0]
        manifest = migrations.inspect(folder)
        name = companion_prefs._path(PC).relative_to(self.root).as_posix()
        self.assertEqual((folder / "data" / Path(*name.split("/"))).read_bytes(), original)
        self.assertIn(name, manifest["files"])


class CrashHalfway(Isolated):
    def two_migrations(self, fail_second_once):
        """Two migrations over the same documents; the second one crashes the first time it runs."""
        calls = {"second": 0}
        marker = self.root / "second-marker.txt"

        def first_apply():
            migrations._migrate_assistant_name()

        def second_apply():
            calls["second"] += 1
            if fail_second_once and calls["second"] == 1:
                raise RuntimeError("simulated crash")
            marker.write_text("done", encoding="utf-8")

        return [
            migrations.Migration("t-first", "first", first_apply, migrations._verify_assistant_name,
                                 migrations._companion_documents),
            migrations.Migration("t-second", "second", second_apply, lambda: marker.exists(),
                                 lambda: [marker] if marker.exists() else []),
        ], calls

    def test_a_failure_stops_the_run_keeps_the_first_backup_and_the_next_run_finishes(self):
        path = self.write_document(PC, LEGACY_NAME)
        original = path.read_bytes()
        plan, calls = self.two_migrations(True)
        with mock.patch.object(migrations, "MIGRATIONS", plan):
            first = migrations.run()
            self.assertEqual(first["status"], "failed")
            self.assertEqual(first["failed"], "t-second")
            self.assertEqual(first["applied"], ["t-first"])
            schema = migrations.read_schema()
            self.assertEqual([item["id"] for item in schema["applied"]], ["t-first"])     # only what passed is recorded
            self.assertEqual(schema["last_error"]["id"], "t-second")
            self.assertIsNotNone(schema["pending"])
            backups = migrations.backups()
            self.assertEqual(len(backups), 1)
            second = migrations.run()                                            # next start
            self.assertEqual(second["status"], "applied")
            self.assertEqual(second["applied"], ["t-second"])
            self.assertEqual(migrations.backups(), backups)                      # the first backup was reused, not replaced
            self.assertIsNone(migrations.read_schema()["pending"])
        folder = migrations.backups_folder() / backups[0]
        name = companion_prefs._path(PC).relative_to(self.root).as_posix()
        self.assertEqual((folder / "data" / Path(*name.split("/"))).read_bytes(), original)   # still the true "before"

    def test_a_crash_after_writing_one_document_but_before_recording_it(self):
        paths = [self.write_document(owner, LEGACY_NAME) for owner in ("phone:one", "phone:two", PC)]
        real_write = state.atomic_write
        writes = {"n": 0}

        def crash_on_second_document(path, text):
            if Path(path).parent == companion_prefs.folder():
                writes["n"] += 1
                if writes["n"] == 2:
                    raise OSError("power cut")
            return real_write(path, text)

        with mock.patch.object(state, "atomic_write", crash_on_second_document):
            self.assertEqual(migrations.run()["status"], "failed")
        names = sorted(json.loads(p.read_text(encoding="utf-8"))["prefs"]["assistant_name"] for p in paths)
        self.assertEqual(names.count(ASSISTANT_NAME), 1)                  # exactly one finished; no half-written file
        for p in paths:
            json.loads(p.read_text(encoding="utf-8"))                    # every file still parses
        self.assertEqual(migrations.run()["status"], "applied")           # the next run completes the rest
        self.assertEqual({json.loads(p.read_text(encoding="utf-8"))["prefs"]["assistant_name"] for p in paths},
                         {ASSISTANT_NAME})

    def test_a_failed_verification_is_not_recorded_as_applied(self):
        self.write_document(PC, LEGACY_NAME)
        bad = migrations.Migration("t-bad", "never verifies", lambda: None, lambda: False)
        with mock.patch.object(migrations, "MIGRATIONS", [bad]):
            self.assertEqual(migrations.run()["status"], "failed")
            self.assertEqual(migrations.read_schema()["applied"], [])
            self.assertEqual(migrations.status()["pending"], ["t-bad"])

    def test_a_lock_left_by_a_killed_process_does_not_block_the_next_start(self):
        self.write_document(PC, LEGACY_NAME)
        lock = self.root / "migrations" / "run.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text("4000000", encoding="utf-8")                      # a PID that is not running
        with mock.patch.object(migrations, "_pid_alive", return_value=False):
            self.assertEqual(migrations.run()["status"], "applied")
        self.assertFalse(lock.exists())

    def test_a_lock_held_by_a_live_process_makes_the_run_wait(self):
        self.write_document(PC, LEGACY_NAME)
        lock = self.root / "migrations" / "run.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text("4000000", encoding="utf-8")
        with mock.patch.object(migrations, "_pid_alive", return_value=True):
            self.assertEqual(migrations.run()["status"], "busy")
        self.assertEqual(self.read_document(PC)["prefs"]["assistant_name"], LEGACY_NAME)   # nothing changed
        self.assertTrue(lock.exists())                                                      # someone else's lock is left alone

    def test_run_never_raises(self):
        with mock.patch.object(migrations, "read_schema", side_effect=RuntimeError("boom")):
            self.assertEqual(migrations.run()["status"], "error")


class Rollback(Isolated):
    def test_restore_puts_the_old_value_back_holds_the_migration_and_deletes_nothing(self):
        path = self.write_document(PC, LEGACY_NAME)
        original = path.read_bytes()
        state.save_settings({"mode": "advanced"})
        migrations.run()
        self.assertEqual(self.read_document(PC)["prefs"]["assistant_name"], ASSISTANT_NAME)
        later = self.write_document(PHONE, "Friday")                   # created after the backup
        backup_name = migrations.backups()[0]
        with self.assertRaises(PermissionError):
            migrations.restore(backup_name, False)                     # needs consent
        self.assertEqual(self.read_document(PC)["prefs"]["assistant_name"], ASSISTANT_NAME)
        safety = migrations.restore(backup_name, True)
        self.assertEqual(path.read_bytes(), original)                  # byte-for-byte the old document
        self.assertTrue(later.exists())                                # a file the backup does not list is kept
        self.assertTrue(any(name == safety.name for name in migrations.backups()))   # the state before the restore is saved
        self.assertEqual(state.load_settings()["mode"], "advanced")
        status = migrations.status()
        self.assertEqual(status["applied"], [])
        self.assertEqual(status["held"], ["2026-12-companion-assistant-name"])
        self.assertEqual(status["pending"], [])
        self.assertEqual(migrations.run()["status"], "nothing-to-do")  # restored state is not re-migrated behind the user's back
        self.assertEqual(path.read_bytes(), original)
        self.assertTrue(migrations.release("2026-12-companion-assistant-name"))
        self.assertEqual(migrations.run()["status"], "applied")        # an explicit release runs it again
        self.assertEqual(self.read_document(PC)["prefs"]["assistant_name"], ASSISTANT_NAME)

    def test_restore_can_undo_the_restore(self):
        path = self.write_document(PC, LEGACY_NAME)
        migrations.run()
        migrated = path.read_bytes()
        backup_name = migrations.backups()[0]
        safety = migrations.restore(backup_name, True)
        migrations.restore(safety.name, True)
        self.assertEqual(path.read_bytes(), migrated)

    def test_a_damaged_or_unsafe_backup_is_refused_before_anything_changes(self):
        path = self.write_document(PC, LEGACY_NAME)
        migrations.run()
        migrated = path.read_bytes()
        folder = migrations.backups_folder() / migrations.backups()[0]
        stored = next((folder / "data").rglob("*.json"))
        stored.write_text("tampered", encoding="utf-8")
        with self.assertRaises(ValueError):
            migrations.restore(folder, True)
        self.assertEqual(path.read_bytes(), migrated)
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        manifest["files"]["../outside.txt"] = {"sha256": "0", "bytes": 1}
        (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaises(ValueError):
            migrations.inspect(folder)

    def test_settings_snapshot_is_restored_for_the_keys_a_migration_declares(self):
        state.save_settings({"mode": "safe"})
        touched = []

        def apply():
            state.save_settings({"mode": "advanced"})
            touched.append(1)

        step = migrations.Migration("t-settings", "changes a setting", apply, lambda: True, lambda: [], ("mode",))
        with mock.patch.object(migrations, "MIGRATIONS", [step]):
            migrations.run()
            self.assertEqual(state.load_settings()["mode"], "advanced")
            migrations.restore(migrations.backups()[0], True)
            self.assertEqual(state.load_settings()["mode"], "safe")


class PinnedNames(unittest.TestCase):
    def test_ids_are_stable_and_unique(self):
        ids = [m.id for m in migrations.MIGRATIONS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("2026-12-companion-assistant-name", ids)


if __name__ == "__main__":
    unittest.main()
