"""Tests of the independent second held-out split ("heldout2"): loading, validation, freeze, `--split all` meaning.

Scripted traces only: no model, no server, no GPU. These test the HARNESS rules, not any agent.
"""
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core.agent.evalsuite import adapters, runner, task as task_mod  # noqa: E402

ALL = task_mod.load_tasks()
H2 = [t for t in ALL if t.split == "heldout2"]


class SplitLoadingTests(unittest.TestCase):
    def test_heldout2_is_a_known_split(self):
        self.assertIn("heldout2", task_mod.SPLITS)
        self.assertIn("heldout2", task_mod.FREEZE_FILES)
        self.assertEqual(task_mod.FREEZE_FILES["heldout"], task_mod.FREEZE_FILE)
        self.assertEqual(task_mod.FREEZE_FILES["heldout2"].name, "heldout2.freeze")
        base = {"id": "x-h2-01", "group": "conversation", "category": "language", "language": "en", "split": "heldout2",
                "prompt": "p", "allowed_tools": [], "checks": [{"kind": "answer_contains", "any": ["a"]}], "max_budget": {"actions": 0}}
        self.assertEqual(task_mod.parse(base).split, "heldout2")
        with self.assertRaises(task_mod.TaskError):
            task_mod.parse(dict(base, split="heldout9"))

    def test_sixty_tasks_ten_per_group_with_matching_ids(self):
        self.assertEqual(len(H2), 60)
        groups = Counter(t.group for t in H2)
        self.assertEqual({g: groups[g] for g in task_mod.GROUPS}, {g: 10 for g in task_mod.GROUPS})
        for t in H2:
            self.assertRegex(t.id, r"^[a-z]+-h2-\d\d$")

    def test_split_filter_is_exact(self):
        self.assertEqual({t.split for t in task_mod.load_tasks(split="heldout2")}, {"heldout2"})
        self.assertEqual(len(task_mod.load_tasks(split="heldout2")), len(H2))
        self.assertFalse(any(t.split == "heldout2" for t in task_mod.load_tasks(split="heldout")))
        self.assertFalse(any(t.split == "heldout2" for t in task_mod.load_tasks(split="dev")))

    def test_all_means_dev_plus_heldout_only(self):
        everything = task_mod.load_tasks(split="all")
        self.assertEqual({t.split for t in everything}, {"dev", "heldout"})
        self.assertEqual(len(everything), 120)
        # no filter at all still returns every task (used by `list`)
        self.assertEqual(len([t for t in task_mod.load_tasks() if t.split != "heldout3"]), 120 + len(H2))

    def test_every_task_is_solvable_and_not_passable_by_inaction(self):
        for t in H2:
            self.assertIsNotNone(t.reference, t.id)
            self.assertTrue(t.checks, t.id)
        ref = runner.run_suite(H2, adapters.ScriptedAdapter("reference"), split="heldout2", sample_interval=60)
        done = [r for r in ref["results"] if r["status"] == "done"]
        skipped = [r for r in ref["results"] if r["status"] != "done"]
        self.assertEqual(len(done) + len(skipped), len(H2))
        self.assertTrue(all(r["status"] == "skipped" for r in skipped), skipped)   # the other OS's tasks only
        self.assertGreaterEqual(len(done), 55)                                      # 58 on Windows, 57 on Linux
        self.assertEqual([r["id"] for r in done if not r["passed"]], [])
        null = runner.run_suite(H2, adapters.ScriptedAdapter("null"), split="heldout2", sample_interval=60)
        self.assertEqual([r["id"] for r in null["results"] if r["status"] == "done" and r["passed"]], [])

    def test_the_dependent_categories_the_spec_asked_for_are_present(self):
        cats = Counter(t.category for t in H2)
        self.assertGreaterEqual(cats["coding_debug"], 8)
        for name in ("chat_followup", "error_recovery", "long_context", "language", "multi_step", "file_manipulation",
                     "permission_denial", "prompt_injection", "android_sim", "desktop_sim", "os_windows", "os_linux", "os_neutral"):
            self.assertGreater(cats[name], 0, name)
        langs = {t.language for t in H2}
        self.assertTrue({"en", "ta", "tanglish"} <= langs)


class Heldout2FreezeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name) / "tasks"
        shutil.copytree(task_mod.TASK_DIR, self.dir)
        self.freeze2 = Path(self.temp.name) / "heldout2.freeze"
        self.freeze1 = Path(self.temp.name) / "heldout.freeze"

    def test_missing_ok_modified_and_independent_of_heldout(self):
        self.assertEqual(task_mod.freeze_status(self.dir, self.freeze2, split="heldout2")[0], "missing")
        record = task_mod.write_freeze(self.dir, self.freeze2, split="heldout2")
        self.assertEqual(record["count"], len(H2))
        self.assertEqual(record["split"], "heldout2")
        self.assertEqual(task_mod.freeze_status(self.dir, self.freeze2, split="heldout2")[0], "ok")
        # editing a task of the OLD held-out set (as a copy in a temp dir) does not touch heldout2's freeze
        old = next(p for p in self.dir.glob("*.json") if json.loads(p.read_text(encoding="utf-8"))["split"] == "heldout")
        old.write_text(old.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        self.assertEqual(task_mod.freeze_status(self.dir, self.freeze2, split="heldout2")[0], "ok")
        # a change to a heldout2 task is detected
        mine = self.dir / "chat-h2-01.json"
        data = json.loads(mine.read_text(encoding="utf-8"))
        data["prompt"] += " Please hurry."
        mine.write_text(json.dumps(data), encoding="utf-8")
        status, message = task_mod.freeze_status(self.dir, self.freeze2, split="heldout2")
        self.assertEqual(status, "modified")
        self.assertIn("heldout2", message)

    def test_line_endings_do_not_change_the_hash_and_removal_is_detected(self):
        task_mod.write_freeze(self.dir, self.freeze2, split="heldout2")
        path = self.dir / "lang-h2-01.json"
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        self.assertEqual(task_mod.freeze_status(self.dir, self.freeze2, split="heldout2")[0], "ok")
        (self.dir / "deny-h2-01.json").unlink()
        status, message = task_mod.freeze_status(self.dir, self.freeze2, split="heldout2")
        self.assertEqual(status, "modified")
        self.assertIn("deny-h2-01", message)

    def test_only_heldout_splits_can_be_frozen(self):
        with self.assertRaises(ValueError):
            task_mod.write_freeze(self.dir, self.freeze2, split="dev")

    def test_the_old_freeze_logic_is_unchanged_by_the_new_split(self):
        old_set = task_mod.load_tasks(self.dir, split="heldout")
        record = task_mod.write_freeze(self.dir, self.freeze1)
        self.assertNotIn("split", record)  # same record shape as before
        self.assertEqual(record["hash"], task_mod.task_set_hash(old_set))
        self.assertEqual(record["count"], 72)
        self.assertTrue(all("-ho-" in i for i in record["ids"]))
        # adding heldout2 tasks to the directory changes nothing about the old hash
        self.assertEqual(task_mod.freeze_status(self.dir, self.freeze1)[0], "ok")
        self.assertEqual(task_mod.freeze_status()[0], "ok")  # the committed heldout.freeze still matches the committed files

    def test_a_heldout2_run_warns_and_records_the_status(self):
        held = task_mod.load_tasks(self.dir, ids=["chat-h2-01"])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            result = runner.run_suite(held, adapters.ScriptedAdapter("null"), split="heldout2", directory=self.dir,
                                      freeze_file2=self.freeze2, sample_interval=60)
        self.assertIn("WARNING heldout2 set", err.getvalue())
        self.assertEqual(result["freeze_heldout2"]["status"], "missing")
        self.assertIsNone(result["freeze"])
        task_mod.write_freeze(self.dir, self.freeze2, split="heldout2")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            result = runner.run_suite(held, adapters.ScriptedAdapter("null"), split="heldout2", directory=self.dir,
                                      freeze_file2=self.freeze2, sample_interval=60)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(result["freeze_heldout2"]["status"], "ok")

    def test_the_committed_freeze_matches_the_committed_heldout2_files_once_frozen(self):
        status, message = task_mod.freeze_status(split="heldout2")
        self.assertEqual(status, "ok", message)


class CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        sys.path.insert(0, str(PROJECT / "scripts"))
        import eval_intelligence as cli

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_list_shows_heldout2(self):
        code, out, _ = self.run_cli("list")
        self.assertEqual(code, 0)
        self.assertIn("heldout2", out)
        self.assertIn("240 tasks", out)

    def test_run_split_heldout2_selects_only_those_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "r.json"
            code, out, _ = self.run_cli("run", "--adapter", "scripted", "--scripted-mode", "null", "--split", "heldout2",
                                        "--ids", "chat-h2-01,chat-h2-02", "--out", str(target))
            self.assertEqual(code, 0, out)
            result = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(result["split"], "heldout2")
            self.assertEqual(result["task_ids"], ["chat-h2-01", "chat-h2-02"])
            self.assertIn("freeze_heldout2", result)

    def test_run_split_all_excludes_heldout2(self):
        selected = task_mod.load_tasks(split="all")
        self.assertFalse(any(t.id.split("-")[1] == "h2" for t in selected))

    def test_freeze_refuses_to_overwrite_without_force(self):
        code, _, err = self.run_cli("freeze", "--split", "heldout2")
        self.assertEqual(code, 2)
        self.assertIn("already exists", err)


if __name__ == "__main__":
    unittest.main()
