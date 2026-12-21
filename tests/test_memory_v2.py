"""Intelligence 2.0 M5: scoped memory (user / project / app), retrieval policy, inspection API and routes, and the
memory_v2 flag's regression guarantee. Everything runs in a temporary data folder (tests.test_core.IsolatedState)."""
import json
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import conversation, memory_v2 as store, permissions, state, storage  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

PROJECT_A = os.path.join(os.path.abspath(os.sep), "work", "Kenverse-Portal")
PROJECT_B = os.path.join(os.path.abspath(os.sep), "work", "other-repo")


class StoreTests(IsolatedState):
    def audit_lines(self):
        if not state.AUDIT.exists():
            return []
        return [json.loads(line) for line in state.AUDIT.read_text(encoding="utf-8").splitlines()]

    def test_flag_exists_and_defaults_off(self):
        self.assertIs(state.DEFAULTS["memory_v2"], False)
        self.assertFalse(store.enabled())
        self.assertEqual(storage.schema_version(), len(storage.MIGRATIONS))

    def test_every_record_has_source_time_scope_and_sensitive_flag(self):
        item = store.add("I prefer answers in Tamil", "user", source="user")
        for field in ("id", "scope", "scope_key", "source", "created", "updated", "sensitive", "importance", "text"):
            self.assertIn(field, item)
        self.assertEqual((item["scope"], item["source"], item["sensitive"]), ("user", "user", False))
        self.assertTrue(item["created"].startswith("20"))
        project = store.add("Uses pytest", "project", PROJECT_A, source="assistant", sensitive=True)
        self.assertEqual(project["scope"], "project")
        self.assertEqual(project["source"], "assistant")
        self.assertTrue(project["sensitive"])
        app = store.add("Profile Work is the second one", "app", "Chrome.exe ")
        self.assertEqual(app["scope_key"], "chrome.exe")
        for bad in (("x", "galaxy", ""), ("x", "project", ""), ("x", "app", "")):
            with self.assertRaises(ValueError):
                store.add(*bad)
        with self.assertRaises(ValueError):
            store.add("fine", "user", source="the internet")

    def test_secrets_and_empty_text_are_refused(self):
        for text in ("my password is hunter2", "key sk-abcdefghijklmnopqrstuvwx", "", "  ", "x" * 1001):
            with self.assertRaises(ValueError):
                store.add(text)
        self.assertEqual(store.list_items(), [])

    def test_duplicate_is_not_stored_twice(self):
        first = store.add("Likes short answers")
        again = store.add("  Likes   short answers ")
        self.assertTrue(again["duplicate"])
        self.assertEqual(first["id"], again["id"])
        self.assertEqual(len(store.list_items()), 1)
        self.assertEqual(len(store.list_items("project")), 0)

    @unittest.skipUnless(sys.platform == "win32", "Windows-only behaviour")
    def test_list_get_update_delete_export(self):
        a = store.add("Alpha note", "user", importance=0.2, tags=["Work", "work", "x y"])
        b = store.add("Beta note", "project", PROJECT_A)
        self.assertEqual(a["tags"], ["work", "x y"])
        self.assertEqual([i["id"] for i in store.list_items()], [b["id"], a["id"]])           # newest first
        self.assertEqual([i["id"] for i in store.list_items("project", PROJECT_A.upper())], [b["id"]])
        self.assertEqual(store.get(a["id"])["text"], "Alpha note")
        self.assertIsNone(store.get(9999))
        changed = store.update(a["id"], text="Alpha note, edited", sensitive=True, importance=0.9)
        self.assertEqual((changed["text"], changed["sensitive"], changed["importance"], changed["source"], changed["created"]),
                         ("Alpha note, edited", True, 0.9, "user", a["created"]))
        with self.assertRaises(ValueError):
            store.update(a["id"], text="the password is xyz")
        with self.assertRaises(ValueError):
            store.update(a["id"], importance=3)
        self.assertIsNone(store.update(9999, text="nothing"))
        document = store.export()
        self.assertEqual((document["format"], document["count"]), ("iris-memory-v2", 2))
        self.assertEqual(store.export("project")["count"], 1)
        self.assertTrue(store.delete(a["id"]))
        self.assertFalse(store.delete(a["id"]))
        self.assertIsNone(store.get(a["id"]))

    def test_every_change_is_audited_without_the_text(self):
        item = store.add("Diary line about Priya", sensitive=True)
        store.update(item["id"], importance=0.7)
        store.export()
        store.delete(item["id"])
        entries = [e for e in self.audit_lines() if e["kind"] == "memory_v2"]
        self.assertEqual([e["outcome"] for e in entries], ["add", "update", "export", "delete"])
        self.assertNotIn("Priya", state.AUDIT.read_text(encoding="utf-8"))

    def test_writes_stop_when_memory_is_off_or_paused_but_deleting_still_works(self):
        item = store.add("Keep me")
        (state.ROOT / "memory-disabled").touch()
        with self.assertRaises(ValueError):
            store.add("new")
        with self.assertRaises(ValueError):
            store.update(item["id"], text="changed")
        self.assertTrue(store.delete(item["id"]))
        (state.ROOT / "memory-disabled").unlink()
        state.pause()
        self.addCleanup(state.resume)
        with self.assertRaises(ValueError):
            store.add("while paused")


class RetrievalScopeTests(IsolatedState):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(store, "_privacy_on", return_value=False)
        patch.start()
        self.addCleanup(patch.stop)
        store.add("I prefer concise answers in Tamil", "user")
        store.add("Deploys to staging happen from the release branch", "project", PROJECT_A)
        store.add("Deploys for the other repo use docker compose", "project", PROJECT_B)
        store.add("Budgets live in D:/Finance/budget.xlsx", "app", "excel.exe")
        store.add("Profile Work is the second chrome profile", "app", "chrome.exe")

    def texts(self, found):
        return sorted(item["text"] for items in found.values() for item in items)

    def test_only_the_current_project_and_app_are_searched(self):
        found = store.retrieve_for_context("how do deploys to staging work", project=PROJECT_A)
        self.assertEqual(self.texts(found), ["Deploys to staging happen from the release branch"])
        other = store.retrieve_for_context("how do deploys work", project=PROJECT_B)
        self.assertEqual(self.texts(other), ["Deploys for the other repo use docker compose"])
        none = store.retrieve_for_context("how do deploys work")            # no project: project memory is invisible
        self.assertEqual(self.texts(none), [])

    def test_app_scope_is_keyed_by_app_name(self):
        found = store.retrieve_for_context("where are my budgets", app="Excel.EXE")
        self.assertEqual(self.texts(found), ["Budgets live in D:/Finance/budget.xlsx"])
        self.assertEqual(self.texts(store.retrieve_for_context("where are my budgets", app="chrome.exe")), [])

    def test_never_the_whole_store_only_what_matches_the_query(self):
        for number in range(30):
            store.add(f"Unrelated fact number {number} about gardening", "user")
        found = store.retrieve_for_context("tamil answers", project=PROJECT_A, app="excel.exe", limit=6)
        self.assertEqual(self.texts(found), ["I prefer concise answers in Tamil"])
        self.assertEqual(store.retrieve_for_context("zebra unicorn"), {"user": [], "project": [], "app": []})
        self.assertEqual(store.retrieve_for_context("   "), {"user": [], "project": [], "app": []})

    def test_tamil_tanglish_and_english_memories_are_found_by_exact_terms(self):
        store.add("என் அலுவலகம் சென்னை அண்ணா நகரில் உள்ளது", "user")
        store.add("naan daily office-ku bus la poven", "user")
        store.add("My manager is Priya", "user")
        tamil = store.retrieve_for_context("அலுவலகம் எங்கே")
        self.assertEqual(self.texts(tamil), ["என் அலுவலகம் சென்னை அண்ணா நகரில் உள்ளது"])
        tanglish = store.retrieve_for_context("bus la office")
        self.assertIn("naan daily office-ku bus la poven", self.texts(tanglish))
        english = store.retrieve_for_context("who is my manager")
        self.assertEqual(self.texts(english), ["My manager is Priya"])

    def test_deleting_removes_it_from_retrieval_immediately(self):
        item = store.add("The wifi router is behind the TV", "user")
        self.assertEqual(len(store.retrieve_for_context("where is the wifi router")["user"]), 1)
        self.assertEqual(len(store.search("router")), 1)
        store.delete(item["id"])
        self.assertEqual(store.retrieve_for_context("where is the wifi router"), {"user": [], "project": [], "app": []})
        self.assertEqual(store.search("router"), [])
        self.assertNotIn("router", json.dumps(store.export()))

    def test_importance_ranks_relevant_records(self):
        store.add("deploy tip low importance", "user", importance=0.0)
        store.add("deploy tip high importance", "user", importance=1.0)
        first = store.retrieve_for_context("deploy tip")["user"][0]
        self.assertEqual(first["text"], "deploy tip high importance")

    def test_search_for_inspection_can_cover_every_scope_or_one(self):
        self.assertEqual(len(store.search("deploys")), 2)
        self.assertEqual(len(store.search("deploys", "project", PROJECT_A)), 1)
        with self.assertRaises(ValueError):
            store.search("")


class PolicyTests(IsolatedState):
    def setUp(self):
        super().setUp()
        self.privacy = mock.patch.object(store, "_privacy_on", return_value=False)
        self.privacy.start()
        self.addCleanup(self.privacy.stop)
        self.plain = store.add("The staging server runs on port 8443", "user")
        self.private = store.add("My doctor appointment about the staging checkup is on Friday", "user", sensitive=True)

    def found(self, for_cloud, settings=None):
        policy = store.context_policy(for_cloud, settings or {})
        return policy, store.retrieve_for_context("staging", policy=policy)["user"]

    def test_local_brain_sees_everything_including_sensitive(self):
        policy, items = self.found(False)
        self.assertTrue(policy["allowed"])
        self.assertEqual(len(items), 2)

    def test_privacy_mode_withholds_sensitive_records(self):
        with mock.patch.object(store, "_privacy_on", return_value=True):
            policy, items = self.found(False)
        self.assertEqual([i["text"] for i in items], [self.plain["text"]])
        with mock.patch("jarvis_core.privacy_mode._journal", side_effect=OSError("unreadable")):
            self.privacy.stop()
            try:
                self.assertTrue(store._privacy_on())                       # unreadable journal fails closed
            finally:
                self.privacy.start()

    def test_cloud_brain_gets_nothing_without_the_owners_consent(self):
        with mock.patch("jarvis_core.runtime.cloud_for_all", return_value=False):
            policy, items = self.found(True)
        self.assertFalse(policy["allowed"])
        self.assertEqual(items, [])

    def test_strict_local_mode_blocks_the_cloud_even_with_consent_settings(self):
        settings = {"local_only_mode": True, "cloud_scope": "all", "cloud_brain": True}
        with mock.patch("jarvis_core.runtime.cloud_for_all", return_value=True):   # even if something said yes
            policy, items = self.found(True, settings)
        self.assertFalse(policy["allowed"])
        self.assertIn("strict", policy["why"])
        self.assertEqual(items, [])

    def test_consent_allows_only_records_created_since_the_consent(self):
        since = "2099-01-01T00:00:00+05:30"
        settings = {"cloud_consent": {"since": since}}
        with mock.patch("jarvis_core.runtime.cloud_for_all", return_value=True):
            policy, items = self.found(True, settings)
            self.assertTrue(policy["allowed"])
            self.assertEqual(items, [])                                     # everything stored is older than the consent
            earlier = {"cloud_consent": {"since": "2000-01-01T00:00:00+05:30"}}
            _, items = self.found(True, earlier)
            self.assertEqual(len(items), 2)                                 # consent covers sensitive too
            with mock.patch.object(store, "_privacy_on", return_value=True):
                _, items = self.found(True, earlier)
            self.assertEqual([i["text"] for i in items], [self.plain["text"]])

    def test_cloud_gate_uses_the_real_runtime_logic_not_a_copy(self):
        # no cloud brain configured on this fresh data folder: runtime.cloud_for_all is False, so nothing is allowed
        policy = store.context_policy(True, state.load_settings())
        self.assertFalse(policy["allowed"])


class AssistantRegressionTests(IsolatedState):
    """With memory_v2 off the assistant builds its context exactly as before; with it on, it uses the budgeted builder."""

    front_app = ""

    def run_request(self, prompt="please tell me about the staging port", **settings):
        import assistant
        from jarvis_core import brain_profiles, runtime

        seen = {}

        def build(*args, **kwargs):
            seen.update(context=kwargs.get("context"), cloud_context=kwargs.get("cloud_context"))
            raise brain_profiles.ReflexOnly("stub")

        state.save_settings(settings)
        with mock.patch.object(runtime, "build", build), mock.patch("jarvis_core.router.handle", return_value=None), \
                mock.patch.object(store, "_privacy_on", return_value=False), \
                mock.patch.object(store, "_foreground_app", return_value=self.front_app):
            assistant._run_request(prompt, "m", "dashboard", cancel=state.start_request("dashboard"))
        return seen

    def history(self):
        conversation.add("What port did we choose for staging?", "Port 8443.", [], "local", "dashboard")
        conversation.add("And the database?", "PostgreSQL.", [{"name": "x", "success": True}], "cloud", "dashboard")

    def test_flag_off_context_is_byte_identical_to_the_classic_builder(self):
        self.history()
        expected_local, expected_cloud = conversation.context(), conversation.context(cloud=True)
        self.assertTrue(expected_local)
        with mock.patch.object(store, "assistant_context", side_effect=AssertionError("must not run")):
            seen = self.run_request(memory_v2=False)
        self.assertEqual(seen["context"], expected_local)
        self.assertEqual(seen["cloud_context"], expected_cloud)
        self.assertEqual(self.run_request()["context"], expected_local)        # default is off too

    def test_flag_on_uses_the_budgeted_context_with_scoped_memory(self):
        self.history()
        store.add("The staging port is always 8443 on the release host", "user")
        seen = self.run_request(memory_v2=True)
        self.assertIn("8443", seen["context"])
        self.assertIn("Relevant things remembered", seen["context"])
        self.assertTrue(seen["context"].rstrip().endswith("Now the user says:"))
        self.assertNotIn("Relevant things remembered", seen["cloud_context"])   # no cloud consent: no memories to the cloud
        self.assertNotIn("staging port is always", seen["cloud_context"])


    def test_project_and_front_app_memory_reach_the_prompt_only_when_they_match(self):
        store.add("Staging deploys use the release branch", "project", PROJECT_A)
        store.add("Staging notes for the other repo", "project", PROJECT_B)
        store.add("In excel the staging budget is in D:/Finance", "app", "excel.exe")
        self.front_app = "Excel.exe"
        seen = self.run_request("what about the staging stuff", memory_v2=True, memory_v2_project=PROJECT_A)
        self.assertIn("release branch", seen["context"])
        self.assertIn("D:/Finance", seen["context"])
        self.assertNotIn("other repo", seen["context"])
        self.front_app = ""
        seen = self.run_request("what about the staging stuff", memory_v2=True, memory_v2_project="")
        self.assertNotIn("release branch", seen["context"])
        self.assertNotIn("D:/Finance", seen["context"])

    def test_old_turns_are_rolled_into_a_persisted_summary_for_the_local_brain_only(self):
        window = [{"time": f"2026-12-18T10:{i:02d}:00+05:30", "user": f"Message {i} about nothing much",
                   "reply": "ok", "tools": "", "brain": "local", "channel": "dashboard", "unfinished": False}
                  for i in range(1, 15)]
        window[1]["user"] = "We decided the build server is build-07 and its port is 9911."
        window[1]["brain"] = "cloud"
        with mock.patch.object(conversation, "recent", return_value=window):
            summary, pending = store.fold_window(window)
            self.assertEqual(len(pending), store.WINDOW_KEEP)
            self.assertIn("9911", summary.text)
            self.assertEqual(store.rolling_state()[1], window[3]["time"])          # folded up to the 4th turn
            again, pending_again = store.fold_window(window)                      # nothing new to fold
            self.assertEqual((again.text, len(pending_again)), (summary.text, store.WINDOW_KEEP))
            self.front_app = ""
            seen = self.run_request("which port does the build server use", memory_v2=True)
            self.assertIn("9911", seen["context"])
            self.assertNotIn("[SUMMARY", seen["cloud_context"])                    # the summary never goes to a cloud build
        with mock.patch.object(conversation, "recent", return_value=[]):          # the conversation went idle
            self.assertEqual(store.fold_window([]), (None, []))
        self.assertEqual(store.rolling_state(), (None, ""))


class BigStoreTests(IsolatedState):
    def test_export_search_and_retrieval_see_every_record_not_just_the_newest_page(self):
        with mock.patch.object(store, "_privacy_on", return_value=False):
            store.add("The ancient zebra fact lives at the bottom", "user")
            with __import__("contextlib").closing(storage.connect()) as connection:
                connection.execute("BEGIN")
                for number in range(520):
                    connection.execute(
                        "INSERT INTO memory_items (scope, scope_key, text, source, created, updated) VALUES "
                        "('user', '', ?, 'import', '2026-12-01T00:00:00+05:30', '2026-12-01T00:00:00+05:30')",
                        (f"filler record {number} about gardening",))
                connection.execute("COMMIT")
            self.assertEqual(store.export()["count"], 521)
            self.assertEqual(len(store.list_items(limit=10)), 10)
            self.assertEqual(len(store.list_items(limit=9999)), 500)               # a page is capped, "all" is not
            self.assertEqual([i["text"] for i in store.search("zebra")], ["The ancient zebra fact lives at the bottom"])
            found = store.retrieve_for_context("zebra fact")
            self.assertEqual(len(found["user"]), 1)


class RouteTests(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server
        from starlette.testclient import TestClient

        from jarvis_server import web

        self.client = TestClient(server.build_app(), client=("127.0.0.1", 50123), raise_server_exceptions=False)
        patch = mock.patch.object(web, "authorized", return_value=True)
        patch.start()
        self.addCleanup(patch.stop)

    def test_routes_are_classified_for_the_permission_inventory(self):
        for path, action in (("/api/v1/memory/v2/add", "memory.v2.write"), ("/api/v1/memory/v2/update", "memory.v2.write"),
                             ("/api/v1/memory/v2/delete", "memory.v2.delete")):
            self.assertEqual(permissions.ROUTES[path], action)
        here = permissions.Caller("desktop", "", True)
        self.assertEqual(permissions.authorize("memory.v2.delete", {}, here)[1], 400)          # needs confirmed
        self.assertIsNone(permissions.authorize("memory.v2.delete", {"confirmed": True}, here))

    def test_adding_needs_the_flag_then_list_search_get_update_export_delete(self):
        refused = self.client.post("/api/v1/memory/v2/add", json={"text": "Tea after lunch"})
        self.assertEqual(refused.status_code, 409)
        self.assertEqual(self.client.get("/api/v1/memory/v2").json(), {"enabled": False, "items": []})
        state.save_settings({"memory_v2": True})
        added = self.client.post("/api/v1/memory/v2/add", json={"text": "Tea after lunch", "sensitive": True,
                                                                "tags": ["food"]}).json()
        item = added["item"]
        self.assertEqual((item["scope"], item["source"], item["sensitive"]), ("user", "user", True))
        self.assertEqual(self.client.post("/api/v1/memory/v2/add", json={"text": "bad", "scope": "nope"}).status_code, 400)
        self.assertEqual(self.client.post("/api/v1/memory/v2/add", json={"text": "my password is abc"}).status_code, 400)
        listing = self.client.get("/api/v1/memory/v2").json()
        self.assertTrue(listing["enabled"])
        self.assertEqual([i["id"] for i in listing["items"]], [item["id"]])
        self.assertEqual(self.client.get("/api/v1/memory/v2", params={"q": "tea"}).json()["items"][0]["id"], item["id"])
        self.assertEqual(self.client.get("/api/v1/memory/v2", params={"q": "zebra"}).json()["items"], [])
        self.assertEqual(self.client.get("/api/v1/memory/v2/item", params={"id": item["id"]}).json()["item"]["text"],
                         "Tea after lunch")
        self.assertEqual(self.client.get("/api/v1/memory/v2/item", params={"id": 999}).status_code, 404)
        updated = self.client.post("/api/v1/memory/v2/update", json={"id": item["id"], "text": "Coffee after lunch",
                                                                      "sensitive": False}).json()["item"]
        self.assertEqual((updated["text"], updated["sensitive"]), ("Coffee after lunch", False))
        self.assertEqual(self.client.post("/api/v1/memory/v2/update", json={"id": 999, "text": "x y"}).status_code, 404)
        export = self.client.get("/api/v1/memory/v2/export")
        self.assertIn("attachment", export.headers["content-disposition"])
        self.assertEqual(export.json()["count"], 1)
        unconfirmed = self.client.post("/api/v1/memory/v2/delete", json={"id": item["id"]})
        self.assertEqual(unconfirmed.status_code, 400)
        self.assertEqual(len(store.list_items()), 1)
        gone = self.client.post("/api/v1/memory/v2/delete", json={"id": item["id"], "confirmed": True}).json()
        self.assertTrue(gone["deleted"])
        self.assertEqual(self.client.get("/api/v1/memory/v2", params={"q": "coffee"}).json()["items"], [])

    def test_delete_and_export_still_work_when_the_flag_is_off(self):
        item = store.add("Left over from before")
        self.assertEqual(self.client.get("/api/v1/memory/v2/export").json()["count"], 1)
        self.assertTrue(self.client.post("/api/v1/memory/v2/delete", json={"id": item["id"], "confirmed": True}).json()["deleted"])


if __name__ == "__main__":
    unittest.main()
