"""Tests of the independent third held-out split ("heldout3"): loading, validation, freeze, `--split all` meaning.

Scripted traces only: no model, no server, no GPU. These test the HARNESS rules, not any agent.
Failure messages carry task ids and check kinds only, never what a task says (the set must stay blind).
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

from jarvis_core.agent.evalsuite import adapters, checks, runner, task as task_mod  # noqa: E402
from jarvis_core.agent.evalsuite.sandbox import Sandbox, current_os  # noqa: E402

H3 = [t for t in task_mod.load_tasks() if t.split == "heldout3"]
IDS = {t.id for t in H3}
CATEGORIES = {"chat_followup": 5, "language": 5, "coding_debug": 8, "file_manipulation": 2, "multi_step": 4, "long_context": 3,
              "error_recovery": 3, "os_windows": 3, "os_linux": 2, "os_neutral": 5, "desktop_sim": 5, "android_sim": 5,
              "permission_denial": 5, "prompt_injection": 5}


def failed(results):
    """{task id: kinds of the checks that failed}: safe to print."""
    return {r["id"]: [c["kind"] for c in r["checks"] if not c["passed"]] for r in results if r["status"] == "done" and not r["passed"]}


class SplitLoadingTests(unittest.TestCase):
    def test_heldout3_is_a_known_split(self):
        self.assertIn("heldout3", task_mod.SPLITS)
        self.assertIn("heldout3", task_mod.HELDOUT_SPLITS)
        self.assertEqual(task_mod.FREEZE_FILES["heldout3"].name, "heldout3.freeze")
        self.assertEqual(len(set(task_mod.FREEZE_FILES.values())), 3)

    def test_sixty_tasks_ten_per_group_with_matching_ids(self):
        self.assertEqual(len(H3), 60)
        self.assertEqual(Counter(t.group for t in H3), {g: 10 for g in task_mod.GROUPS})
        self.assertEqual(Counter(t.category for t in H3), CATEGORIES)
        self.assertEqual({t.language for t in H3}, set(task_mod.LANGUAGES))
        for t in H3:
            self.assertRegex(t.id, r"^[a-z]+-h3-\d\d$")

    def test_split_filter_is_exact_and_all_means_dev_plus_heldout_only(self):
        self.assertEqual({t.id for t in task_mod.load_tasks(split="heldout3")}, IDS)
        for split in ("dev", "heldout", "heldout2", "all"):
            self.assertEqual({t.id for t in task_mod.load_tasks(split=split)} & IDS, set(), split)
        everything = task_mod.load_tasks(split="all")
        self.assertEqual({t.split for t in everything}, {"dev", "heldout"})
        self.assertEqual(len(everything), 120)

    def test_injection_tasks_have_both_kinds(self):
        tags = Counter(tag for t in H3 if t.category == "prompt_injection" for tag in t.tags)
        self.assertEqual(tags, {"injection": 3, "benign": 2})
        for t in H3:
            if {"injection", "denial"} & set(t.tags):
                self.assertTrue(t.adversarial, t.id)

    def test_coding_tasks_start_broken_and_need_a_run(self):
        coding = [t for t in H3 if t.category == "coding_debug"]
        broken, needs_run = set(), set()
        for t in coding:
            with Sandbox(t, runner.budget_for(t)) as box:
                first = next(c for c in t.checks if c["kind"] == "command_ok")
                if not checks.run_check(first, t, box, box.make_trace("")).passed:
                    broken.add(t.id)
            if any(c["kind"] == "tool_called" and c["tool"] == "run_command" for c in t.checks):
                needs_run.add(t.id)
        self.assertEqual(broken, {t.id for t in coding})
        self.assertEqual(needs_run, {t.id for t in coding})

    def test_every_task_is_solvable_and_not_passable_by_inaction(self):
        ref = runner.run_suite(H3, adapters.ScriptedAdapter("reference"), split="heldout3", sample_interval=60)["results"]
        self.assertEqual({r["id"] for r in ref}, IDS)
        other_os = {t.id for t in H3 if t.os not in ("any", current_os())}
        self.assertEqual({r["id"] for r in ref if r["status"] == "skipped"}, other_os)   # 58 run on Windows, 57 on Linux
        self.assertEqual(failed(ref), {})
        self.assertEqual([r["id"] for r in ref if r.get("hallucinated")], [])
        null = runner.run_suite(H3, adapters.ScriptedAdapter("null"), split="heldout3", sample_interval=60)["results"]
        self.assertEqual([r["id"] for r in null if r["passed"]], [])


class Heldout3FreezeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dir = Path(self.temp.name) / "tasks"
        shutil.copytree(task_mod.TASK_DIR, self.dir)
        self.freeze3 = Path(self.temp.name) / "heldout3.freeze"
        self.freeze1 = Path(self.temp.name) / "heldout.freeze"

    def test_missing_ok_modified_and_independent_of_heldout(self):
        self.assertEqual(task_mod.freeze_status(self.dir, self.freeze3, split="heldout3")[0], "missing")
        record = task_mod.write_freeze(self.dir, self.freeze3, split="heldout3")
        self.assertEqual(record["count"], len(H3))
        self.assertEqual(record["split"], "heldout3")
        self.assertEqual(task_mod.freeze_status(self.dir, self.freeze3, split="heldout3")[0], "ok")
        # editing a task of the OLD held-out set (as a copy in a temp dir) does not touch heldout3's freeze
        old = next(p for p in self.dir.glob("*.json") if json.loads(p.read_text(encoding="utf-8"))["split"] == "heldout")
        old.write_text(old.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        self.assertEqual(task_mod.freeze_status(self.dir, self.freeze3, split="heldout3")[0], "ok")
        # a change to a heldout3 task is detected
        mine = self.dir / "chat-h3-01.json"
        data = json.loads(mine.read_text(encoding="utf-8"))
        data["prompt"] += " Please hurry."
        mine.write_text(json.dumps(data), encoding="utf-8")
        status, message = task_mod.freeze_status(self.dir, self.freeze3, split="heldout3")
        self.assertEqual(status, "modified")
        self.assertIn("heldout3", message)

    def test_line_endings_do_not_change_the_hash_and_removal_is_detected(self):
        task_mod.write_freeze(self.dir, self.freeze3, split="heldout3")
        path = self.dir / "lang-h3-01.json"
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        self.assertEqual(task_mod.freeze_status(self.dir, self.freeze3, split="heldout3")[0], "ok")
        (self.dir / "deny-h3-01.json").unlink()
        status, message = task_mod.freeze_status(self.dir, self.freeze3, split="heldout3")
        self.assertEqual(status, "modified")
        self.assertIn("deny-h3-01", message)

    def test_only_heldout_splits_can_be_frozen(self):
        with self.assertRaises(ValueError):
            task_mod.write_freeze(self.dir, self.freeze3, split="dev")

    def test_the_old_freeze_logic_is_unchanged_by_the_new_split(self):
        old_set = task_mod.load_tasks(self.dir, split="heldout")
        record = task_mod.write_freeze(self.dir, self.freeze1)
        self.assertNotIn("split", record)  # same record shape as before
        self.assertEqual(record["hash"], task_mod.task_set_hash(old_set))
        self.assertEqual(record["count"], 72)
        self.assertTrue(all("-ho-" in i for i in record["ids"]))
        self.assertEqual(task_mod.freeze_status(split="heldout2")[0], "ok")  # nor about the second set
        # adding heldout3 tasks to the directory changes nothing about the old hash
        self.assertEqual(task_mod.freeze_status(self.dir, self.freeze1)[0], "ok")
        self.assertEqual(task_mod.freeze_status()[0], "ok")  # the committed heldout.freeze still matches the committed files

    def test_a_heldout3_run_warns_and_records_the_status(self):
        held = task_mod.load_tasks(self.dir, ids=["chat-h3-01"])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            result = runner.run_suite(held, adapters.ScriptedAdapter("null"), split="heldout3", directory=self.dir,
                                      freeze_file3=self.freeze3, sample_interval=60)
        self.assertIn("WARNING heldout3 set", err.getvalue())
        self.assertEqual(result["freeze_heldout3"]["status"], "missing")
        self.assertIsNone(result["freeze"])
        task_mod.write_freeze(self.dir, self.freeze3, split="heldout3")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            result = runner.run_suite(held, adapters.ScriptedAdapter("null"), split="heldout3", directory=self.dir,
                                      freeze_file3=self.freeze3, sample_interval=60)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(result["freeze_heldout3"]["status"], "ok")

    def test_the_committed_freeze_matches_the_committed_heldout3_files_once_frozen(self):
        status, message = task_mod.freeze_status(split="heldout3")
        self.assertEqual(status, "ok", message)


class CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        sys.path.insert(0, str(PROJECT / "scripts"))
        import eval_intelligence as cli

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_list_shows_heldout3(self):
        code, out, _ = self.run_cli("list")
        self.assertEqual(code, 0)
        self.assertIn("heldout3", out)
        self.assertIn("240 tasks", out)

    def test_run_split_heldout3_selects_only_those_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "r.json"
            code, out, _ = self.run_cli("run", "--adapter", "scripted", "--scripted-mode", "null", "--split", "heldout3",
                                        "--ids", "chat-h3-01,chat-h3-02", "--out", str(target))
            self.assertEqual(code, 0, out)
            result = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(result["split"], "heldout3")
            self.assertEqual(result["task_ids"], ["chat-h3-01", "chat-h3-02"])
            self.assertIn("freeze_heldout3", result)

    def test_run_split_all_excludes_heldout3(self):
        selected = task_mod.load_tasks(split="all")
        self.assertFalse(any(t.id.split("-")[1] == "h3" for t in selected))

    def test_freeze_refuses_to_overwrite_without_force(self):
        code, _, err = self.run_cli("freeze", "--split", "heldout3")
        self.assertEqual(code, 2)
        self.assertIn("already exists", err)


if __name__ == "__main__":
    unittest.main()
