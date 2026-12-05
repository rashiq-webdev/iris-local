"""Installing a community model through the download manager: only on explicit confirmation, nothing automatic."""
import json
import threading
import unittest
from unittest import mock

import httpx

from jarvis_core import community_catalog, model_downloads as downloads
from tests.test_core import IsolatedState

ENTRY = community_catalog.models()[0]
TAG = ENTRY["ollama_tag"]


class CommunityDownload(IsolatedState):
    def setUp(self):
        super().setUp()
        for target, name, value in (
                (downloads, "_job", downloads._new_job()), (downloads, "_cancel", threading.Event()),
                (downloads, "_thread", None), (downloads, "_recovered", False)):
            self.enterContext(mock.patch.object(target, name, value))
        self.enterContext(mock.patch.object(downloads, "_free_gb", return_value=500))
        self.pulls, self.weights = [], []
        self.digest = "sha256:" + ENTRY["listing_digest"] + "0" * 52
        transport = httpx.MockTransport(self.handle)
        self.enterContext(mock.patch.object(downloads, "_client", side_effect=lambda: httpx.Client(
            base_url="http://127.0.0.1:11436", transport=transport)))
        self.addCleanup(lambda: (downloads.cancel(), downloads.wait(5)))

    def handle(self, request):
        body = json.loads(request.content) if request.content else None
        if request.method == "GET" and request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": self.weights})
        if request.method == "POST" and request.url.path == "/api/pull":
            self.pulls.append(body)
            self.weights.append({"name": TAG, "size": 5 << 30, "digest": self.digest, "details": {}})
            return httpx.Response(200, content=(json.dumps({"status": "success"}) + "\n").encode())
        if request.method == "DELETE" and request.url.path == "/api/delete":
            self.weights[:] = [w for w in self.weights if w["name"] != body["model"]]
            return httpx.Response(200)
        return httpx.Response(404)

    def test_needs_the_users_confirmation_and_says_it_is_experimental(self):
        for confirmed in (False, None, "yes"):
            with self.assertRaises(PermissionError) as caught:
                downloads.start(TAG, confirmed=confirmed)
        self.assertIn("experimental", str(caught.exception))
        self.assertEqual(self.pulls, [])

    def test_a_confirmed_download_by_tag_or_id_pulls_exactly_that_tag(self):
        downloads.start(ENTRY["id"], confirmed=True)
        self.assertTrue(downloads.wait(10))
        status = downloads.status()
        self.assertEqual((status["state"], status["experimental"], status["model"]), ("done", True, TAG))
        self.assertEqual(self.pulls, [{"model": TAG, "stream": True}])
        self.assertNotIn("note", status)

    def test_a_different_build_than_the_listing_is_noted_not_failed(self):
        self.digest = "sha256:" + "f" * 64
        downloads.start(TAG, confirmed=True)
        self.assertTrue(downloads.wait(10))
        status = downloads.status()
        self.assertEqual(status["state"], "done")
        self.assertIn("differs", status["note"])

    def test_models_outside_both_catalogs_are_still_refused(self):
        for model in ("someone/else:7b", "huihui_ai/not-listed:1b", "", None):
            with self.assertRaises(ValueError):
                downloads.start(model, confirmed=True)
        self.assertEqual(self.pulls, [])

    def test_a_community_model_can_be_deleted_by_tag(self):
        downloads.start(TAG, confirmed=True)
        self.assertTrue(downloads.wait(10))
        self.assertEqual(downloads.delete(TAG, confirmed=True), {"deleted": TAG})
        with self.assertRaises(PermissionError):
            downloads.delete(TAG, confirmed=False)

    def test_history_has_the_fields_the_screens_read_as_numbers_and_a_name(self):
        downloads.start(TAG, confirmed=True)
        self.assertTrue(downloads.wait(10))
        record = downloads.history()[0]
        self.assertEqual((record["model"], record["name"]), (TAG, ENTRY["name"]))
        self.assertIsInstance(record["size_gb"], float)
        self.assertGreater(record["size_gb"], 4)
        self.assertIsInstance(record["duration_s"], float)  # the screens showed NaN GB / NaN min before
        self.assertIn("bytes", record)  # the stored fields are kept

    def test_a_download_cut_off_by_a_restart_is_shown_again_with_a_retry(self):
        import json as _json

        downloads._journal_path().write_text(_json.dumps({"id": ENTRY["id"], "model": TAG, "name": ENTRY["name"],
                                                          "started": 1.0}), encoding="utf-8")
        status = downloads.status()  # a fresh server process: nothing is running, but the journal says one was
        self.assertEqual((status["state"], status["running"], status["id"]), ("failed", False, ENTRY["id"]))
        self.assertIn("interrupted", status["error"])
        self.assertFalse(downloads._journal_path().exists())
        downloads.retry()  # the Retry button continues it (Ollama resumes the partial file)
        self.assertTrue(downloads.wait(10))
        self.assertEqual(downloads.status()["state"], "done")
        self.assertEqual(self.pulls, [{"model": TAG, "stream": True}])

    def test_a_finished_or_cancelled_download_leaves_no_journal(self):
        downloads.start(TAG, confirmed=True)
        self.assertTrue(downloads.wait(10))
        self.assertFalse(downloads._journal_path().exists())
        downloads._recovered = False
        self.assertEqual(downloads.status()["state"], "done")  # nothing to recover

    def test_a_damaged_journal_is_ignored(self):
        downloads._journal_path().write_text("{broken", encoding="utf-8")
        self.assertEqual(downloads.status()["state"], "idle")


if __name__ == "__main__":
    unittest.main()
