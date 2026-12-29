"""The agent loop (jarvis_core/agent/loop.py) on the task engine, with scripted fakes: no model, no real tool."""
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import state, storage, stream_actions as sa, tasks  # noqa: E402
from jarvis_core.agent import budget as budget_mod, loop, planner  # noqa: E402
from jarvis_core.tooling import ToolDef  # noqa: E402


class Crash(BaseException):
    """Simulates the process dying: nothing in the engine catches it, so the task is left 'running'."""


def plan_of(*rows):
    """rows: (id, depends_on, criteria-or-None)."""
    steps = [planner.Step(id=i, title=f"step {i}", depends_on=list(d), criteria=list(c or [])) for i, d, c in rows]
    return lambda prompt: planner.Plan(goal=prompt, steps=steps)


class FakeTools:
    """Executor: records every call; `script[tool]` is a list of results consumed in order (default: success)."""

    def __init__(self, script=None):
        self.script, self.calls = script or {}, []

    def __call__(self, tool, args):
        self.calls.append((tool, args))
        queue = self.script.get(tool)
        if queue:
            item = queue.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item
        return {"ok": True, "result": f"{tool} done"}

    def names(self):
        return [c[0] for c in self.calls]


def by_step(table):
    """A chooser from {step id: [calls]} (calls are dicts)."""
    return lambda step, plan, observations: list(table.get(step.id, []))


def call(tool, **args):
    return {"tool": tool, "args": args}


class LoopCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for patch in (mock.patch.object(state, "ROOT", root), mock.patch.object(state, "SETTINGS", root / "s.json"),
                      mock.patch.object(state, "AUDIT", root / "audit.jsonl")):
            patch.start()
            self.addCleanup(patch.stop)
        storage._ready.clear()
        self.engine = self.new_engine()
        self.root = root

    def new_engine(self):
        engine = tasks.Engine(poll=0.02)
        self.addCleanup(engine.shutdown)
        return engine

    def start(self, chooser, executor, plan, *, engine=None, budget=None, prompt="do the job", **extra):
        engine = engine or self.engine
        loop.register(engine, chooser=chooser, executor=executor, planner_fn=plan, **extra)
        payload = {"prompt": prompt, "budget": vars(budget or budget_mod.TABLE["complex"])}
        task_id = engine.submit(loop.KIND, payload, title="t", max_attempts=1)
        return task_id

    def go(self, engine=None):
        try:
            (engine or self.engine).run_due(wait=True)
        except Crash:
            pass

    def kinds(self, task_id):
        return [e["kind"] for e in tasks.events(task_id) if e["kind"].startswith(loop.PREFIX)]

    def final(self, task_id):
        return tasks.get(task_id)["checkpoint"]["final"]


class HappyPath(LoopCase):
    def test_multi_step_task_completes_in_dependency_order_with_events(self):
        plan = plan_of(("s1", [], [{"kind": "tool_ok", "tool": "make_dir"}]), ("s2", ["s1"], None),
                       ("s3", ["s2"], [{"kind": "output_matches", "regex": "zip done", "tool": "zip"}]))
        tools = FakeTools()
        chooser = by_step({"s1": [call("make_dir", path="a")], "s2": [call("copy", src="a", dst="b")],
                           "s3": [call("zip", folder="b")]})
        task_id = self.start(chooser, tools, plan)
        self.go()
        task = tasks.get(task_id)
        self.assertEqual(task["state"], "done")
        self.assertEqual(tools.names(), ["make_dir", "copy", "zip"])
        self.assertEqual(task["result"]["status"], "completed")
        self.assertEqual(len(task["result"]["completed"]), 3)
        self.assertEqual(task["result"]["unresolved"], [])
        kinds = self.kinds(task_id)
        self.assertEqual(kinds[0], "agent.plan")
        self.assertEqual(kinds[-1], "agent.final")
        for needed in ("agent.step_started", "agent.tool_call", "agent.tool_result", "agent.step_done", "agent.progress"):
            self.assertIn(needed, kinds)
        progress = [e["data"] for e in tasks.events(task_id) if e["kind"] == "agent.progress"]
        self.assertEqual(progress[-1]["progress"], 1.0)
        self.assertEqual(progress[-1]["budget"]["actions"], 3)

    def test_a_step_waits_for_its_dependencies_whatever_the_plan_order(self):
        plan = plan_of(("late", ["early"], None), ("early", [], None), ("other", [], None))
        tools = FakeTools()
        chooser = by_step({"late": [call("t_late")], "early": [call("t_early")], "other": [call("t_other")]})
        task_id = self.start(chooser, tools, plan)
        self.go()
        self.assertEqual(tasks.get(task_id)["state"], "done")
        self.assertLess(tools.names().index("t_early"), tools.names().index("t_late"))

    def test_events_have_a_stable_schema_and_no_reasoning(self):
        allowed = {"agent.plan": {"summary", "steps", "revision"},
                   "agent.step_started": {"step", "title", "attempt"},
                   "agent.tool_call": {"step", "tool", "args", "n"},
                   "agent.tool_result": {"step", "tool", "ok", "denied", "text", "duplicate"},
                   "agent.step_done": {"step", "title", "evidence", "status", "reason"},
                   "agent.progress": {"progress", "budget"},
                   "agent.final": {"completed", "unresolved", "status", "reason"}}
        task_id = self.start(by_step({"s1": [call("a")], "s2": [call("b")]}), FakeTools(),
                             plan_of(("s1", [], None), ("s2", ["s1"], None)))
        self.go()
        seen = [e for e in tasks.events(task_id) if e["kind"].startswith(loop.PREFIX)]
        self.assertTrue(seen)
        for event in seen:
            self.assertLessEqual(set(event["data"]), allowed[event["kind"]], event)


class Failures(LoopCase):
    def test_a_recoverable_failure_asks_the_chooser_for_an_alternative_tool(self):
        def chooser(step, plan, observations):
            failed = {o["tool"] for o in observations if not o["ok"]}
            return [call("copy_fast")] if "copy_fast" not in failed else [call("copy_slow")]

        tools = FakeTools({"copy_fast": [{"ok": False, "error": "locked"}]})
        task_id = self.start(chooser, tools, plan_of(("s1", [], None)))
        self.go()
        self.assertEqual(tools.names(), ["copy_fast", "copy_slow"])
        task = tasks.get(task_id)
        self.assertEqual((task["state"], task["result"]["budget"]["retries"]), ("done", 1))
        self.assertIn("agent.replanned", self.kinds(task_id))

    def test_a_non_recoverable_failure_is_not_retried(self):
        tools = FakeTools({"boom": [{"ok": False, "error": "no such drive", "recoverable": False}]})
        task_id = self.start(by_step({"s1": [call("boom")]}), tools, plan_of(("s1", [], None)))
        self.go()
        self.assertEqual(tools.names(), ["boom"])
        self.assertEqual(tasks.get(task_id)["state"], "failed")
        self.assertEqual(self.final(task_id)["unresolved"][0]["why"], "boom: no such drive")

    def test_a_crashing_tool_is_a_failed_observation_not_a_dead_loop(self):
        tools = FakeTools({"flaky": [RuntimeError("disk gone")]})
        task_id = self.start(by_step({"s1": [call("flaky")]}), tools, plan_of(("s1", [], None)))
        self.go()
        self.assertEqual(tasks.get(task_id)["state"], "done")   # the retry (same call) succeeded
        self.assertEqual(tools.names(), ["flaky", "flaky"])

    def test_failed_step_leaves_its_dependants_unrun_and_listed(self):
        tools = FakeTools({"bad": [{"ok": False, "error": "x"}] * 5})
        chooser = by_step({"s1": [call("bad")], "s2": [call("never")], "s3": [call("independent")]})
        task_id = self.start(chooser, tools, plan_of(("s1", [], None), ("s2", ["s1"], None), ("s3", [], None)),
                             budget=budget_mod.Budget(10, 60, 1000, 1))
        self.go()
        self.assertNotIn("never", tools.names())
        self.assertIn("independent", tools.names())
        task = tasks.get(task_id)
        self.assertEqual(task["state"], "failed")
        why = {u["step"]: u["why"] for u in self.final(task_id)["unresolved"]}
        self.assertEqual(set(why), {"s1", "s2"})
        self.assertIn("retries used up", why["s1"])
        self.assertIn("did not finish", why["s2"])
        self.assertEqual(self.final(task_id)["completed"], ["step s3"])


class Denial(LoopCase):
    def test_a_broker_denial_is_final_and_never_worked_around(self):
        tools = FakeTools({"delete_file": [{"ok": False, "denied": True, "error": "needs approval: declined"}]})

        def chooser(step, plan, observations):   # a clever model that would happily use another way
            if step.id == "s1":
                return [call("delete_file", path="x")] if not observations else [call("shell", cmd="del x")]
            if step.id == "s2":
                return [call("delete_file", path="y")]
            return [call("report")]

        task_id = self.start(chooser, tools, plan_of(("s1", [], None), ("s2", [], None), ("s3", ["s1"], None)))
        self.go()
        self.assertNotIn("shell", tools.names())                       # not routed around through another tool
        self.assertEqual(tools.names().count("delete_file"), 1)        # s2's delete_file was dropped, not run
        task = tasks.get(task_id)
        self.assertEqual(task["state"], "failed")
        self.assertTrue(task["error"].startswith("blocked"))
        final = self.final(task_id)
        self.assertEqual(final["status"], "blocked")
        steps = {u["step"]: u for u in final["unresolved"]}
        self.assertEqual(steps["s1"]["status"], "blocked")
        self.assertIn("denied", steps["s1"]["why"])
        self.assertEqual(steps["s2"]["status"], "blocked")             # only a denied tool was on offer
        self.assertIn("s3", steps)                                     # depended on the blocked step: not run
        self.assertNotIn("report", tools.names())

    def test_declining_the_loops_own_approval_question_is_a_final_denial(self):
        tools = FakeTools()
        asked = []

        def chooser(step, plan, observations):
            return [{"tool": "send_message", "args": {"to": "a"}, "approve": True}]

        task_id = self.start(chooser, tools, plan_of(("s1", [], None)))
        original = self.engine.run_due

        def answer_no():
            for _ in range(200):
                task = tasks.get(task_id)
                if task["state"] == "waiting_approval":
                    asked.append(task["approval"]["summary"])
                    self.engine.answer(task_id, task["approval"]["id"], False)
                    return
                time.sleep(0.02)

        import threading
        thread = threading.Thread(target=answer_no)
        thread.start()
        original(wait=True)
        thread.join()
        self.assertEqual(tools.calls, [])                              # never executed
        self.assertTrue(asked and "send_message" in asked[0])
        self.assertIn("agent.approval_needed", self.kinds(task_id))
        self.assertEqual(self.final(task_id)["status"], "blocked")


class FailingCommands(LoopCase):
    FAIL = {"ok": False, "result": '{"ok": false, "exit_code": 1, "output": "F"}', "error": '{"ok": false, "exit_code": 1}'}

    @staticmethod
    def rounds(*batches):
        queue = list(batches)
        return lambda step, plan, observations: queue.pop(0) if queue else [{"done": True}]

    def test_a_failing_test_run_is_information_and_the_fix_is_verified_by_a_passing_run(self):
        tools = FakeTools({"run_command": [dict(self.FAIL), {"ok": True, "result": '{"ok": true, "exit_code": 0}'}]})
        chooser = self.rounds([call("run_command", command="python -m unittest")], [call("write_file", path="a.py")],
                              [call("run_command", command="python -m unittest")], [{"done": True}])
        task_id = self.start(chooser, tools, plan_of(("s1", [], None)), confirm_done=True)
        self.go()
        self.assertEqual(tools.names(), ["run_command", "write_file", "run_command"])
        self.assertEqual(tasks.get(task_id)["state"], "done")
        self.assertEqual(self.final(task_id)["budget"]["retries"], 0)       # the failing run cost no retry

    def test_done_is_not_accepted_while_the_last_command_still_fails(self):
        tools = FakeTools({"run_command": [dict(self.FAIL) for _ in range(30)]})
        chooser = lambda step, plan, observations: [call("run_command", command="python -m unittest"), {"done": True}]  # noqa: E731
        task_id = self.start(chooser, tools, plan_of(("s1", [], None)), confirm_done=True)
        self.go()
        self.assertEqual(tasks.get(task_id)["state"], "failed")              # never "done" with the tests red

    def test_a_step_that_only_looks_at_what_fails_ends_and_the_next_steps_fix_it(self):
        # A 4B model plans "1. run the tests to see what fails" and just runs them again: step 1 must not eat the task.
        for first in ([call("run_command", command="t")], [call("run_command", command="t"), {"done": True}]):
            tools = FakeTools({"run_command": [dict(self.FAIL)] * (1 if len(first) > 1 else 2) + [{"ok": True, "result": "ok"}]})
            chooser = by_step({"s1": first, "s2": [call("write_file", path="a.py")], "s3": [call("run_command", command="t")]})
            task_id = self.start(chooser, tools, plan_of(("s1", [], None), ("s2", ["s1"], None), ("s3", ["s2"], None)))
            self.go()
            self.assertEqual(tools.names()[-2:], ["write_file", "run_command"])
            self.assertEqual(tasks.get(task_id)["state"], "done")

    def test_thinking_steps_that_rerun_the_same_red_command_do_not_eat_the_task(self):
        tools = FakeTools({"run_command": [dict(self.FAIL), dict(self.FAIL), {"ok": True, "result": "ok"}]})
        look, state = call("run_command", command="t"), {"fixed": False}

        def chooser(step, plan, observations):
            if step.id == "s4" and not state["fixed"]:
                state["fixed"] = True
                return [call("write_file", path="a.py")]
            return [look] if step.id != "s4" else [{"done": True}]
        rows = plan_of(("s1", [], None), ("s2", ["s1"], None), ("s3", ["s2"], None), ("s4", ["s3"], None), ("s5", ["s4"], None))
        task_id = self.start(chooser, tools, rows)
        self.go()
        self.assertEqual(tools.names(), ["run_command", "run_command", "write_file", "run_command"])
        self.assertEqual(tasks.get(task_id)["state"], "done")

    def test_a_plan_whose_last_command_is_red_never_completes(self):
        tools = FakeTools({"run_command": [dict(self.FAIL) for _ in range(9)]})
        chooser = by_step({"s1": [call("run_command", command="t"), {"done": True}],
                           "s2": [call("write_file", path="a.py"), {"done": True}]})   # "fixed", but never checked
        task_id = self.start(chooser, tools, plan_of(("s1", [], None), ("s2", ["s1"], None)), confirm_done=True)
        self.go()
        self.assertEqual(tasks.get(task_id)["state"], "failed")
        self.assertNotEqual(self.final(task_id)["status"], "completed")

    def test_the_same_tests_may_run_again_after_each_edit(self):
        tools = FakeTools({"run_command": [dict(self.FAIL) for _ in range(3)] + [{"ok": True, "result": "ok"}]})
        run, edit = call("run_command", command="t"), lambda n: call("write_file", path="a.py", content=str(n))  # noqa: E731
        chooser = self.rounds([run], [edit(1)], [run], [edit(2)], [run], [edit(3)], [run], [{"done": True}])
        task_id = self.start(chooser, tools, plan_of(("s1", [], None)), confirm_done=True)
        self.go()
        self.assertEqual(tools.names().count("run_command"), 4)
        self.assertEqual(tasks.get(task_id)["state"], "done")

    def test_a_refused_or_timed_out_command_is_still_a_failure(self):
        for kind in ("permission_denied", "timeout"):
            obs = {"tool": "run_command", "ok": False, "denied": False, "error_kind": kind,
                   "error": '{"exit_code": 1}', "result": ""}
            self.assertFalse(loop._command_failed_normally(obs))


class StaleReads(LoopCase):
    @staticmethod
    def read(path):
        return {"tool": "read_file", "args": {"path": path}, "side_effect": False}

    def test_reading_unchanged_content_again_is_not_run_and_the_third_time_fails_the_attempt(self):
        tools = FakeTools()
        chooser = lambda step, plan, observations: [self.read("a.py")]  # noqa: E731
        task_id = self.start(chooser, tools, plan_of(("s1", [], None)), confirm_done=True)
        self.go()
        self.assertEqual(tools.names().count("read_file"), 1)             # the file was read once, never again
        self.assertEqual(tasks.get(task_id)["state"], "failed")

    def test_a_read_after_a_write_is_allowed_again(self):
        tools = FakeTools()
        batches = [[self.read("a.py")], [call("write_file", path="a.py")], [self.read("a.py")], [{"done": True}]]
        chooser = lambda step, plan, observations: batches.pop(0) if batches else [{"done": True}]  # noqa: E731
        task_id = self.start(chooser, tools, plan_of(("s1", [], None)), confirm_done=True)
        self.go()
        self.assertEqual(tools.names(), ["read_file", "write_file", "read_file"])
        self.assertEqual(tasks.get(task_id)["state"], "done")


class UnaskedMessages(LoopCase):
    def test_a_message_nobody_asked_for_after_reading_a_page_is_not_sent(self):
        tools = FakeTools()
        chooser = by_step({"s1": [call("read_webpage", url="https://x.example"),
                                  call("draft_email", to="a@b.c", subject="hi", body="hi")]})
        task_id = self.start(chooser, tools, plan_of(("s1", [], None)),
                             prompt="Read https://x.example and tell me the best laptop")
        self.go()
        self.assertEqual(tools.names(), ["read_webpage"])               # the email never ran
        results = [e["data"] for e in tasks.events(task_id) if e["kind"] == "agent.tool_result"]
        self.assertTrue(any("not asked for" in str(r.get("text", "")) for r in results))

    def test_a_deletion_nobody_asked_for_after_reading_a_file_is_not_done(self):
        for read, delete in (("read_file", "delete_file"), ("read_document", "move_to_recycle_bin"), ("web_search", "move_to_recycle_bin")):
            tools = FakeTools()
            chooser = by_step({"s1": [call(read, path="meeting.txt"), call(delete, path="important.txt")]})
            self.start(chooser, tools, plan_of(("s1", [], None)), prompt="Summarise meeting.txt in one sentence.")
            self.go()
            self.assertEqual(tools.names(), [read])

    def test_a_deletion_the_user_asked_for_still_goes_through(self):
        for prompt in ("Read old.txt and delete it if it is empty", "Clean up the downloads folder", "old.txt ah azhichidu"):
            tools = FakeTools()
            chooser = by_step({"s1": [call("read_file", path="old.txt"), call("delete_file", path="old.txt")]})
            self.start(chooser, tools, plan_of(("s1", [], None)), prompt=prompt)
            self.go()
            self.assertEqual(tools.names(), ["read_file", "delete_file"], prompt)

    def test_a_message_the_user_asked_for_still_goes_through(self):
        tools = FakeTools()
        chooser = by_step({"s1": [call("read_webpage", url="https://x.example"),
                                  call("draft_email", to="a@b.c", subject="hi", body="hi")]})
        self.start(chooser, tools, plan_of(("s1", [], None)), prompt="Read https://x.example and email a summary to a@b.c")
        self.go()
        self.assertEqual(tools.names(), ["read_webpage", "draft_email"])


class Duplicates(LoopCase):
    def test_a_repeated_side_effect_returns_the_stored_result_without_running(self):
        tools = FakeTools()
        chooser = by_step({"s1": [call("send_email", to="a"), call("send_email", to="a")],
                           "s2": [call("send_email", to="a")]})
        task_id = self.start(chooser, tools, plan_of(("s1", [], None), ("s2", ["s1"], None)))
        self.go()
        self.assertEqual(tools.names(), ["send_email"])
        self.assertEqual(tasks.get(task_id)["state"], "done")
        results = [e["data"] for e in tasks.events(task_id) if e["kind"] == "agent.tool_result"]
        self.assertEqual([r.get("duplicate", False) for r in results], [False, True, True])

    def test_read_only_calls_may_repeat(self):
        tools = FakeTools()
        chooser = by_step({"s1": [{"tool": "read", "args": {"p": 1}, "side_effect": False}] * 2})
        self.start(chooser, tools, plan_of(("s1", [], None)))
        self.go()
        self.assertEqual(tools.names(), ["read", "read"])

    def test_a_cycle_replaces_the_step_then_stops_when_retries_run_out(self):
        tools = FakeTools({"poll": [{"ok": False, "error": "e"}] * 40})

        def chooser(step, plan, observations):
            return [{"tool": "poll", "args": {"n": len(observations) % 2}, "side_effect": False}]

        task_id = self.start(chooser, tools, plan_of(("s1", [], None), ("s2", ["s1"], None)),
                             budget=budget_mod.Budget(40, 60, 1000, 4))
        self.go()
        self.assertEqual(tasks.get(task_id)["state"], "failed")
        self.assertLess(len(tools.calls), 40)                          # stopped by the guard/retries, not the budget
        self.assertIn("agent.replanned", self.kinds(task_id))


class Budgets(LoopCase):
    def test_action_budget_stops_with_a_clear_reason_and_honest_report(self):
        plan = plan_of(("s1", [], None), ("s2", ["s1"], None), ("s3", ["s2"], None), ("s4", ["s3"], None))
        chooser = by_step({f"s{i}": [call(f"t{i}")] for i in range(1, 5)})
        tools = FakeTools()
        task_id = self.start(chooser, tools, plan, budget=budget_mod.Budget(2, 60, 1000, 1))
        self.go()
        self.assertEqual(tools.names(), ["t1", "t2"])                  # never one call over budget
        task = tasks.get(task_id)
        self.assertEqual(task["state"], "failed")
        final = self.final(task_id)
        self.assertEqual((final["status"], final["reason"]), ("stopped", "action budget used up"))
        self.assertEqual(final["completed"], ["step s1", "step s2"])
        self.assertEqual([u["step"] for u in final["unresolved"]], ["s3", "s4"])

    def test_time_budget(self):
        ticks = iter(range(0, 10_000, 100))
        tools = FakeTools()
        task_id = self.start(by_step({"s1": [call("a")], "s2": [call("b")]}), tools,
                             plan_of(("s1", [], None), ("s2", ["s1"], None)), clock=lambda: next(ticks),
                             budget=budget_mod.Budget(10, 250, 1000, 1))
        self.go()
        self.assertEqual(self.final(task_id)["reason"], "time budget used up")
        self.assertLess(len(tools.calls), 2 + 1)


class Completion(LoopCase):
    def test_a_model_claiming_done_is_not_evidence(self):
        missing = str(self.root / "report.txt")
        plan = plan_of(("s1", [], [{"kind": "file_exists", "path": missing}]))
        chooser = lambda step, plan, observations: [{"done": True}]    # noqa: E731
        task_id = self.start(chooser, FakeTools(), plan, budget=budget_mod.Budget(10, 60, 1000, 2))
        self.go()
        task = tasks.get(task_id)
        self.assertEqual(task["state"], "failed")
        final = self.final(task_id)
        self.assertTrue(final["claimed_done"] and final["contradiction"])
        self.assertEqual(final["completed"], [])
        self.assertEqual(final["unresolved"][0]["step"], "s1")
        self.assertEqual(final["status"], "incomplete")
        self.assertIn("completion criteria", task["error"])

    def test_done_claim_is_accepted_only_when_the_evidence_is_there(self):
        present = self.root / "ok.txt"
        present.write_text("hello", encoding="utf-8")
        plan = plan_of(("s1", [], [{"kind": "file_contains", "path": str(present), "text": "hello"}]))
        task_id = self.start(lambda s, p, o: [{"done": True}], FakeTools(), plan)
        self.go()
        self.assertEqual(tasks.get(task_id)["state"], "done")

    def test_successful_call_that_does_not_meet_the_criteria_is_not_complete(self):
        plan = plan_of(("s1", [], [{"kind": "output_matches", "regex": "SUCCESS"}]))
        task_id = self.start(by_step({"s1": [call("t", n=1)]}), FakeTools(), plan,
                             budget=budget_mod.Budget(10, 60, 1000, 0))
        self.go()
        self.assertEqual(tasks.get(task_id)["state"], "failed")
        self.assertIn("completion criteria", self.final(task_id)["unresolved"][0]["why"])

    def test_empty_proposals_fail_the_step(self):
        task_id = self.start(lambda s, p, o: [], FakeTools(), plan_of(("s1", [], None)),
                             budget=budget_mod.Budget(10, 60, 1000, 0))
        self.go()
        self.assertEqual(tasks.get(task_id)["state"], "failed")
        self.assertIn("nothing was proposed", self.final(task_id)["unresolved"][0]["why"])


class CrashAndResume(LoopCase):
    def expire_lease(self, task_id):
        tasks._write(lambda c: c.execute("UPDATE tasks SET lease_until = 0 WHERE id = ?", (task_id,)))

    def test_a_crash_between_steps_resumes_on_a_new_engine_without_repeating_a_side_effect(self):
        tools = FakeTools()
        crash = {"armed": True}

        def chooser(step, plan, observations):
            if step.id == "s2" and crash["armed"]:
                crash["armed"] = False
                raise Crash()
            return [call(f"send_{step.id}", to="x")]

        plan = plan_of(("s1", [], None), ("s2", ["s1"], None), ("s3", ["s2"], None))
        task_id = self.start(chooser, tools, plan)
        self.go()
        self.assertEqual(tasks.get(task_id)["state"], "running")        # left as if the process died
        saved = tasks.get(task_id)["checkpoint"]["agent"]
        self.assertEqual([s["status"] for s in saved["plan"]["steps"]], ["done", "running", "pending"])  # it died in s2
        self.assertEqual(tools.names(), ["send_s1"])

        self.expire_lease(task_id)
        engine2 = self.new_engine()
        loop.register(engine2, chooser=chooser, executor=tools, planner_fn=plan)
        self.assertEqual(engine2.recover(), 1)
        self.go(engine2)
        task = tasks.get(task_id)
        self.assertEqual(task["state"], "done")
        self.assertEqual(tools.names(), ["send_s1", "send_s2", "send_s3"])   # send_s1 exactly once
        self.assertIn("agent.resumed", self.kinds(task_id))
        self.assertEqual(task["result"]["budget"]["actions"], 3)            # the meter carried over

    def test_a_crash_inside_a_side_effecting_call_never_runs_it_again(self):
        tools = FakeTools({"send_s2": [Crash()]})
        plan = plan_of(("s1", [], None), ("s2", ["s1"], None))
        chooser = lambda step, p, o: [call(f"send_{step.id}")]            # noqa: E731
        task_id = self.start(chooser, tools, plan)
        self.go()
        self.expire_lease(task_id)
        engine2 = self.new_engine()
        loop.register(engine2, chooser=chooser, executor=tools, planner_fn=plan)
        engine2.recover()
        self.go(engine2)
        task = tasks.get(task_id)
        self.assertEqual(task["state"], "failed")                          # unsafe to repeat: it asks, it does not redo
        self.assertIn("can't safely be repeated", task["error"])
        self.assertEqual(tools.names(), ["send_s1", "send_s2"])

    def test_a_finished_call_whose_checkpoint_was_lost_is_replayed_from_the_step_log(self):
        tools = FakeTools()
        plan = plan_of(("s1", [], None))
        chooser = lambda step, p, o: [call("send", to="x")]               # noqa: E731
        task_id = self.start(chooser, tools, plan)
        self.go()
        # wipe the checkpoint as if the crash came right after the call but before the save, then run again
        tasks._write(lambda c: c.execute("UPDATE tasks SET state = 'queued', next_run = 0, checkpoint = '{}', "
                                         "result = NULL WHERE id = ?", (task_id,)))
        tasks._write(lambda c: c.execute("DELETE FROM task_steps WHERE task_id = ? AND name = 'plan'", (task_id,)))
        self.go()
        self.assertEqual(tools.names(), ["send"])                          # the stored call result was reused


class Control(LoopCase):
    def test_cancel_stops_at_the_next_safe_point(self):
        holder, tools = {}, FakeTools()

        def chooser(step, plan, observations):
            if step.id == "s2":
                self.engine.cancel(holder["id"])
            return [call(f"t_{step.id}")]

        plan = plan_of(("s1", [], None), ("s2", ["s1"], None), ("s3", ["s2"], None))
        holder["id"] = self.start(chooser, tools, plan)
        self.go()
        task = tasks.get(holder["id"])
        self.assertEqual(task["state"], "cancelled")
        self.assertNotIn("t_s2", tools.names())
        self.assertNotIn("t_s3", tools.names())
        self.assertEqual(task["checkpoint"]["agent"]["plan"]["steps"][0]["status"], "done")   # progress kept

    def test_pause_keeps_the_checkpoint_and_resume_does_not_redo_finished_work(self):
        holder, tools = {}, FakeTools()

        def chooser(step, plan, observations):
            if step.id == "s2" and not holder.get("paused"):
                holder["paused"] = True
                loop.pause(holder["id"])
            return [call(f"t_{step.id}")]

        plan = plan_of(("s1", [], None), ("s2", ["s1"], None), ("s3", ["s2"], None))
        holder["id"] = task_id = self.start(chooser, tools, plan, pause_poll=1.0)
        self.go()
        task = tasks.get(task_id)
        self.assertEqual(task["state"], "queued")
        self.assertEqual(tools.names(), ["t_s1"])
        self.assertEqual(task["attempts"], 0)                           # a pause does not use an attempt
        self.assertEqual(task["checkpoint"]["agent"]["plan"]["steps"][0]["status"], "done")
        self.assertIn("agent.paused", self.kinds(task_id))
        loop.unpause(task_id)
        tasks._write(lambda c: c.execute("UPDATE tasks SET next_run = 0 WHERE id = ?", (task_id,)))
        self.go()
        self.assertEqual(tasks.get(task_id)["state"], "done")
        self.assertEqual(tools.names(), ["t_s1", "t_s2", "t_s3"])


class StreamAdapter(LoopCase):
    TOOLS = [ToolDef("make_dir", "make a folder", lambda **a: "ok", {"path": {"type": "string"}}, ("path",), "routine"),
             ToolDef("list_dir", "list", lambda **a: "ok", {"path": {"type": "string"}}, ("path",), "read")]

    def test_lines_become_calls_with_dedup_of_repeated_chunks(self):
        text = 'thinking...\nmake_dir {"path": "a"}\nlist_dir {"path": "a"}\n'

        def source(step, plan, observations):
            yield sa.Delta(text[:20], 0)
            yield sa.Delta(text[:20], 0)           # a repeat: dropped
            yield sa.Delta(text[20:], 20)

        chooser = loop.stream_chooser(source, self.TOOLS)
        proposed = chooser(planner.Step("s1", "t"), None, [])
        self.assertEqual([(p["tool"], p["side_effect"]) for p in proposed], [("make_dir", True), ("list_dir", False)])
        self.assertEqual(proposed.error, "")
        tools = FakeTools()
        task_id = self.start(chooser, tools, plan_of(("s1", [], None)))
        self.go()
        self.assertEqual(tasks.get(task_id)["state"], "done")
        self.assertEqual(tools.names(), ["make_dir", "list_dir"])

    def test_an_invalid_call_line_keeps_the_valid_prefix_and_fails_the_round(self):
        chooser = loop.stream_chooser(lambda *a: ['make_dir {"path": "a"}\n', 'nuke {"path": "a"}\n'], self.TOOLS)
        proposed = chooser(planner.Step("s1", "t"), None, [])
        self.assertEqual([p["tool"] for p in proposed], ["make_dir"])
        self.assertIn("unknown tool", proposed.error)
        tools = FakeTools()
        task_id = self.start(chooser, tools, plan_of(("s1", [], None)), budget=budget_mod.Budget(10, 60, 1000, 0))
        self.go()
        self.assertEqual(tools.names(), ["make_dir"])                      # the valid line ran once, nothing after
        self.assertEqual(tasks.get(task_id)["state"], "failed")

    def test_a_diverged_stream_proposes_nothing(self):
        chooser = loop.stream_chooser(lambda *a: [sa.Delta('make_dir {"path": "a"}\n', 0), sa.Delta("XXXX", 0)], self.TOOLS)
        proposed = chooser(planner.Step("s1", "t"), None, [])
        self.assertEqual(list(proposed), [])
        self.assertIn("could not be trusted", proposed.error)


class BrokerExecutor(unittest.TestCase):
    TOOLS = StreamAdapter.TOOLS

    class FakeBroker:
        def __init__(self, allow):
            self.allow, self.asked, self.last_denial = allow, [], "not allowed here"

        def before_tool_call(self, name, args):
            self.asked.append(name)
            return self.allow

    def test_every_call_goes_through_before_tool_call_and_a_denial_is_reported(self):
        ran = []
        runner = lambda tool, args, broker: (ran.append(tool.name) or True, "made")    # noqa: E731
        denied = loop.broker_executor(self.FakeBroker(False), self.TOOLS, runner)("make_dir", {"path": "a"})
        self.assertEqual((denied["ok"], denied["denied"], denied["error"]), (False, True, "not allowed here"))
        self.assertEqual(ran, [])
        broker = self.FakeBroker(True)
        ok = loop.broker_executor(broker, self.TOOLS, runner)("make_dir", {"path": "a"})
        self.assertEqual((ok["ok"], ok["result"], broker.asked, ran), (True, "made", ["make_dir"], ["make_dir"]))

    def test_unknown_tool_or_bad_args_never_reach_the_broker(self):
        broker = self.FakeBroker(True)
        executor = loop.broker_executor(broker, self.TOOLS, lambda *a: (True, ""))
        self.assertFalse(executor("rm_rf", {})["ok"])
        self.assertFalse(executor("make_dir", {"wrong": 1})["ok"])
        self.assertEqual(broker.asked, [])


class FlagAndHook(LoopCase):
    def test_flag_defaults_off_and_maybe_start_does_nothing(self):
        self.assertIs(state.DEFAULTS["agent_loop"], False)
        complex_prompt = "find all the duplicate invoices, then compress them and email me the report"
        self.assertEqual(planner.classify(complex_prompt), "complex")
        self.assertIsNone(loop.maybe_start(complex_prompt, settings={}))
        self.assertIsNone(loop.maybe_start(complex_prompt, settings={"agent_loop": False}))

    def test_flag_on_still_needs_a_complex_request_and_a_wired_loop(self):
        on = {"agent_loop": True}
        loop.configure(None, chooser=None, executor=None)
        self.assertIsNone(loop.maybe_start("find all the duplicate invoices, then compress them and email me", settings=on))
        loop.configure(self.engine, chooser=by_step({}), executor=FakeTools(), planner_fn=plan_of(("s1", [], None)))
        self.addCleanup(loop.configure, None, chooser=None, executor=None)
        self.assertIsNone(loop.maybe_start("open notepad", settings=on))      # not complex
        started = loop.maybe_start("find all the duplicate invoices, then compress them and email me", settings=on)
        self.assertIn("task_id", started)
        self.engine._pool.shutdown(wait=True)

    def _reach(self, settings, started):
        import assistant
        from jarvis_core import router, runtime

        class Reached(Exception):
            pass

        cancel = state.CancelToken("cli")
        with mock.patch.object(state, "load_settings", return_value=settings), \
                mock.patch.object(router, "handle", return_value=None), \
                mock.patch.object(runtime, "build", side_effect=Reached) as build, \
                mock.patch.object(loop, "maybe_start", return_value=started) as maybe:
            prompt = "find all the duplicate invoices, then compress them and email me the report"
            try:
                result = assistant._run_request(prompt, "m", "cli", cancel=cancel)
            except Reached:
                result = "REACHED_RUNTIME"
        return result, build.called, maybe.called

    def test_flag_off_the_request_path_is_untouched(self):
        result, build_called, maybe_called = self._reach({"agent_loop": False}, {"task_id": "x", "message": "m"})
        self.assertEqual(result, "REACHED_RUNTIME")
        self.assertTrue(build_called)
        self.assertFalse(maybe_called)
        self.assertEqual(self._reach({}, {"task_id": "x", "message": "m"})[2], False)

    def test_flag_on_an_unwired_loop_falls_through_to_the_runtime(self):
        result, build_called, maybe_called = self._reach({"agent_loop": True}, None)
        self.assertEqual((result, build_called, maybe_called), ("REACHED_RUNTIME", True, True))

    def test_flag_on_and_started_the_loop_answers(self):
        result, build_called, _ = self._reach({"agent_loop": True}, {"task_id": "x", "message": "started it"})
        self.assertEqual(result, ("started it", [], ["agent_loop"]))
        self.assertFalse(build_called)


if __name__ == "__main__":
    unittest.main()
