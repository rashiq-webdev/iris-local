"""The calculator step inside a real chat turn (sums.for_chat, runtime.build) and the longer memory it needs."""
from types import SimpleNamespace
from unittest import mock

from jarvis_core import conversation, runtime, state, sums
from jarvis_core.agent import context as context_mod
from tests.test_core import IsolatedState


class ForChat(IsolatedState):
    CONTEXT = "User: 62 guests are coming\nUser: the cook asks 450 per person"
    ASK = "What will the food cost altogether?"

    def engine(self, reply="62 * 450"):
        return mock.Mock(generate=mock.Mock(return_value={"content": reply}))

    def test_only_for_the_models_it_was_measured_to_help(self):
        engine = self.engine()
        self.assertIn("= 27900", sums.for_chat(engine, "qwen3.5:9b", self.ASK, self.CONTEXT))
        engine.generate.reset_mock()
        self.assertEqual(sums.for_chat(engine, "qwen3.5:2b", self.ASK, self.CONTEXT), "")
        engine.generate.assert_not_called()

    def test_the_working_is_never_streamed_and_the_stream_comes_back(self):
        sink, seen = object(), []
        request = SimpleNamespace(cancelled=False, on_text=sink)
        engine = mock.Mock(generate=lambda *a, **k: seen.append(request.on_text) or {"content": "62 * 450"})
        with mock.patch.object(state, "current_request", return_value=request):
            sums.for_chat(engine, "qwen3.5:9b", self.ASK, self.CONTEXT)
        self.assertEqual(seen, [None])
        self.assertIs(request.on_text, sink)

    def test_a_stopped_request_asks_nothing(self):
        engine = self.engine()
        with mock.patch.object(state, "current_request", return_value=SimpleNamespace(cancelled=True)):
            self.assertEqual(sums.for_chat(engine, "qwen3.5:9b", self.ASK, self.CONTEXT), "")
        engine.generate.assert_not_called()


class Build(IsolatedState):
    def build(self, prompt, note="Worked out by a calculator: 62 * 450 = 27900", **kwargs):
        with mock.patch.object(runtime, "make_engine", return_value=mock.Mock()), \
                mock.patch.object(sums, "for_chat", return_value=note) as step:
            agent, _engine, broker, _groups = runtime.build(prompt, runtime.MODELS[0], "phone", **kwargs)
        return agent, broker, step

    def test_with_the_result_there_no_tool_is_offered(self):
        _agent, broker, step = self.build("What will the food cost altogether?")
        step.assert_called_once()
        self.assertEqual(broker.tools, {})

    def test_without_a_result_nothing_changes(self):
        _agent, broker, _step = self.build("What will the food cost altogether?", note="")
        self.assertTrue(broker.tools)

    def test_a_request_that_names_an_action_keeps_its_tools(self):
        _agent, broker, step = self.build("What is my GPU temperature?")
        step.assert_not_called()
        self.assertTrue(broker.tools)

    def test_a_spoken_turn_is_not_slowed_down(self):
        _agent, _broker, step = self.build("How much is that altogether?", spoken=True)
        step.assert_not_called()


class Memory(IsolatedState):
    def test_ten_short_exchanges_stay_but_never_for_the_cloud(self):
        for i in range(12):
            conversation.add(f"fact {i}.", "ok", [], "cloud", "phone")
        local = conversation.context()
        self.assertIn("fact 2.", local)
        self.assertNotIn("fact 1.", local)
        cloud = conversation.context(cloud=True)
        self.assertIn("fact 8.", cloud)
        self.assertNotIn("fact 7.", cloud)

    def test_long_exchanges_stay_within_the_size_limit(self):
        for i in range(12):
            conversation.add(f"fact {i}. " + "word " * 300, "ok", [], "local", "phone")
        text = conversation.context()
        self.assertIn("fact 11.", text)
        self.assertNotIn("fact 2.", text)          # ten would be allowed, but not ten long ones
        self.assertLess(len(text), conversation.LOCAL_CHARS + 600)

    def test_the_context_builder_keeps_more_short_turns_within_its_share(self):
        turns = [{"user": f"fact {i}.", "reply": "ok", "tools": "", "unfinished": False} for i in range(12)]
        roomy = context_mod.build_context("and the total?", budget_tokens=3000, turns=turns).text
        self.assertIn("fact 2.", roomy)
        tight = context_mod.build_context("and the total?", budget_tokens=200, turns=turns)
        self.assertLessEqual(context_mod.estimate_tokens(tight.text), 200)
        self.assertIn("fact 11.", tight.text)
