"""Intelligence 2.0 baseline (Phase 1): defects measured on 2026-12-18 on main 28918e8, written as tests BEFORE the fixes.

Each test is marked expectedFailure while the defect exists. When a milestone fixes one, delete its decorator: an
"unexpected success" in the suite is the reminder. Nothing here uses a model; the router and the contracts are
deterministic. See docs/intelligence/INTELLIGENCE_2_AUDIT.md for the cause behind each one.
"""
import importlib
import unittest

from jarvis_core import runtime, tool_index

TOOLS = runtime.all_tools(None)


def groups(prompt, mode="standard"):
    """The hybrid router's groups (rules + capability retrieval). The plain keyword router is runtime.select_groups_info
    and is unchanged: the `tool_index` setting decides which one runtime.build uses."""
    return tool_index.select_groups_info(prompt, mode, TOOLS)[0]


def has(module):
    try:
        importlib.import_module(module)
        return True
    except ImportError:
        return False


class ToolSelectionBaseline(unittest.TestCase):
    """A request that needs a tool group must be offered that group (no tools -> the model invents an answer)."""

    def test_tamil_script_open_a_file_gets_desktop_tools(self):
        self.assertIn("desktop", groups("என் கணினியில் ஒரு file திறக்கவும்"))

    def test_deploy_request_gets_dev_tools(self):
        self.assertIn("dev", groups("deploy the site"))

    def test_archive_request_gets_file_tools(self):
        self.assertIn("files", groups("compress last month's invoices into one archive"))

    def test_plain_chat_matches_nothing(self):  # must stay true after the fix: chat is not forced into tools
        self.assertFalse(tool_index.select_groups_info("tell me a joke about printers", "standard", TOOLS)[1])
        self.assertFalse(runtime.select_groups_info("tell me a joke about printers", "standard")[1])


class BudgetBaseline(unittest.TestCase):
    def test_every_request_has_the_same_fixed_turn_cap(self):
        self.assertEqual(runtime.MAX_TURNS, 12)  # the defect: a 40-step job and a clock question share this cap

    def test_complex_tasks_get_a_bigger_bounded_budget_than_simple_ones(self):
        from jarvis_core.agent import budget

        simple, complex_ = budget.for_complexity("simple"), budget.for_complexity("complex")
        self.assertGreater(complex_.actions, simple.actions)
        for limit in (complex_.actions, complex_.wall_seconds, complex_.tokens, complex_.retries):
            self.assertGreater(limit, 0)  # bounded: never unlimited


class PlannerBaseline(unittest.TestCase):
    def test_classifies_simple_and_complex_requests(self):
        from jarvis_core.agent import planner

        self.assertEqual(planner.classify("hi, how are you"), "chat")
        self.assertEqual(planner.classify("what time is it"), "instant")
        self.assertEqual(planner.classify("find the duplicate photos in Pictures, move them to a Duplicates folder "
                                          "and write me a report"), "complex")


class CompletionBaseline(unittest.TestCase):
    def test_a_task_is_not_done_because_the_model_says_so(self):
        from jarvis_core.agent import planner, verifier

        plan = planner.Plan(goal="make report.txt", steps=[planner.Step(id="s1", title="write report.txt",
                                                                       criteria=[{"kind": "tool_ok", "tool": "write_file"}])])
        # the model claims success but no write_file call was observed
        verdict = verifier.verify(plan, observations=[], claimed_done=True)
        self.assertFalse(verdict.complete)
        self.assertIn("s1", verdict.unmet)


class StreamingBaseline(unittest.TestCase):
    def test_streaming_actions_are_wired_into_the_real_runtime(self):
        """The assistant calls the agent loop's entry point, and the loop's chooser runs on stream_actions' strict parser
        (a comment mentioning the module would not satisfy this)."""
        import inspect
        from pathlib import Path

        from jarvis_core.agent import loop

        source = (Path(__file__).resolve().parents[1] / "assistant.py").read_text(encoding="utf-8")
        self.assertIn("agent_loop.maybe_start(", source)
        chooser = inspect.getsource(loop.stream_chooser)
        self.assertIn("sa.LineParser", chooser)
        self.assertIn("sa.StreamGuard", chooser)


if __name__ == "__main__":
    unittest.main()
