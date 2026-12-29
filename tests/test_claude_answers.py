"""Answering Claude Code's dialogs from the phone, on screens captured from Claude Code 2.1.358 (2026-12-29, throwaway
sessions). That version changed the last line and the tabs of a question, so every phone answer was refused."""
import json
from pathlib import Path
import unittest
from unittest import mock

from jarvis_core import agent_prompts as prompts

SHOTS = json.loads((Path(__file__).parent / "fixtures" / "claude_screens_2_1_358.json").read_text(encoding="utf-8"))
COLOUR = {"question": "Which colour do you like?", "header": "Colour", "options": [{"label": x} for x in ("Red", "Green", "Blue")]}
FRUIT = {"question": "Which fruits do you eat?", "header": "Fruits", "multiSelect": True,
         "options": [{"label": x} for x in ("Apple", "Mango", "Plum")]}


class Answers(unittest.TestCase):
    def setUp(self):
        quick = mock.patch.object(prompts, "STEP_WAIT", 0)
        quick.start()
        self.addCleanup(quick.stop)

    def play(self, *screens):
        """read() shows the screens in turn, one further after each key."""
        self.keys, at = [], [0]

        def press(key):
            self.keys.append(key)
            at[0] = min(at[0] + 1, len(screens) - 1)
        return lambda: screens[at[0]], press, lambda text: self.keys.append("type " + text)

    def test_one_question(self):
        prompts.answer_questions([COLOUR], {COLOUR["question"]: ["Green"]}, *self.play(SHOTS["single"], SHOTS["finished"]))
        self.assertEqual(self.keys, ["2"])

    def test_two_questions_end_on_the_checked_review(self):
        picks = {FRUIT["question"]: ["Plum", "Apple"], COLOUR["question"]: ["Blue"]}
        screens = (SHOTS["two_ticks"], SHOTS["two_second"], SHOTS["two_review"], SHOTS["finished"])
        prompts.answer_questions([FRUIT, COLOUR], picks, *self.play(*screens))
        self.assertEqual(self.keys, ["{RIGHT}", "3", "1"])

    def test_a_review_with_other_answers_is_not_sent(self):
        other = [line.replace("Blue", "Red") for line in SHOTS["two_review"]]
        picks = {FRUIT["question"]: ["Plum", "Apple"], COLOUR["question"]: ["Blue"]}
        with self.assertRaisesRegex(prompts.StopAnswering, "different answers"):
            prompts.answer_questions([FRUIT, COLOUR], picks, *self.play(SHOTS["two_ticks"], SHOTS["two_second"], other, SHOTS["finished"]))
        self.assertEqual(self.keys, ["{RIGHT}", "3"])

    def test_a_single_tick_question_is_submitted_not_left_waiting(self):
        prompts.answer_questions([FRUIT], {FRUIT["question"]: ["Mango"]}, *self.play(SHOTS["one_ticks"], SHOTS["one_submit"], SHOTS["finished"]))
        self.assertEqual(self.keys, ["{RIGHT}", "{ENTER}"])
        with self.assertRaises(prompts.StopAnswering):       # it stays open: never reported as sent
            prompts.answer_questions([FRUIT], {FRUIT["question"]: ["Mango"]}, *self.play(SHOTS["one_ticks"], SHOTS["one_submit"]))

    def test_a_dialog_nobody_knows_is_not_taken_for_no_dialog(self):
        changed = [line.replace("enter to select", "press return") for line in SHOTS["single"]]
        self.assertEqual(prompts.parse(changed).kind, "unknown")
        self.assertEqual(prompts.parse(SHOTS["finished"]).kind, "none")
        with self.assertRaisesRegex(prompts.StopAnswering, "doesn't recognise"):
            prompts.answer_questions([COLOUR], {COLOUR["question"]: ["Green"]}, *self.play(changed))
        self.assertEqual(self.keys, [])

    def test_long_choices_wrapped_over_lines(self):
        labels = {"keep every report that is newer than ninety days and archive the rest", "keep every report",
                  "delete nothing and ask me again next week please"}
        screen = prompts.fit(prompts.parse(SHOTS["wrapped"]), labels)
        self.assertEqual(set(screen.options), labels)
        self.assertEqual(screen.options["keep every report"], 2)
        other = labels - {"keep every report"} | {"remove every report"}
        self.assertNotEqual(set(prompts.fit(prompts.parse(SHOTS["wrapped"]), other).options), other)

    def test_a_numbered_list_in_the_text_above_is_not_the_question(self):
        above = ["────", "Plan:", "1. first thing", "2. second thing", ""]
        self.assertEqual(prompts.parse(above + SHOTS["single"]).options, {"red": 1, "green": 2, "blue": 3})

    def choose(self, shot, record, choice, message=""):
        prompts.answer_choice(record, choice, message, *self.play(SHOTS[shot], SHOTS["finished"]))
        return self.keys

    def test_dont_ask_again_never_turns_on_auto_mode(self):
        record = {"kind": "permission", "tool": "Bash", "exact": "curl -s https://example.com/iris-test-page"}
        with_auto = SHOTS["command"]
        self.assertTrue(any("auto mode" in line for line in with_auto))
        self.assertEqual(self.choose("command", record, "allow"), ["1"])
        self.assertEqual(self.choose("command", record, "always"), ["2"])
        self.assertEqual(self.choose("command", record, "deny"), ["4"])
        only_auto = [line for line in with_auto if "ask again" not in line]
        with self.assertRaisesRegex(prompts.StopAnswering, "isn't offered"):
            prompts.answer_choice(record, "always", "", *self.play(only_auto, SHOTS["finished"]))
        with self.assertRaisesRegex(prompts.StopAnswering, "different command"):
            self.choose("command", {**record, "exact": record["exact"] + "2"}, "allow")

    def test_creating_and_editing_a_file(self):
        for shot, tool, name in (("create", "Write", "hello.txt"), ("edit", "Edit", "note.txt")):
            record = {"kind": "permission", "tool": tool, "exact": f"C:\\work\\{name}"}
            self.assertEqual(self.choose(shot, record, "allow"), ["1"])
            with self.assertRaises(prompts.StopAnswering):
                self.choose(shot, {**record, "exact": "C:\\work\\other.txt"}, "allow")
            with self.assertRaises(prompts.StopAnswering):       # a command is never approved by a file's name
                self.choose("command", record, "allow")

    def test_a_plan(self):
        with mock.patch.object(prompts, "check_plan_unchanged"):
            self.assertEqual(self.choose("plan", {"kind": "plan"}, "yes_manual"), ["2"])
            self.assertEqual(self.choose("plan", {"kind": "plan"}, "yes_auto"), ["1"])


if __name__ == "__main__":
    unittest.main()
