"""The Help Center routes (/api/v1/help): sign-in, shapes, language, ask with and without the model, diagnostics click, feedback."""
import json
from unittest import mock

from jarvis_core import help_ai, help_diagnostics, help_service, permissions, state
from tests.test_models_recommendation import SignedIn

BASE = "/api/v1/help"


class HelpRoutes(SignedIn):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(state, "paused", return_value=False))
        self.enterContext(mock.patch.object(help_ai, "local_rewriter", side_effect=AssertionError("no model in a route test")))

    def get(self, path, **params):
        return self.desk.get(BASE + path, headers=self.auth, params=params)

    def post(self, path, **body):
        return self.desk.post(BASE + path, headers=self.auth, json=body)

    def test_every_route_needs_a_sign_in(self):
        for path in ("/categories", "/search?q=x", "/article/con.pair-phone", "/faq", "/flows", "/context?screen=chat"):
            self.assertEqual(self.desk.get(BASE + path).status_code, 401, path)
        for path in ("/troubleshoot/run", "/diagnostics/preview", "/feedback", "/ask"):
            self.assertIn(self.desk.post(BASE + path, json={}).status_code, (401, 403), path)

    def test_post_routes_are_classified(self):
        for path in ("/troubleshoot/run", "/diagnostics/preview", "/feedback", "/ask"):
            self.assertIn(BASE + path, permissions.ROUTES)

    def test_categories_search_and_article(self):
        cats = self.get("/categories").json()
        self.assertEqual(len(cats["categories"]), 10)
        self.assertEqual(cats["counts"]["articles"], 69)
        hits = self.get("/search", q="my phone cannot connect", lang="en").json()["results"]
        self.assertEqual(hits[0]["id"], "con.phone-cannot-connect")
        everything = self.get("/search", q="").json()["results"]
        self.assertGreater(len(everything), 40)
        article = self.get("/article/con.phone-cannot-connect").json()
        self.assertTrue(article["body"] and article["related"])
        self.assertEqual(self.get("/article/no.such").status_code, 404)

    def test_tamil_and_fallback(self):
        faq_ta = self.get("/faq", lang="ta").json()["faq"]
        self.assertTrue(any(item["language_shown"] == "ta" for item in faq_ta))
        self.assertTrue(any(item["tamil_fallback"] for item in faq_ta))
        self.assertTrue(all(not item["tamil_reviewed"] for item in faq_ta))

    def test_search_context_keeps_only_a_registered_screen(self):
        ok = self.get("/search", q="slow", screen="ai-hub").json()["results"]
        odd = self.get("/search", q="slow", screen="x" * 30 + "<script>").json()["results"]
        self.assertTrue(ok and odd)

    def test_ask_without_the_model_shows_the_articles_and_verified_actions(self):
        answer = self.post("/ask", question="Why is my AI slow?", context={"screen": "ai-hub"}).json()
        self.assertEqual(answer["mode"], "offline")
        self.assertIsNone(answer["answer"])
        self.assertEqual(answer["sources"][0]["id"], answer["articles"][0]["id"])
        self.assertTrue(answer["actions"])
        self.assertTrue(all(a["action"].startswith("desktop.") for a in answer["actions"]))

    def test_ask_with_rewrite_uses_the_model_text_but_not_for_actions(self):
        with mock.patch.object(help_ai, "local_rewriter", return_value="Close other apps, then pick a smaller model."):
            answer = self.post("/ask", question="Why is my AI slow?", rewrite=True).json()
        self.assertEqual(answer["mode"], "model")
        self.assertIn("smaller model", answer["answer"])
        offline = self.post("/ask", question="Why is my AI slow?").json()
        self.assertEqual(answer["actions"], offline["actions"])
        self.assertEqual(answer["articles"], offline["articles"])

    def test_ask_falls_back_when_the_model_fails(self):
        with mock.patch.object(help_ai, "local_rewriter", side_effect=RuntimeError("down")):
            answer = self.post("/ask", question="Why is my AI slow?", rewrite=True).json()
        self.assertEqual(answer["mode"], "offline")
        self.assertTrue(answer["articles"])

    def test_ask_with_no_match_is_honest(self):
        answer = self.post("/ask", question="zzqx plorp").json()
        self.assertFalse(answer["matched"])
        self.assertEqual(answer["articles"], [])
        self.assertEqual(answer["actions"], [])

    def test_bodies_follow_the_shared_reader(self):
        raw = self.desk.post(BASE + "/ask", headers={**self.auth, "Content-Type": "text/plain"}, content="hi")
        self.assertEqual(raw.status_code, 415)
        bad = self.desk.post(BASE + "/ask", headers={**self.auth, "Content-Type": "application/json"}, content="[1]")
        self.assertEqual(bad.status_code, 400)
        big = self.desk.post(BASE + "/ask", headers=self.auth, json={"question": "a" * 20000})
        self.assertEqual(big.status_code, 413)

    def test_troubleshoot_runs_on_the_snapshot_it_is_given(self):
        done = self.post("/troubleshoot/run", flow_id="no_model_installed", snapshot={"installed_model_count": 0}).json()
        self.assertEqual(done["flow_id"], "no_model_installed")
        self.assertEqual(self.post("/troubleshoot/run", flow_id="nope").status_code, 400)

    def test_diagnostics_need_a_confirmation_and_show_only_allowed_fields(self):
        sources = {"version": lambda: {"app_version": "2.0.0"}, "inventory": lambda: {"free_memory_gb": 8, "token": "sk-SECRET"}}
        self.enterContext(mock.patch.object(help_diagnostics, "DEFAULT_SOURCES", sources))
        self.assertGreaterEqual(self.post("/diagnostics/preview").status_code, 400)  # no click, no read
        shown = self.post("/diagnostics/preview", confirmed=True)
        self.assertEqual(shown.status_code, 200, shown.text)
        self.assertNotIn("SECRET", shown.text)
        self.assertIn("app_version", {row["field"] for row in shown.json()["rows"]})

    def test_feedback_is_saved_locally_and_bounded(self):
        saved = self.post("/feedback", kind="incorrect", article_id="con.pair-phone", note="Step 2 is wrong. " + "C:" + chr(92) + "Users" + chr(92) + "bob" + chr(92) + "x.txt")
        self.assertEqual(saved.status_code, 200, saved.text)
        lines = (state.ROOT / "help_feedback.jsonl").read_text(encoding="utf-8").splitlines()
        entry = json.loads(lines[-1])
        self.assertEqual(entry["kind"], "incorrect")
        self.assertNotIn("bob", entry["note"])
        self.assertEqual(self.post("/feedback", kind="bogus").status_code, 400)
        self.assertEqual(self.post("/feedback", kind="helpful", article_id="x.y").status_code, 400)
        for _ in range(3):
            self.post("/feedback", kind="helpful")
        self.assertEqual(help_service.feedback_count(), 4)
