"""Tasks that did the work and were still reported as failed (2026-12-29, seen with qwen3.5:9b and a pretend PC). Scripted: no
model, no browser, no real tool. Every example here is invented."""
from pathlib import Path
from types import SimpleNamespace
import json
import sys
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(PROJECT / "tests"))

from jarvis_core import tasks, tools_browser  # noqa: E402
from jarvis_core.agent import chooser, loop, planner  # noqa: E402
import test_agent_loop as loops  # noqa: E402

DONE = {"done": True}
TOOLS = {"open_app", "open_website", "play_on_youtube"}


def did(tool, **args):
    return {"tool": tool, "args": args}


class CopiedPlaceholder(unittest.TestCase):
    """`tool_name {"argument": "value"}` is the example in the instructions; a small model copies its first word."""

    def calls(self, text):
        return chooser.parse_reply(text, TOOLS)

    def test_the_tool_named_inside_the_json_is_the_call(self):
        for text, args in (('tool_name {"name": "open_app", "arguments": {"name": "Calculator"}}', {"name": "Calculator"}),
                           ('tool_name {"name": "open_app", "argument": {"name": "Calculator"}}', {"name": "Calculator"}),
                           ('tool_name {"action": "play_on_youtube", "query": "jazz"}', {"query": "jazz"}),
                           ('tool_name {"name": "open_website", "url": "https://example.com"}', {"url": "https://example.com"})):
            with self.subTest(text):
                calls, _, _, errors = self.calls(text)
                self.assertEqual((len(calls), errors, calls[0][1]), (1, [], args))

    def test_a_name_that_is_no_tool_or_no_name_at_all_stays_an_error(self):
        for text in ('tool_name {"query": "jazz"}', 'tool_name {"name": "format_disk", "arguments": {}}',
                     'other_word {"name": "open_app", "arguments": {"name": "Calculator"}}'):
            with self.subTest(text):
                calls, _, _, errors = self.calls(text)
                self.assertEqual(calls, [])
                self.assertIn("unknown tool", errors[0])

    def test_a_real_call_is_never_unwrapped(self):
        calls, _, _, _ = self.calls('open_app {"name": "open_website"}')
        self.assertEqual(calls, [("open_app", {"name": "open_website"})])

    def ask(self, *replies):
        said, asked = list(replies), []

        def ask(messages, **_):
            asked.append(messages[-1]["content"])
            return said.pop(0)

        tool = SimpleNamespace(name="open_app", description="Open an app.", properties={"name": {"type": "string"}},
                               required=("name",), risk="routine", tags=())
        choose = chooser.Chooser(SimpleNamespace(ask=ask), [tool])
        plan = planner.outline("open the calculator")
        return choose(plan.steps[0], plan, []), asked

    def test_a_single_value_goes_to_the_only_required_argument_and_is_checked_like_any_other(self):
        out, _ = self.ask('tool_name {"name": "open_app", "argument": "Calculator"}')
        self.assertEqual((out[0]["tool"], out[0]["args"]), ("open_app", {"name": "Calculator"}))

    def test_the_correction_shows_a_real_tool_instead_of_the_placeholder(self):
        out, asked = self.ask('tool_name {"query": "calculator"}', 'open_app {"name": "Calculator"}')
        self.assertIn('open_app {"name": "..."}', asked[1])
        self.assertEqual(out[0]["tool"], "open_app")


class StepsNobodyAskedFor(unittest.TestCase):
    """The planner adds "Save document" or "Verify it is open" on its own; when that fails, the steps after it never run."""

    def titles(self, prompt, *lines):
        replies = iter(["no JSON", "\n".join(f"{i}. {line}" for i, line in enumerate(lines, 1))])
        session = SimpleNamespace(ask=lambda *a, **k: next(replies))
        tools = [SimpleNamespace(name=name) for name in TOOLS]
        return [step.title for step in chooser.model_planner(session, tools)(prompt).steps]

    def test_they_are_left_out(self):
        self.assertEqual(self.titles("open notepad and write lunch at noon in it then open calculator", "Check Iris status",
                                     "Open Notepad", "Write lunch at noon", "Save text to memory", "Open Calculator",
                                     "Verify Calculator is open"), ["Open Notepad", "Write lunch at noon", "Open Calculator"])

    def test_a_json_plan_loses_them_too_and_keeps_its_order(self):
        rows = [("a", "Check if Notepad is installed", []), ("b", "Open Notepad", ["a"]), ("c", "Save document", ["b"]),
                ("d", "Verify it is open", ["c"]), ("e", "Open Calculator", ["d"])]
        plan_text = json.dumps({"steps": [{"id": i, "title": t, "depends_on": d, "tools": ["open_app"]} for i, t, d in rows]})
        tools = [SimpleNamespace(name=name) for name in TOOLS]
        plan = chooser.model_planner(SimpleNamespace(ask=lambda *a, **k: plan_text), tools)("open notepad and then open calculator")
        self.assertEqual([(s.id, s.title, s.depends_on) for s in plan.steps],
                         [("b", "Open Notepad", []), ("e", "Open Calculator", ["b"])])

    def test_they_stay_when_the_request_asks_or_saving_is_the_work(self):
        for prompt, last in (("open notepad and write lunch at noon and save it", "Save the text"),
                             ("open the site and download the price list and then open it", "Save the list to Downloads"),
                             ("open chrome and then open notepad and check both are open", "Verify both are open")):
            with self.subTest(prompt):
                self.assertEqual(self.titles(prompt, "Open the app", "Do the work", last)[-1], last)


class WhatATitleAsks(unittest.TestCase):
    def test_an_action_covers_a_title_when_every_word_that_matters_is_in_the_call(self):
        for title, action in (("play new Tamil song in PC", did("play_on_youtube", query="new Tamil song")),
                              ("Type hello from iris", did("type_text", window="Notepad", text="hello from iris")),
                              ("Open Notepad app", did("open_app", name="Notepad")),
                              ("close the YouTube window", did("window_action", window="YouTube", action="close")),
                              ("play a song", did("play_on_youtube", query="Blue Sky Morning")),
                              ("Open YouTube app", did("play_on_youtube", query="Blue Sky Morning")),
                              ("Search for jazz", did("play_on_youtube", query="jazz"))):
            with self.subTest(title):
                self.assertTrue(loop._covers(action, title))

    def test_anything_less_does_not(self):
        for title, action in (("play another song", did("play_on_youtube", query="new Tamil song")),
                              ("Open Calculator app", did("play_on_youtube", query="calculator song")),
                              ("Open YouTube in Chrome", did("play_on_youtube", query="Blue Sky Morning")),
                              ("Open YouTube app", did("youtube_search", query="Blue Sky Morning")),
                              ("play a song by Asha", did("play_on_youtube", query="Blue Sky Morning")),
                              ("Open Notepad app", did("open_app", name="Calculator")),
                              ("Delete the report", did("write_file", path="report.txt")),
                              ("Send the report to Asha", did("draft_email", subject="report")),
                              ("Open the app", did("open_app", name="Calculator")),
                              ("Search the page", did("browser_open", url="https://example.com")),
                              ("", did("open_app", name="Calculator"))):
            with self.subTest(title):
                self.assertFalse(loop._covers(action, title))

    def test_a_reworded_title_counts_only_for_text_the_request_itself_gave(self):
        goal = "start notepad and write lunch at noon in it"
        typed = did("type_text", window="Notepad", text="lunch at noon")
        self.assertFalse(loop._covers(typed, "Write lunch time"))
        self.assertTrue(loop._asked_for(typed, "Write lunch time", "Open Notepad app", goal))
        # The real call: the window's own title is longer than what was typed into it (2026-12-29).
        self.assertTrue(loop._asked_for(did("type_text", window="Untitled - Notepad", text="lunch at noon", submit=True),
                                        "Write lunch time", "Open Notepad app", goal))
        for action, title, own, request in (
                (did("type_text", window="Notepad", text="dinner at eight"), "Write lunch time", "Open Notepad app", goal),
                (did("type_text", window="Untitled - Notepad", text="dinner at eight"), "Write lunch time", "Open Notepad app",
                 goal),
                (did("open_app", name="lunch at noon"), "Write lunch time", "Open Notepad app", goal),
                (typed, "Write the date", "Open Notepad app", goal),
                (did("play_on_youtube", query="new Tamil song"), "play another song", "play new Tamil song",
                 "play new Tamil song and then play another song")):
            with self.subTest(action=action, title=title):
                self.assertFalse(loop._asked_for(action, title, own, request))

    def test_what_a_tool_answered_is_not_evidence(self):
        self.assertFalse(loop._covers({**did("browser_read"), "result": "Invoice paid"}, "pay the invoice"))


class DoneInAnEarlierStep(loops.LoopCase):
    def run_plan(self, titles, first_calls, say=lambda step: [DONE], tools=None):
        def plan(prompt):
            steps = [planner.Step(id=f"s{i + 1}", title=t, depends_on=[f"s{i}"] if i else []) for i, t in enumerate(titles)]
            return planner.Plan(goal=prompt, steps=steps, complexity="complex")

        def choose(step, plan_, observations):
            if step.id == "s1":
                return [DONE] if any(o["step"] == "s1" for o in observations) else first_calls
            return say(step)

        task_id = self.start(choose, tools or loops.FakeTools(), plan, confirm_done=True)
        self.go()
        return tasks.get(task_id), self.final(task_id)

    def test_the_song_that_already_plays_finishes_the_play_step(self):
        task, final = self.run_plan(["open YouTube", "play new Tamil song"], [
            loops.call("open_website", url="https://www.youtube.com"), loops.call("play_on_youtube", query="new Tamil song")])
        self.assertEqual((task["state"], final["unresolved"]), ("done", []))

    def test_a_done_for_work_nobody_did_is_still_refused(self):
        task, final = self.run_plan(["Open Calculator app", "Open Notepad app"], [loops.call("open_app", name="Calculator")])
        self.assertEqual(task["state"], "failed")
        self.assertEqual([row["step"] for row in final["unresolved"]], ["s2"])

    def test_one_action_does_not_prove_two_steps_that_ask_for_the_same(self):
        task, _ = self.run_plan(["Type hello", "Type hello"], [loops.call("type_text", text="hello")])
        self.assertEqual(task["state"], "failed")

    def test_only_an_action_counts_not_a_read(self):
        look = {"tool": "play_status", "args": {"query": "new song"}, "side_effect": False}
        task, _ = self.run_plan(["look at YouTube", "play new song"], [look])
        self.assertEqual(task["state"], "failed")


    def test_looking_at_the_screen_does_not_prove_that_something_was_typed(self):
        """"Start Notepad and write ... in it" was reported as done after three looks at the empty window."""
        look = {"tool": "screen_elements", "args": {"window": "Notepad"}, "side_effect": False}

        def run(goal, title, act):
            asked = []

            def choose(step, plan_, observations):
                asked.append(step.hint)
                return [act] if not any(o["step"] == step.id for o in observations) else [DONE]

            plan = lambda prompt: planner.Plan(goal=goal, steps=[planner.Step(id="s1", title=title)])  # noqa: E731
            task_id = self.start(choose, loops.FakeTools(), plan, confirm_done=True)
            self.go()
            return tasks.get(task_id)["state"], asked

        state, asked = run("start notepad and write lunch at noon in it", "Write lunch time", look)
        self.assertEqual(state, "failed")
        self.assertIn(loop.NOT_SHOWN, asked)
        self.assertEqual(run("start notepad and write lunch at noon in it", "Write lunch time",
                             loops.call("memory_save", text="lunch at noon"))[0], "failed")
        self.assertEqual(run("start notepad and write lunch at noon in it", "Write lunch time",
                             loops.call("type_text", text="lunch at noon"))[0], "done")
        self.assertEqual(run("close the YouTube window", "close the YouTube window",
                             loops.call("youtube_control", action="pause"))[0], "failed")
        self.assertEqual(run("close the YouTube window", "close the YouTube window",
                             loops.call("window_action", window="YouTube", action="close"))[0], "done")
        reads = {"tool": "read_document", "args": {"path": "a.txt"}, "side_effect": False}
        self.assertEqual(run("read a.txt and write a summary", "Write a summary", reads)[0], "done")


class ClosedBrowser(unittest.TestCase):
    def test_a_browser_that_was_closed_behind_iris_is_noticed_before_it_is_used(self):
        class Gone:
            def cookies(self, *_):
                raise RuntimeError("Target page, context or browser has been closed")

        with mock.patch.dict(tools_browser._browser, {"context": Gone(), "closed": False}):
            self.assertFalse(tools_browser._running())
            self.assertTrue(tools_browser._browser["closed"])

    def test_a_closed_tab_is_not_used(self):
        page = lambda closed: SimpleNamespace(is_closed=lambda: closed, url="https://example.com")  # noqa: E731
        session = tools_browser.Session()
        session.context = SimpleNamespace(pages=[page(True), page(False)])
        self.assertEqual(len(session.pages()), 1)


if __name__ == "__main__":
    unittest.main()
