import os
import tempfile
import unittest

from jarvis_core.agent import budget, guard, planner, verifier


class BudgetTests(unittest.TestCase):
    def test_every_class_is_bounded_and_complex_gets_more(self):
        for name in budget.TABLE:
            b = budget.for_complexity(name)
            for f in budget.FIELDS:
                self.assertLessEqual(getattr(b, f), getattr(budget.HARD_MAX, f))
        self.assertGreater(budget.for_complexity("complex").actions, budget.for_complexity("simple").actions)
        self.assertGreater(budget.for_complexity("complex").actions, 12)

    def test_settings_override_is_clamped_and_validated(self):
        s = {"agent_budget": {"complex": {"actions": 10**9, "tokens": -5, "retries": "x", "wall_seconds": 90}}}
        b = budget.for_complexity("complex", s)
        self.assertEqual(b.actions, budget.HARD_MAX.actions)
        self.assertEqual(b.tokens, budget.TABLE["complex"].tokens)
        self.assertEqual(b.retries, budget.TABLE["complex"].retries)
        self.assertEqual(b.wall_seconds, 90)

    def test_meter_stops_on_each_limit(self):
        now = [0.0]
        m = budget.Meter(budget.Budget(actions=2, wall_seconds=10, tokens=100, retries=1), clock=lambda: now[0])
        self.assertIsNone(m.exhausted())
        m.spend(actions=3)
        self.assertIn("action", m.exhausted())
        m = budget.Meter(budget.Budget(actions=9, wall_seconds=10, tokens=100, retries=1), clock=lambda: now[0])
        m.spend(tokens=101)
        self.assertIn("token", m.exhausted())
        m = budget.Meter(budget.Budget(actions=9, wall_seconds=10, tokens=100, retries=1), clock=lambda: now[0])
        now[0] = 11
        self.assertIn("time", m.exhausted())
        self.assertTrue(m.retry())
        self.assertFalse(m.retry())


class PlannerTests(unittest.TestCase):
    def test_classify(self):
        cases = {"hi, how are you": "chat", "tell me a joke about printers": "chat", "what time is it": "instant",
                 "volume down": "instant", "open notepad": "simple", "open chrome and search for cheap flights": "complex",
                 "find the duplicate photos in Pictures, move them to a Duplicates folder and write me a report": "complex",
                 "fix the failing test, run the suite, then commit and push": "complex",
                 "ஒலியைக் குறை": "simple", "nenga enaku oru file open pannunga": "simple", "": "chat",
                 # "...and tell me X" says how to report back: it is not a second action
                 "Read C:/x/notes.txt and tell me what is on its second line.": "simple",
                 "open chrome and then search for cats and tell me the first result": "complex"}
        for prompt, want in cases.items():
            with self.subTest(prompt=prompt):
                self.assertEqual(planner.classify(prompt), want)

    def test_outline_is_a_chain_with_dependencies(self):
        plan = planner.outline("open the Downloads folder, then find the biggest files and delete the old ones")
        self.assertGreaterEqual(len(plan.steps), 2)
        self.assertEqual(plan.steps[0].depends_on, [])
        self.assertEqual(plan.steps[1].depends_on, ["s1"])
        self.assertEqual([s.id for s in plan.ready()], ["s1"])

    def test_dependencies_progress_and_stuck(self):
        plan = planner.Plan("g", [planner.Step("a", "A"), planner.Step("b", "B", depends_on=["a"])])
        self.assertEqual([s.id for s in plan.ready()], ["a"])
        plan.mark("a", "running")
        self.assertEqual(plan.step("a").attempts, 1)
        plan.mark("a", "failed")
        self.assertTrue(plan.stuck())   # b waits on a failed step
        plan.mark("a", "done")
        self.assertEqual([s.id for s in plan.ready()], ["b"])
        plan.mark("b", "done")
        self.assertTrue(plan.finished())
        self.assertEqual(plan.progress(), 1.0)

    def test_revise_validates_and_keeps_old_plan_on_error(self):
        plan = planner.Plan("g", [planner.Step("a", "A")])
        plan.revise(add=[planner.Step("b", "B", depends_on=["a"])], skip=["a"], reason="use another tool")
        self.assertEqual(plan.revision, 1)
        self.assertEqual(plan.step("a").status, "skipped")
        with self.assertRaises(ValueError):
            plan.revise(add=[planner.Step("c", "C", depends_on=["nope"])])
        with self.assertRaises(ValueError):
            plan.revise(add=[planner.Step("b", "again")])
        self.assertEqual(len(plan.steps), 2)
        self.assertEqual(plan.revision, 1)

    def test_cycles_are_rejected(self):
        with self.assertRaises(ValueError):
            planner.Plan.from_dict({"goal": "g", "steps": [{"id": "a", "title": "A", "depends_on": ["b"]},
                                                           {"id": "b", "title": "B", "depends_on": ["a"]}]})

    def test_round_trip_through_a_checkpoint(self):
        plan = planner.outline("open notepad and type hello")
        plan.mark("s1", "done")
        again = planner.Plan.from_dict(plan.to_dict())
        self.assertEqual(again.to_dict(), plan.to_dict())

    def test_parse_plan_validates_model_output(self):
        tools = ["write_file", "open_app"]
        good = '{"steps":[{"id":"s1","title":"Open","tools":["open_app","made_up"]},{"id":"s2","title":"Write","depends_on":["s1"]}]}'
        plan = planner.parse_plan("Sure!\n" + good, "open and write", tools)
        self.assertEqual(plan.step("s1").tools, ["open_app"])   # an invented tool is dropped
        for bad in ("no json", "{}", '{"steps":[]}', '{"steps":[{"id":"a","title":"x","depends_on":["a"]}]}',
                    '{"steps":[{"title":"missing id"}]}'):
            self.assertIsNone(planner.parse_plan(bad, "x", tools))

    def test_summary_is_short_and_has_no_reasoning(self):
        plan = planner.Plan("g", [planner.Step(f"s{i}", f"step {i}") for i in range(20)])
        lines = plan.summary(limit=5).splitlines()
        self.assertEqual(len(lines), 6)
        self.assertTrue(lines[-1].startswith("... and 15 more"))


class VerifierTests(unittest.TestCase):
    def plan(self, *criteria):
        return planner.Plan("g", [planner.Step("s1", "do it", criteria=list(criteria))])

    def test_a_claim_without_evidence_is_not_completion(self):
        v = verifier.verify(self.plan({"kind": "tool_ok", "tool": "write_file"}), [], claimed_done=True)
        self.assertFalse(v.complete)
        self.assertTrue(v.contradiction)
        self.assertEqual(v.unmet, ["s1"])

    def test_tool_ok_needs_a_success_not_a_denial(self):
        p = self.plan({"kind": "tool_ok", "tool": "write_file"})
        denied = [{"step": "s1", "tool": "write_file", "ok": True, "denied": True}]
        failed = [{"step": "s1", "tool": "write_file", "ok": False}]
        good = [{"step": "s1", "tool": "write_file", "ok": True}]
        self.assertFalse(verifier.verify(p, denied).complete)
        self.assertEqual(verifier.verify(p, denied).denied, ["s1"])
        self.assertFalse(verifier.verify(p, failed).complete)
        self.assertTrue(verifier.verify(p, good).complete)

    def test_file_criteria_check_the_disk(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "report.txt")
            p = self.plan({"kind": "file_exists", "path": path}, {"kind": "file_contains", "path": path, "text": "total"})
            self.assertFalse(verifier.verify(p, []).complete)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("the total is 3")
            self.assertTrue(verifier.verify(p, []).complete)

    def test_no_criteria_needs_a_successful_tagged_call(self):
        p = planner.Plan("g", [planner.Step("s1", "x")])
        self.assertFalse(verifier.verify(p, [{"step": "s2", "ok": True}]).complete)
        self.assertTrue(verifier.verify(p, [{"step": "s1", "ok": True}]).complete)

    def test_unknown_criterion_never_passes_and_skipped_steps_are_ignored(self):
        self.assertFalse(verifier.verify(self.plan({"kind": "vibes"}), [{"step": "s1", "ok": True}]).complete)
        p = planner.Plan("g", [planner.Step("s1", "x", status="skipped")])
        self.assertTrue(verifier.verify(p, []).complete)

    def test_output_matches(self):
        p = self.plan({"kind": "output_matches", "regex": r"\d+ files", "tool": "list_folder"})
        self.assertTrue(verifier.verify(p, [{"step": "s1", "tool": "list_folder", "ok": True, "result": "12 files"}]).complete)
        self.assertFalse(verifier.verify(p, [{"step": "s1", "tool": "list_folder", "ok": True, "result": "none"}]).complete)


class GuardTests(unittest.TestCase):
    def test_key_ignores_argument_order(self):
        self.assertEqual(guard.key("t", {"a": 1, "b": 2}), guard.key("t", {"b": 2, "a": 1}))

    def test_side_effect_is_not_repeated(self):
        g = guard.Guard()
        self.assertEqual(g.before("send_sms", {"to": "x"}, side_effect=True)[0], "allow")
        g.after("send_sms", {"to": "x"}, True, "sent", side_effect=True)
        verdict, stored = g.before("send_sms", {"to": "x"}, side_effect=True)
        self.assertEqual((verdict, stored), ("duplicate", "sent"))
        self.assertEqual(g.before("send_sms", {"to": "y"}, side_effect=True)[0], "allow")

    def test_repeated_failure_is_blocked(self):
        g = guard.Guard(max_failures=2)
        for _ in range(2):
            self.assertEqual(g.before("t", {})[0], "allow")
            g.after("t", {}, False)
        self.assertEqual(g.before("t", {})[0], "blocked")
        g.after("t", {"other": 1}, True)
        self.assertEqual(g.before("t", {"other": 1})[0], "allow")

    def test_denial_is_final(self):
        g = guard.Guard()
        g.mark_denied("delete_file", {"path": "a"}, "not allowed")
        self.assertEqual(g.before("delete_file", {"path": "a"})[0], "blocked")
        self.assertTrue(g.tool_denied("delete_file"))

    def test_cycle_detection(self):
        g = guard.Guard()
        seen = []
        for i in range(12):
            tool = "a" if i % 2 == 0 else "b"
            verdict, _ = g.before(tool, {})
            seen.append(verdict)
            if verdict == "loop":
                break
            g.after(tool, {}, True)
        self.assertIn("loop", seen)
        self.assertLess(len(seen), 12)

    def test_distinct_calls_never_loop(self):
        g = guard.Guard()
        for i in range(40):
            self.assertEqual(g.before("t", {"i": i})[0], "allow")
            g.after("t", {"i": i}, True)


if __name__ == "__main__":
    unittest.main()
