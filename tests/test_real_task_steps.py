"""Why multi-step tasks stopped partway on a real PC (2026-12-29), with scripted fakes: no model, no window, no real tool.
Every example here is invented."""
from pathlib import Path
import sys
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(PROJECT / "tests"))

from jarvis_core import runtime, tasks, tool_index, tools_desktop  # noqa: E402
from jarvis_core.agent import budget as budget_mod, chooser, loop, planner  # noqa: E402
import test_agent_chooser as fakes  # noqa: E402
import test_agent_loop as loops  # noqa: E402

DONE = {"done": True}
SIMPLE = "close the Chrome window that is playing the cooking video"


def read(tool, **args):
    return {"tool": tool, "args": args, "side_effect": False}


class LoopFeedback(loops.LoopCase):
    def events(self, task_id, kind):
        return [e["data"] for e in tasks.events(task_id) if e["kind"] == loop.PREFIX + kind]

    def run_task(self, choose, tools=None, plan=None, **extra):
        tools = tools or loops.FakeTools()
        task_id = self.start(choose, tools, plan or loops.plan_of(("s1", [], None)), confirm_done=True, **extra)
        self.go()
        return task_id, tools

    def test_why_a_reply_was_refused_is_not_lost_when_it_had_no_usable_call(self):
        def choose(step, plan, observations):
            out = loop.Proposals()
            out.error = "press_key is not available for this step"
            return out

        task_id, _ = self.run_task(choose)
        self.assertEqual(tasks.get(task_id)["state"], "failed")
        self.assertIn("press_key is not available", self.events(task_id, "replanned")[0]["why"])
        self.assertIn("press_key is not available", self.final(task_id)["unresolved"][0]["why"])

    def test_a_done_without_evidence_is_told_why_and_a_check_can_then_prove_the_step(self):
        """The first step already started the video; the second has nothing left to do but to check it."""
        asked = []

        def choose(step, plan, observations):
            if step.id == "s1":
                return [DONE] if any(o["step"] == "s1" for o in observations) else [loops.call("play_video", q="soup")]
            asked.append(step.hint)
            if any(o["step"] == "s2" for o in observations):
                return [DONE]
            return [read("video_status")] if step.hint else [DONE]

        questions = []

        def judge(criterion, step_id, observations):
            questions.append((criterion["question"], [o["tool"] for o in observations]))
            return True

        task_id, tools = self.run_task(choose, plan=loops.plan_of(("s1", [], None), ("s2", ["s1"], None)), judge=judge)
        self.assertEqual(tasks.get(task_id)["state"], "done")
        self.assertEqual(tools.names(), ["play_video", "video_status"])
        self.assertEqual(asked[0], "")
        self.assertIn("DONE was not accepted", asked[1])
        self.assertEqual(len(self.events(task_id, "replanned")), 1)      # one retry, not the whole task's
        self.assertEqual(questions[-1][1], ["video_status"])             # only this step's own evidence is judged
        self.assertIn("step s2", questions[-1][0])
        saved = tasks.get(task_id)["checkpoint"]["agent"]
        self.assertEqual(saved["refused"], ["s2"])                       # a pause does not forget it
        self.assertFalse([s for s in saved["plan"]["steps"] if s.get("hint")])

    def test_after_a_refused_done_an_unrelated_read_is_not_proof(self):
        for judge in (None, lambda *a: False, lambda *a: None):
            with self.subTest(judge=judge):
                engine = self.new_engine()

                def choose(step, plan, observations):
                    if not step.hint:
                        return [DONE]
                    return [DONE] if any(o["ok"] for o in observations) else [read("disk_space")]

                task_id = self.start(choose, loops.FakeTools(), loops.plan_of(("s1", [], None)), engine=engine,
                                     confirm_done=True, judge=judge)
                self.go(engine)
                self.assertEqual(tasks.get(task_id)["state"], "failed")

    def test_after_a_refused_done_a_real_action_still_counts(self):
        def choose(step, plan, observations):
            if not observations:
                return [loops.call("close_window", window="Soup")] if step.hint else [DONE]
            return [DONE]

        task_id, _ = self.run_task(choose, judge=lambda *a: False)
        self.assertEqual(tasks.get(task_id)["state"], "done")

    def test_a_done_that_is_repeated_whatever_it_is_told_never_completes(self):
        task_id, tools = self.run_task(lambda *a: [DONE], judge=lambda *a: True)
        self.assertEqual((tasks.get(task_id)["state"], tools.calls), ("failed", []))

    def test_a_repeating_call_costs_one_retry_when_the_next_reply_does_something_else(self):
        def choose(step, plan, observations):
            if "browser_read" in step.hint:
                return [DONE] if any(o["tool"] == "play_video" for o in observations) else [loops.call("play_video", q="a")]
            return [read("browser_read", max=10)] if not any(o["tool"] == "play_video" for o in observations) else [DONE]

        task_id, tools = self.run_task(choose)
        self.assertEqual(tasks.get(task_id)["state"], "done")
        self.assertEqual(tools.names(), ["browser_read", "browser_read", "play_video"])
        self.assertEqual(len(self.events(task_id, "replanned")), 1)


class ChooserPrompt(unittest.TestCase):
    def test_the_model_reads_why_its_last_reply_did_not_finish_the_step(self):
        model = fakes.ScriptedModel(chooser=["DONE"])
        pick = chooser.Chooser(fakes.session_of(model), [fakes.tool("video_status")])
        step = fakes.step_of("check the video")
        pick(step, fakes.plan_of(step), [])
        self.assertNotIn("Your last reply", model.seen[-1][1][1]["content"])
        step.hint = "DONE was not accepted: no call"
        pick(step, fakes.plan_of(step), [])
        self.assertIn("Your last reply for this step: DONE was not accepted: no call", model.seen[-1][1][1]["content"])


class ListPlans(unittest.TestCase):
    PROMPT = "open the recipe site and play the soup video"

    def plan(self, lines, prompt=PROMPT):
        stats = {}
        model = fakes.ScriptedModel(planner=["no JSON here", lines])
        plan = chooser.model_planner(fakes.session_of(model), [fakes.tool("play_video")], stats=stats)(prompt)
        return [s.title for s in plan.steps], stats["planner"]

    def test_a_list_of_clicks_and_key_presses_nobody_asked_for_is_replaced_by_what_was_asked(self):
        for gesture in ("Click on the search bar", "Press Enter to start the search", 'Type "soup" into the field',
                        "Tap the first result", "Press Alt+F4 to close the window", "Open the app drawer or search bar",
                        "Look for soup in the search field"):
            with self.subTest(gesture=gesture):
                titles, how = self.plan(f"1. Open the browser\n2. {gesture}\n3. Play the video")
                self.assertEqual(titles, ["open the recipe site", "play the soup video"])
                self.assertIn("clicks or key presses", how)

    def test_a_list_of_real_steps_or_gestures_that_were_asked_for_is_kept(self):
        self.assertEqual(self.plan("1. Open the site\n2. Put soup in the search box", "open the recipe site and put soup in the search box")[0],
                         ["Open the site", "Put soup in the search box"])
        self.assertEqual(self.plan("1. Open the recipe site\n2. Play the soup video")[0],
                         ["Open the recipe site", "Play the soup video"])
        asked = "open the recipe site and click Subscribe then type my name"
        self.assertEqual(self.plan("1. Open the site\n2. Click Subscribe\n3. Type the name", asked)[0],
                         ["Open the site", "Click Subscribe", "Type the name"])


PROBE = "pause the YouTube video, play the next song and close Notepad"


class OfferedTools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = runtime.all_tools(None)

    def test_a_strongly_matched_tool_is_offered_even_when_better_matches_were_there_already(self):
        """Three video tools matched best and were on the list anyway; they used up the places for retrieved tools."""
        for limit in (None, 14, 10):
            with self.subTest(limit=limit):
                chosen = tool_index.select(PROBE, self.tools, "assistant",
                                           settings={}, max_tools=limit)
                names = [t.name for t in chosen.tools]
                self.assertIn("window_action", names)
                self.assertIn("play_on_youtube", names)
                self.assertLessEqual(len(names), limit or runtime.MAX_TOOLS)
                self.assertEqual(len(names), len(set(names)))

    def test_the_filter_still_decides(self):
        chosen = tool_index.select(PROBE, self.tools, "assistant",
                                   settings={}, allowed=lambda t: t.name != "window_action")
        self.assertNotIn("window_action", [t.name for t in chosen.tools])


class AutomaticRetry(unittest.TestCase):
    def test_a_retry_of_a_simple_request_does_not_become_a_task_with_the_error_text_as_its_goal(self):
        import assistant

        note = assistant.FAILED_NOTE.format(tool="press_key", error="nothing matched")
        self.assertEqual(planner.classify(SIMPLE), planner.SIMPLE)
        self.assertEqual(planner.classify(f"{SIMPLE}\n\n[{note}]"), planner.COMPLEX)     # why it happened
        answers = iter([("The window is closed.", False), ("I couldn't close it.", True)])
        prompts = []

        def build(prompt, *args, **kwargs):
            prompts.append(prompt)
            content, ok = next(answers)
            result = mock.Mock(content=content, turns=1, tool_results=[
                mock.Mock(tool_name="press_key", success=ok, content="nothing matched")])
            agent = mock.Mock(jarvis_brain={"brain": "local", "model": "m", "label": "m", "provider": "x", "skills": []},
                              _max_turns=12, jarvis_input="")
            agent.run.return_value = result
            return agent, mock.Mock(), mock.Mock(dry_run=False), ["desktop"]

        with mock.patch.object(runtime, "build", side_effect=build), \
                mock.patch.object(assistant.state, "load_settings", return_value={"agent_loop": True}), \
                mock.patch.object(assistant.conversation, "recent", return_value=[]), \
                mock.patch.object(assistant.conversation, "context", return_value=""), \
                mock.patch.object(assistant.conversation, "add"), \
                mock.patch.object(assistant.state, "audit"), \
                mock.patch.object(loop, "submit", side_effect=AssertionError("a task was started")), \
                mock.patch.dict(loop._CONFIG, {"engine": mock.Mock(handlers={loop.KIND: 1})}, clear=True):
            content, _, _ = assistant._run_request(SIMPLE, "m", "phone", cancel=assistant.state.CancelToken("phone"))
        self.assertEqual(content, "I couldn't close it.")
        self.assertEqual(len(prompts), 2)
        self.assertIn("nothing matched", prompts[1])


class RetryTools(unittest.TestCase):
    def test_a_retry_keeps_the_tools_the_request_itself_needs(self):
        seen = []

        def spy(prompt, *args, **kwargs):
            seen.append(prompt)
            raise RuntimeError("stop here")

        prior = {"groups": ["web", "desktop", "browser"], "brain": "local", "user": SIMPLE}
        with mock.patch.object(tool_index, "select", side_effect=spy), \
                mock.patch.object(runtime.state, "load_settings", return_value={**runtime.state.load_settings(), "tool_index": True}):
            with self.assertRaisesRegex(RuntimeError, "stop here"):
                runtime.build(f"{SIMPLE}\n\n[Continue]", "qwen3.5:9b", "phone", prior=prior)
        self.assertEqual(seen, [SIMPLE])


class FindWindow(unittest.TestCase):
    ROWS = [{"window_id": 101, "title": "Soup - Recipes - Google Chrome", "process": "chrome.exe"},
            {"window_id": 102, "title": "Recipes - Google Chrome", "process": "chrome.exe"},
            {"window_id": 103, "title": "Notes (2024)", "process": "notepad.exe"}]

    def find(self, text):
        def listed(filter=""):
            needle = filter.casefold()
            return {"windows": [r for r in self.ROWS if needle in r["title"].casefold() or needle in r["process"]]}

        with mock.patch.object(tools_desktop, "list_windows", listed):
            return tools_desktop.find_window(text)

    def test_the_name_with_its_number_as_the_error_message_writes_it_is_understood(self):
        with self.assertRaises(LookupError) as caught:
            self.find("Chrome")
        self.assertIn("Recipes - Google Chrome (102)", str(caught.exception))
        self.assertEqual(self.find("Recipes - Google Chrome (102)"), 102)
        self.assertEqual(self.find("Soup - Recipes - Google Chrome (101)"), 101)

    def test_a_number_that_does_not_belong_to_that_title_is_refused(self):
        for text in ("Recipes - Google Chrome (103)", "Recipes - Google Chrome (999)", "(102)"):
            with self.subTest(text=text), self.assertRaises(LookupError):
                self.find(text)

    def test_a_name_that_fits_two_windows_is_never_guessed_even_when_it_is_one_whole_title(self):
        """The window that plays the video has the longer title: taking the exact match would act on the other one."""
        with self.assertRaises(LookupError):
            self.find("Recipes - Google Chrome")
        self.assertEqual(self.find("Notes (2024)"), 103)


if __name__ == "__main__":
    unittest.main()
