"""Intelligence 2.0 M5: context budgeting, rolling summary, offline retrieval, plan checkpoints. No model, no network."""
from pathlib import Path
import sys
import unittest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import state, tasks  # noqa: E402
from jarvis_core.agent import context, planner, retrieval, summarize  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402


def turn(user, reply="Okay.", **extra):
    return {"user": user, "reply": reply, "tools": "", "unfinished": False, **extra}


def make_plan():
    return planner.Plan(goal="Ship the invoice archive", steps=[
        planner.Step(id="a", title="Collect invoices", status="done"),
        planner.Step(id="b", title="Compress them into invoices.zip", depends_on=["a"], status="running"),
        planner.Step(id="c", title="Verify the archive opens", depends_on=["b"])])


TRANSCRIPT = [
    turn("Hi, I'm working on the Kenverse portal.", "Nice, what do you need?"),
    turn("We decided to use PostgreSQL on port 5433 for staging, not MySQL.", "Noted: PostgreSQL, port 5433."),
    turn("The config lives in D:\\work\\kenverse\\config\\staging.yaml and Priya owns it.", "Got it."),
    turn("Thanks, that's all for the weather.", "You're welcome."),
    turn("What should we name the release branch?", "I don't know yet, you could pick a name."),
]


class EstimatorTests(unittest.TestCase):
    def test_estimate_is_deterministic_and_tamil_costs_more_per_character(self):
        self.assertEqual(context.estimate_tokens(""), 0)
        self.assertEqual(context.estimate_tokens("abcd" * 10), 10)
        self.assertEqual(context.estimate_tokens("abcd" * 10), context.estimate_tokens("abcd" * 10))
        self.assertGreater(context.estimate_tokens("வணக்கம் " * 10), context.estimate_tokens("hello abc " * 8))
        self.assertGreaterEqual(context.estimate_tokens("x"), 1)


class RetrievalTests(unittest.TestCase):
    def docs(self, *texts, **kw):
        return [retrieval.Document(id=i, text=text, **kw) for i, text in enumerate(texts)]

    def ids(self, found):
        return [document.id for document, _ in found]

    def test_english_exact_terms_and_nothing_irrelevant(self):
        found = retrieval.retrieve("staging database port", self.docs("The staging database uses port 5433",
                                                                      "Grocery list: milk, eggs", "Birthday is in May"))
        self.assertEqual(self.ids(found), [0])

    def test_tamil_terms_stay_whole_with_vowel_signs(self):
        self.assertEqual(retrieval.tokenize("அலுவலகம் சென்னையில்"), ["அலுவலகம்", "சென்னையில்"])
        found = retrieval.retrieve("அலுவலகம் எங்கே", self.docs("என் அலுவலகம் சென்னையில் உள்ளது", "naan bus la poven",
                                                              "my office is in Chennai"))
        self.assertEqual(self.ids(found), [0])

    def test_tanglish_matches_latin_transliteration(self):
        found = retrieval.retrieve("office bus la", self.docs("naan office-ku bus la poven", "en veedu Chennai la irukku",
                                                              "அலுவலகம் சென்னை"))
        self.assertEqual(self.ids(found)[0], 0)
        self.assertNotIn(2, self.ids(found))
        self.assertEqual(self.ids(retrieval.retrieve("veedu", self.docs("en veedu Chennai la irukku", "naan office"))), [0])

    def test_mixed_script_query_hits_both_languages(self):
        found = retrieval.retrieve("Chennai அலுவலகம்", self.docs("my office is in Chennai", "என் அலுவலகம் அங்கே", "milk"))
        self.assertEqual(sorted(self.ids(found)), [0, 1])

    def test_importance_and_recency_rerank_relevant_documents_only(self):
        now = "2026-12-18T12:00:00+00:00"
        same = "deploy checklist for the portal"
        docs = [retrieval.Document("old-low", same, created="2025-01-01T00:00:00+00:00", importance=0.1),
                retrieval.Document("new-high", same, created="2026-12-17T00:00:00+00:00", importance=0.9),
                retrieval.Document("irrelevant", "pasta recipe", created="2026-12-18T11:00:00+00:00", importance=1.0)]
        found = retrieval.retrieve("portal deploy", docs, now=now)
        self.assertEqual([d.id for d, _ in found], ["new-high", "old-low"])

    def test_embedding_hook_is_optional_and_failure_falls_back(self):
        docs = self.docs("alpha beta", "gamma delta")

        def broken(texts):
            raise RuntimeError("model not running")

        self.assertEqual(self.ids(retrieval.retrieve("alpha", docs, embed_fn=broken)), [0])
        # a semantic hook can lift a document with no shared terms
        vectors = {"car": [1, 0], "alpha beta": [0, 1], "gamma delta": [1, 0.1]}
        found = retrieval.retrieve("car", docs, embed_fn=lambda texts: [vectors[t] for t in texts])
        self.assertEqual(self.ids(found)[0], 1)

    def test_empty_inputs_and_limit(self):
        self.assertEqual(retrieval.retrieve("", self.docs("a b")), [])
        self.assertEqual(retrieval.retrieve("x", []), [])
        many = self.docs(*[f"portal note {i}" for i in range(10)])
        self.assertEqual(len(retrieval.retrieve("portal", many, limit=3)), 3)


class SummaryTests(unittest.TestCase):
    def test_keeps_decisions_names_paths_numbers_and_open_questions(self):
        summary = summarize.summarize_turns(TRANSCRIPT, max_tokens=300)
        text = summary.text
        self.assertTrue(text.startswith("[SUMMARY"), text)
        for kept in ("PostgreSQL", "5433", "D:\\work\\kenverse\\config\\staging.yaml", "Priya",
                     "What should we name the release branch?"):
            self.assertIn(kept, text)
        self.assertEqual(summary.method, "extractive")

    def test_never_invents_content_every_line_is_quoted_from_the_source(self):
        summary = summarize.summarize_turns(TRANSCRIPT, max_tokens=300)
        source = " ".join(" ".join(t[k] for k in ("user", "reply")) for t in TRANSCRIPT)
        for line in summary.text.splitlines()[1:]:
            quoted = line.split(": ", 1)[1].rstrip("…")
            self.assertIn(quoted, source)

    def test_respects_its_token_budget_and_marks_itself(self):
        for budget in (40, 80, 160):
            summary = summarize.summarize_turns(TRANSCRIPT * 5, max_tokens=budget)
            self.assertLessEqual(context.estimate_tokens(summary.text), budget)
            self.assertTrue(summary.text == "" or summary.text.startswith("[SUMMARY"))
        self.assertEqual(summarize.summarize_turns([], max_tokens=100).text, "")

    def test_model_hook_is_used_only_when_grounded_and_in_budget(self):
        calls = []

        def good(transcript, max_tokens):
            calls.append(max_tokens)
            return "They chose PostgreSQL on port 5433."

        summary = summarize.summarize_turns(TRANSCRIPT, max_tokens=200, summarize_fn=good)
        self.assertEqual(summary.method, "model")
        self.assertIn("written by the local model", summary.text)
        invented = summarize.summarize_turns(TRANSCRIPT, max_tokens=200,
                                             summarize_fn=lambda t, m: "They chose port 9999 on /etc/secret/path.")
        self.assertEqual(invented.method, "extractive")                     # invented numbers / paths: rejected
        toolong = summarize.summarize_turns(TRANSCRIPT, max_tokens=60, summarize_fn=lambda t, m: "PostgreSQL " * 200)
        self.assertEqual(toolong.method, "extractive")

        def broken(transcript, max_tokens):
            raise RuntimeError("down")

        self.assertEqual(summarize.summarize_turns(TRANSCRIPT, max_tokens=200, summarize_fn=broken).method, "extractive")

    def test_model_summary_cannot_drop_what_must_be_kept(self):
        lazy = summarize.summarize_turns(TRANSCRIPT, max_tokens=300, summarize_fn=lambda t, m: "They talked about a project.")
        self.assertEqual(lazy.method, "model")
        self.assertTrue(lazy.text.startswith("[SUMMARY"))
        for kept in ("PostgreSQL", "5433", "D:\\work\\kenverse\\config\\staging.yaml", "Priya",
                     "What should we name the release branch?"):
            self.assertIn(kept, lazy.text)                      # appended verbatim although the model left them out
        self.assertLessEqual(context.estimate_tokens(lazy.text), 300)

    def test_rolling_over_a_model_or_given_summary_carries_its_text_forward(self):
        model = summarize.summarize_turns(TRANSCRIPT, max_tokens=300,
                                          summarize_fn=lambda t, m: "The team is building the Kenverse portal for Aster.")
        rolled = summarize.roll(model, [turn("Also the deadline is 14 January 2027.", "Added.")], max_tokens=300)
        self.assertIn("Aster", rolled.text)
        self.assertIn("earlier summary:", rolled.text)
        self.assertIn("14 January 2027", rolled.text)
        plain = summarize.roll(summarize.given("User likes tea. Port is 7777."), [turn("Use Redis for caching.", "ok")],
                               max_tokens=200)
        self.assertIn("Port is 7777", plain.text)
        self.assertIn("Redis", plain.text)

    def test_a_plain_text_summary_survives_when_long_turns_are_added(self):
        many = [turn(f"filler {i}", "fine") for i in range(30)]
        result = context.build_context("anything", budget_tokens=500, turns=many, summary="Earlier: the vault code word is kiwi-42.")
        self.assertIn("kiwi-42", result.text)
        self.assertIn("[SUMMARY", result.text)

    def test_rolling_carries_old_lines_forward_and_round_trips(self):
        first = summarize.summarize_turns(TRANSCRIPT, max_tokens=200)
        more = [turn("Also the deadline is 14 January 2027.", "Added."), turn("Fine.", "Okay.")]
        rolled = summarize.roll(first, more, max_tokens=200)
        self.assertIn("5433", rolled.text)
        self.assertIn("14 January 2027", rolled.text)
        self.assertEqual(rolled.turns, len(TRANSCRIPT) + 2)
        again = summarize.Summary.from_dict(rolled.to_dict())
        self.assertEqual(again.text, rolled.text)


class BudgetTests(unittest.TestCase):
    def test_everything_fits_when_the_budget_is_generous(self):
        result = context.build_context("Which port did we pick?", budget_tokens=2000, turns=TRANSCRIPT,
                                       memories=["The user prefers short answers."], project_memory=["Repo uses pytest."],
                                       plan=make_plan(), checkpoint={"notes": "invoices collected"})
        self.assertFalse(result.over_budget)
        self.assertLessEqual(result.tokens, 2000)
        for part in ("Which port did we pick?", "Active plan", "prefers short answers", "Repo uses pytest",
                     "invoices collected", "Conversation so far"):
            self.assertIn(part, result.text)
        self.assertTrue(result.text.rstrip().endswith("Which port did we pick?"))

    def test_budget_is_never_exceeded_unless_mandatory_parts_alone_do(self):
        many = [turn(f"Question number {i} about the portal and its settings", "A fairly long reply " * 8)
                for i in range(40)]
        for budget in (120, 200, 400, 900):
            result = context.build_context("What now?", budget_tokens=budget, turns=many, memories=["m " * 50] * 5,
                                           project_memory=["p " * 50] * 5, plan=make_plan())
            self.assertLessEqual(result.tokens, budget, budget)
            self.assertLessEqual(context.estimate_tokens(result.text), budget)
            self.assertIn("What now?", result.text)
            self.assertIn("Compress them into invoices.zip", result.text)       # the plan survives every budget

    def test_request_and_plan_are_never_dropped_even_over_budget(self):
        big_request = "Please do the thing. " * 100
        result = context.build_context(big_request, budget_tokens=10, turns=TRANSCRIPT, memories=["x"], plan=make_plan())
        self.assertTrue(result.over_budget)
        self.assertIn(big_request, result.text)                              # not truncated
        self.assertIn("Ship the invoice archive", result.text)
        self.assertNotIn("Conversation so far", result.text)                 # everything optional went

    def test_plan_gets_more_compact_not_dropped(self):
        plan = planner.Plan(goal="Big job", steps=[planner.Step(id=f"s{i}", title=f"Step number {i} does work",
                                                                status="done" if i < 20 else "pending")
                                                   for i in range(25)])
        full = context.render_plan(plan.to_dict())
        compact = context.render_plan(plan.to_dict(), max_tokens=context.estimate_tokens(full) // 2)
        self.assertLess(len(compact), len(full))
        self.assertIn("20 steps finished", compact)
        self.assertIn("Step number 24", compact)
        self.assertNotIn("Step number 3 ", compact)
        tiny = context.render_plan(plan.to_dict(), max_tokens=1)
        self.assertIn("Big job", tiny)

    def test_priority_recent_turns_beat_summary_and_memory_when_tight(self):
        many = [turn(f"Chat line {i} " + "word " * 30, "reply " * 30) for i in range(30)]
        result = context.build_context("Next?", budget_tokens=260, turns=many, memories=["memory item " * 20],
                                       plan=make_plan())
        self.assertIn("Chat line 29", result.text)
        self.assertGreater(result.sections["recent"], 0)
        self.assertTrue(result.dropped)

    def test_unused_share_flows_to_other_sections(self):
        result = context.build_context("Q?", budget_tokens=400, turns=[], memories=["fact one", "fact two"] + ["f " * 40] * 6)
        self.assertGreater(result.sections["retrieved"], int(400 * context.SHARES["retrieved"]))

    def test_truncation_is_marked_and_reported(self):
        result = context.build_context("Q?", budget_tokens=120, memories=["long memory " * 200])
        self.assertIn("…[truncated]", result.text)
        self.assertIn("retrieved memory", result.truncated)
        self.assertLessEqual(result.tokens, 120)

    def test_pluggable_estimator_is_honoured(self):
        words = lambda text: len(str(text).split())  # noqa: E731
        result = context.build_context("one two three", budget_tokens=60, turns=TRANSCRIPT, estimator=words)
        self.assertLessEqual(words(result.text), 60)

    def test_sensitive_items_are_withheld_when_not_allowed(self):
        items = [{"text": "Takes medicine X at night", "sensitive": True}, {"text": "Likes tea", "sensitive": False}]
        withheld = context.build_context("Q?", budget_tokens=400, memories=items, allow_sensitive=False)
        self.assertNotIn("medicine", withheld.text)
        self.assertIn("Likes tea", withheld.text)
        self.assertTrue(any("sensitive" in d for d in withheld.dropped))
        shown = context.build_context("Q?", budget_tokens=400, memories=items, allow_sensitive=True)
        self.assertIn("medicine", shown.text)

    def test_request_can_be_left_to_the_caller(self):
        result = context.build_context("Where is it?", budget_tokens=300, turns=TRANSCRIPT, include_request=False)
        self.assertNotIn("Where is it?", result.text)
        self.assertTrue(result.text.rstrip().endswith("Now the user says:"))
        self.assertGreater(result.tokens, context.estimate_tokens(result.text))     # request tokens still reserved

    def test_checkpoint_plan_is_used_when_no_plan_is_passed(self):
        result = context.build_context("go on", budget_tokens=500, checkpoint={"plan": make_plan().to_dict()})
        self.assertIn("Verify the archive opens", result.text)


class LongConversationTests(unittest.TestCase):
    def transcript(self):
        turns = []
        for index in range(1, 201):
            if index == 3:
                turns.append(turn("Remember: the staging server is db-stage-07 and the admin port is 8443.", "Noted."))
            else:
                turns.append(turn(f"Filler message {index} about the weather, lunch and cricket scores today.",
                                  f"Reply {index}: sounds good, anything else?"))
        return turns

    def test_fact_from_turn_3_is_in_the_context_at_turn_200_within_budget(self):
        turns = self.transcript()
        budget = 450
        result = context.build_context("What was the admin port of the staging server?", budget_tokens=budget,
                                       turns=turns)
        self.assertIn("8443", result.text)
        self.assertIn("db-stage-07", result.text)
        self.assertLessEqual(result.tokens, budget)

    def test_fact_survives_in_the_summary_alone_when_no_passage_retrieval(self):
        result = context.build_context("anything?", budget_tokens=450, turns=self.transcript(), older_passages=0)
        self.assertIn("8443", result.text)                     # salient (number + decision words) so the summary kept it
        self.assertIn("[SUMMARY", result.text)

    def test_continuity_in_tamil(self):
        turns = [turn(f"வெறும் பேச்சு {i}", "சரி") for i in range(100)]
        turns[2] = turn("என் அலுவலகம் சென்னை அண்ணா நகரில் உள்ளது", "குறித்துக்கொண்டேன்")
        result = context.build_context("அலுவலகம் எங்கே", budget_tokens=500, turns=turns)
        self.assertIn("அண்ணா நகரில்", result.text)
        self.assertLessEqual(result.tokens, 500)


class CheckpointTests(IsolatedState):
    def test_plan_round_trips_through_the_task_engine_checkpoint(self):
        engine = tasks.Engine(workers=1)
        seen = {}

        def handler(ctx):
            plan = make_plan()
            context.save_plan_checkpoint(ctx, plan, notes="halfway")
            seen["id"] = ctx.id

        engine.handle("m5_test", handler)
        task_id = engine.submit("m5_test", {}, title="checkpoint test")
        engine.run_due(wait=True)
        engine.shutdown()
        loaded = context.load_plan_checkpoint(task_id)
        self.assertEqual(loaded.goal, "Ship the invoice archive")
        self.assertEqual([s.id for s in loaded.ready()], [])               # b is running, c waits for it
        self.assertEqual(tasks.get(task_id)["checkpoint"]["notes"], "halfway")
        self.assertIsNone(context.load_plan_checkpoint("no-such-task"))


if __name__ == "__main__":
    unittest.main()
