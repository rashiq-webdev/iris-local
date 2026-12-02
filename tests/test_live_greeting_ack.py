"""Jarvis Live speaks first, and says "On it." the moment a spoken PC command is understood (owner, 2026-12-01)."""
import unittest
from unittest import mock

from jarvis_core import runtime, state
from jarvis_live import agent
from tests.test_core import IsolatedState


class GreetingTests(unittest.TestCase):
    def test_time_of_day_and_language(self):
        self.assertEqual(agent.greeting("en", 9), "Good morning, Jarvis here. How can I help?")
        self.assertTrue(agent.greeting("en", 14).startswith("Good afternoon"))
        self.assertTrue(agent.greeting("en", 20).startswith("Good evening"))
        self.assertTrue(agent.greeting("en", 2).startswith("Hi"))
        self.assertIn("ஜார்விஸ்", agent.greeting("ta", 9))

    def test_the_greeting_waits_for_the_caller_to_join(self):
        # A warm agent joined before the phone; Jarvis refused speech for a room without its caller (HTTP 403) and
        # the greeting was lost (emulator call, 2026-12-01).
        import inspect

        source = inspect.getsource(agent.entrypoint)
        self.assertLess(source.index("wait_for_participant()"), source.index("session.say(greeting("))
        self.assertGreater(agent.GREETING_WAIT, 5)


class AcknowledgeTests(IsolatedState):
    def live_request(self):
        heard = []
        request = state.start_request("phone")
        self.addCleanup(state.finish_request, request)
        request.on_text = lambda kind, piece="": heard.append((kind, piece))
        request.live_call = "live:room-1"
        state.bind_request(request)
        self.addCleanup(state.bind_request, None)
        return request, heard

    def build(self, prompt):
        with mock.patch.object(runtime, "make_engine", lambda model, profile=None: mock.Mock()):
            return runtime.build(prompt, "qwen3.5:9b", "phone", spoken=True, local_only="chat")

    def test_a_spoken_pc_command_is_acknowledged_once(self):
        request, heard = self.live_request()
        self.build("Open Notepad")
        self.build("Open Notepad")  # a retry of the same request
        self.assertEqual(heard, [("progress", "On it.")])

    def test_chit_chat_is_not_acknowledged(self):
        _, heard = self.live_request()
        self.build("Tell me a short joke.")
        self.assertEqual(heard, [])

    def test_only_live_calls(self):
        request, heard = self.live_request()
        request.live_call = None
        self.build("Open Notepad")
        self.assertEqual(heard, [])


if __name__ == "__main__":
    unittest.main()
