"""Spoken chit-chat gets a lean prompt (Jarvis Live latency, 2026-11-30); actions and typed requests keep their tools."""
import unittest
from datetime import datetime
from unittest import mock

from jarvis_core import runtime
from tests.test_core import IsolatedState


class LeanSpokenTurnTests(IsolatedState):
    def build(self, prompt, spoken, prior=None, **kwargs):
        with mock.patch.object(runtime, "make_engine", lambda model, profile=None: mock.Mock()):
            return runtime.build(prompt, "qwen3.5:9b", "json", spoken=spoken, local_only=True,
                                 prior=prior, **kwargs)

    def lean_turn(self):
        agent, engine, broker, groups = self.build("Tell me a short joke.", spoken=True)
        return {"groups": groups, "brain": agent.jarvis_brain["brain"], "user": "Tell me a short joke."}

    def test_spoken_chit_chat_gets_no_tool_schemas(self):
        agent, engine, broker, groups = self.build("Tell me a short joke.", spoken=True)
        self.assertEqual(set(broker.tools), {"jarvis_status"})
        self.assertEqual(groups, ["conversation"])
        self.assertEqual(agent.jarvis_brain["brain"], "local")

    def test_lean_prefix_survives_new_history_question_and_minute(self):
        with mock.patch.object(runtime, "datetime") as clock, mock.patch.object(runtime.state, "audit") as audit:
            clock.now.side_effect = [datetime(2026, 11, 30, 21, 10), datetime(2026, 11, 30, 21, 11)]
            first = self.build("Tell me a joke.", True, context="Earlier exchange")[0]
            second = self.build("Another one.", True, context="Updated exchange")[0]
        self.assertEqual(first.jarvis_system, second.jarvis_system)
        self.assertEqual(second.jarvis_system, runtime.LEAN_SPOKEN_SYSTEM_PROMPT + runtime.SPOKEN_STYLE)
        self.assertLess(len(second.jarvis_system), len(runtime.BASE_SYSTEM_PROMPT))
        self.assertIn("Earlier exchange", first.jarvis_input)
        self.assertIn("21:10", first.jarvis_input)
        self.assertIn("Updated exchange", second.jarvis_input)
        self.assertIn("21:11", second.jarvis_input)
        self.assertTrue(second.jarvis_input.endswith("Another one."))
        records = [call.args[2] for call in audit.call_args_list if call.args[:2] == ("brain", "local")]
        self.assertEqual(records[-1]["system_chars"], len(second.jarvis_system))
        self.assertEqual(records[-1]["input_chars"], len(second.jarvis_input))
        self.assertEqual(records[-1]["tool_count"], 1)

    def test_a_spoken_action_keeps_its_tools(self):
        agent, engine, broker, groups = self.build("Open Notepad", spoken=True)
        self.assertTrue(agent.jarvis_system.startswith(runtime.BASE_SYSTEM_PROMPT))
        self.assertIn("open_app", broker.tools)
        self.assertNotEqual(groups, ["conversation"])

    def test_typed_chit_chat_is_unchanged(self):
        agent, engine, broker, groups = self.build("Tell me a short joke.", spoken=False)
        self.assertTrue(agent.jarvis_system.startswith(runtime.BASE_SYSTEM_PROMPT))
        self.assertGreater(len(broker.tools), 1)
        self.assertEqual(groups, list(runtime.DEFAULT_GROUPS))

    def test_a_spoken_follow_up_to_a_lean_turn_stays_lean(self):
        agent, engine, broker, groups = self.build("Another one.", spoken=True, prior=self.lean_turn())
        self.assertEqual(set(broker.tools), {"jarvis_status"})
        self.assertEqual(groups, ["conversation"])

    def test_a_typed_follow_up_to_a_lean_turn_gets_the_default_tools(self):
        agent, engine, broker, groups = self.build("continue", spoken=False, prior=self.lean_turn())
        self.assertEqual(groups, list(runtime.DEFAULT_GROUPS))
        self.assertGreater(len(broker.tools), 1)

    def test_a_follow_up_to_a_tool_task_keeps_its_tools(self):
        prior = {"groups": ["desktop"], "brain": "local", "user": "Open Notepad"}
        agent, engine, broker, groups = self.build("try again", spoken=True, prior=prior)
        self.assertEqual(groups, ["desktop"])
        self.assertIn("open_app", broker.tools)


class LiveRecognitionTests(unittest.TestCase):
    def test_verified_but_very_quiet_audio_skips_both_decoders(self):
        from jarvis_core import speech, voiceprint
        from jarvis_server import live_voice

        pcm = b"\x00\x01" * 16000
        with (mock.patch.object(voiceprint, "gate", return_value={"ok": True, "speech": 1}) as gate,
              mock.patch.object(voiceprint, "verify", return_value={"ok": True}) as verify,
              mock.patch.object(speech, "recognizer") as english,
              mock.patch.object(speech, "tamil_recognizer") as tamil):
            self.assertEqual(live_voice._recognize(pcm, "auto", "app"), ("", "en"))
        samples = gate.call_args.args[0]
        self.assertIs(samples, verify.call_args.args[0])
        self.assertEqual(float(samples[0]), 256 / 32768)
        english.assert_not_called()
        tamil.assert_not_called()


if __name__ == "__main__":
    unittest.main()
