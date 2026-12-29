"""The chat follows a multi-step task live (owner, 2026-12-29: "it should show the live progress of the task until it finish")."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import assistant  # noqa: E402
import voice_call_server as srv  # noqa: E402
from jarvis_core import chat_sessions, state, tasks  # noqa: E402
from jarvis_core.agent import loop, view  # noqa: E402
from jarvis_server import voice  # noqa: E402
from tests.test_agent_loop import FakeTools, LoopCase, by_step, call, plan_of  # noqa: E402


class LiveSteps(LoopCase):
    def test_the_step_being_done_is_shown_while_it_is_being_done(self):
        seen = []

        def tools(tool, args):
            row = view.detail(tasks.get(self.task_id), [])
            seen.append([step["status"] for step in row["plan"]["steps"]])
            return {"ok": True, "result": f"{tool} done"}

        self.task_id = self.start(by_step({"s1": [call("a")], "s2": [call("b")]}), tools, plan_of(("s1", [], None), ("s2", ["s1"], None)))
        self.go()
        self.assertEqual(seen, [["running", "pending"], ["done", "running"]])

    def test_the_active_task_is_named_and_the_owner_is_told_how_it_ended(self):
        state.save_settings({"agent_loop": True})
        during = []

        def tools(tool, args):
            during.append(srv.active_agent_task())
            return {"ok": True, "result": "done"}

        self.engine.listeners.append(srv.tell_about_task)
        with mock.patch("jarvis_push.send") as send:
            task_id = self.start(by_step({"s1": [call("a")]}), tools, plan_of(("s1", [], None)))
            self.go()
        self.assertEqual(during, [task_id])
        self.assertEqual(srv.active_agent_task(), "")
        self.assertEqual([c.args[0] for c in send.call_args_list], ["jarvis_tasks"])
        self.assertIn("finished your task", send.call_args.args[1])

    def test_a_question_reaches_the_owner_and_other_kinds_of_task_stay_quiet(self):
        with mock.patch("jarvis_push.send") as send, mock.patch.object(tasks, "get", return_value={"kind": "agent_loop", "title": "x"}):
            srv.tell_about_task("t", "approval_asked", {"summary": "Open Chrome\nmore"})
            self.assertEqual(send.call_args.args[2], "Open Chrome")
            srv.tell_about_task("t", "step_started", {})
            self.assertEqual(send.call_count, 1)
        with mock.patch("jarvis_push.send") as send, mock.patch.object(tasks, "get", return_value={"kind": "claude_retry"}):
            srv.tell_about_task("t", "done", {})
            send.assert_not_called()

    def test_with_the_setting_off_no_task_is_named(self):
        state.save_settings({"agent_loop": False})
        with mock.patch.object(tasks, "listing", side_effect=AssertionError("must not look")):
            self.assertEqual(srv.active_agent_task(), "")


class TheChatKnowsItsTask(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        for patch in (mock.patch.object(state, "ROOT", Path(temp.name)), mock.patch.object(state, "SETTINGS", Path(temp.name) / "s.json"),
                      mock.patch.object(state, "AUDIT", Path(temp.name) / "audit.jsonl")):
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_request_hands_over_the_task_id(self):
        state.save_settings({"agent_loop": True})
        info = {}
        from jarvis_core import router
        with mock.patch.object(loop, "maybe_start", return_value={"task_id": "abc", "message": "Started."}), \
                mock.patch.object(router, "handle", return_value=None):
            reply, _, groups = assistant.run_request("do a and then b", assistant.MODELS[0], "dashboard", info=info)
        self.assertEqual((reply, groups, voice._task(info)), ("Started.", ["agent_loop"], "abc"))
        self.assertEqual(voice._task({}), "")
        self.assertEqual(voice._task(None), "")

    def test_an_earlier_requests_task_is_never_handed_over_again(self):
        with mock.patch.dict(srv.LIVE, {"last_brain": {"brain": "local", "task": "old"}}), \
                mock.patch.object(srv, "answer", return_value=("Hello", [])):
            srv.run_turn("hi", "en", "s", speak=False)
            self.assertEqual(srv.LIVE["last_brain"], {"brain": "local"})

    def test_a_kept_chat_keeps_the_task_and_others_carry_nothing(self):
        with_task = chat_sessions.record(None, "phone", "do it", "Started.", task="abc")
        self.assertEqual(chat_sessions.get(with_task)["messages"][-1]["task"], "abc")
        plain = chat_sessions.record("0123456789abcdef", "phone", "hi", "Hello")
        self.assertNotIn("task", chat_sessions.get(plain)["messages"][-1])


if __name__ == "__main__":
    unittest.main()
