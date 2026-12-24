import unittest
from unittest import mock
import json
import threading
from unittest.mock import patch

import httpx

from jarvis_core import model_downloads as downloads
from tests.test_core import IsolatedState


def entry(model_id, tag):
    return {
        "id": model_id,
        "name": model_id.title(),
        "engines": {"ollama": {"tag": tag, "download_gb": 10}},
        "license": {"name": "Test", "commercial": True},
    }


class ModelDownloadsTests(IsolatedState):
    TAG = "alpha:1b"
    WEIGHT = {
        "name": TAG,
        "size": 200,
        "digest": "sha256:installed",
        "details": {
            "family": "alpha", "parameter_size": "1B", "quantization_level": "Q4",
        },
    }

    def setUp(self):
        super().setUp()
        catalog = [entry("alpha", self.TAG), entry("beta", "beta:2b")]
        self.start_patch(downloads.model_catalog, "by_id", {
            item["id"]: item for item in catalog
        }.get)
        self.start_patch(downloads.model_catalog, "by_tag", {
            item["engines"]["ollama"]["tag"]: item for item in catalog
        }.get)
        self.start_patch(downloads, "_job", downloads._new_job())
        self.start_patch(downloads, "_cancel", threading.Event())
        self.start_patch(downloads, "_thread", None)
        self.free = self.start_patch(downloads, "_free_gb", return_value=100)
        self.audit = self.start_patch(downloads.state, "audit", wraps=downloads.state.audit)
        self.requests = []
        self.weights = []
        self.stream = lambda: iter([{"status": "success"}])
        self.transport = httpx.MockTransport(self.handle)
        self.start_patch(downloads, "_client", side_effect=lambda: httpx.Client(
            base_url="http://127.0.0.1:11436", transport=self.transport
        ))
        self.release = threading.Event()
        self.addCleanup(self.stop_worker)

    def start_patch(self, obj, attribute, *args, **kwargs):
        return self.enterContext(patch.object(obj, attribute, *args, **kwargs))

    def stop_worker(self):
        downloads.cancel()
        self.release.set()
        self.assertTrue(downloads.wait(5))

    def handle(self, request):
        path = request.url.path
        body = json.loads(request.content) if request.content else None
        self.requests.append((request.method, path, body))
        if request.method == "GET" and path == "/api/tags":
            return httpx.Response(200, json={"models": self.weights})
        if request.method == "POST" and path == "/api/pull":
            self.assertEqual(body, {"model": self.TAG, "stream": True})
            if hasattr(self, "pull_timeouts"):
                self.pull_timeouts.append(request.extensions["timeout"])
            chunks = ((json.dumps(item) + "\n").encode() for item in self.stream())
            return httpx.Response(200, content=chunks)
        if request.method == "DELETE" and path == "/api/delete":
            return httpx.Response(200, json={})
        raise AssertionError(f"Unexpected request {request.method} {path}")

    def start(self):
        return downloads.start("alpha", confirmed=True)

    def finished(self):
        self.assertTrue(downloads.wait(5))
        result = downloads.status()
        self.assertFalse(result["running"])
        return result

    def test_rejections_before_network(self):
        for value in ("unknown", "https://example.com/model", "qwen3.5:9b; rm -rf"):
            with self.subTest(value=value), self.assertRaisesRegex(
                ValueError, r"^Iris downloads only models from its catalog\.$"
            ):
                downloads.start(value, confirmed=True)
        for confirmed in (False, 1, "yes"):
            with self.assertRaisesRegex(PermissionError, "Alpha is about 10 GB"):
                downloads.start(self.TAG, confirmed=confirmed)
        self.assertEqual(self.requests, [])

    def test_installed_and_storage(self):
        self.weights = [
            self.WEIGHT,
            {"name": "other", "size": 100},
            {"name": "empty", "size": 0},
            {"name": "remote-a", "size": 100, "remote_model": None},
            {"name": "remote-b", "size": 100, "remote_host": ""},
        ]
        local = downloads.installed()
        self.assertEqual(len(local), 2)
        self.assertEqual(local[0], {
            "tag": self.TAG, "size_gb": 200 / 1e9, "digest": "sha256:installed",
            "catalog_id": "alpha", "family": "alpha", "parameter_size": "1B",
            "quantization": "Q4",
        })
        self.assertIsNone(local[1]["catalog_id"])
        self.assertEqual(downloads.storage()["used_by_models_gb"], 300 / 1e9)
        with patch.object(downloads, "_client", side_effect=httpx.ConnectError("offline")):
            with self.assertRaises(httpx.HTTPError):
                downloads.installed()
            self.assertIsNone(downloads.storage()["used_by_models_gb"])

    def test_already_installed(self):
        self.weights = [self.WEIGHT]
        result = downloads.start(self.TAG, confirmed=True)
        self.assertEqual(result["state"], "done")
        self.assertTrue(result["already_installed"])
        self.free.assert_not_called()
        self.assertEqual(self.requests, [("GET", "/api/tags", None)])
        self.assertEqual(downloads.history()[0]["outcome"], "already_installed")
        with self.assertRaises(ValueError):
            downloads.retry()

    def test_disk_shortage(self):
        self.free.return_value = 4
        with self.assertRaisesRegex(RuntimeError, r"Alpha needs about 13\.0 GB free, 4\.0 GB"):
            self.start()
        self.assertEqual(self.requests, [("GET", "/api/tags", None)])

    def test_full_pull(self):
        snapshots = []
        clock = [0.0]
        # The fake layers are a few hundred bytes: no catalog-size floor here (ProgressTotalTests covers it).
        real_progress = downloads._Progress
        self.start_patch(downloads, "_Progress", side_effect=lambda began, expected=None: real_progress(began))

        def stream():
            for digest, total, completed, instant in (
                ("a", 100, 20, 1.0),
                ("b", 100, 60, 1.1),
                ("a", 100, 100, 2.0),
                ("b", 100, 100, 2.1),
            ):
                clock[0] = instant
                yield {
                    "status": f"pulling {digest}", "digest": digest,
                    "completed": completed, "total": total,
                }
                snapshots.append(downloads.status())
            yield {"status": "verifying sha256 digest"}
            snapshots.append(downloads.status())
            self.weights = [self.WEIGHT]
            yield {"status": "success"}

        self.free.return_value = None
        self.stream = stream
        with patch.object(downloads, "time", wraps=downloads.time) as timer:
            timer.monotonic.side_effect = lambda: clock[0]
            self.assertEqual(self.start()["state"], "starting")
            result = self.finished()
        self.assertEqual(result["state"], "done", result["error"])
        self.assertEqual(result["percent"], 100)
        self.assertEqual(result["eta_s"], 0)
        self.assertEqual(snapshots[0]["state"], "downloading")
        self.assertEqual(snapshots[0]["speed_bps"], 20)
        self.assertEqual(snapshots[1]["speed_bps"], 20)
        self.assertEqual(snapshots[1]["eta_s"], 6)
        self.assertEqual(snapshots[2]["completed"], 160)
        self.assertAlmostEqual(snapshots[2]["speed_bps"], 0.7 * 20 + 0.3 * 140)
        self.assertEqual(snapshots[-1]["state"], "verifying")
        record, = downloads.history()
        self.assertEqual(record["outcome"], "done")
        self.assertEqual(record["digest"], self.WEIGHT["digest"])
        self.assertEqual(record["bytes"], 200)
        self.audit.assert_any_call("models", "download_started", {
            "model": "alpha", "tag": self.TAG, "size_gb": 10,
        })
        self.audit.assert_any_call("models", "download_done", {
            "model": "alpha", "tag": self.TAG, "seconds": 2.1, "bytes": 200,
        })

    def test_a_slow_disk_may_verify_in_silence_for_minutes(self):
        # Ollama sends nothing while it hashes the file. Seen on a clean VM: "failed: timed out" after 120 s, and then the model was there.
        self.pull_timeouts = []
        self.start()
        self.finished()
        self.assertGreaterEqual(self.pull_timeouts[0]["read"], 1800)
        self.assertLessEqual(self.pull_timeouts[0]["connect"], 3)

    def test_failed_streams(self):
        for items, message in (
            ([], "Ollama stopped before the download finished."),
            ([{"error": "out of memory"}], "out of memory"),
            ([{"error": "x" * 300}], "x" * 200),
            ([{"status": "success"}], "Ollama finished but the model isn't installed."),
        ):
            with self.subTest(message=message):
                self.stream = lambda: iter(items)
                self.start()
                result = self.finished()
                self.assertEqual(result["error"], message)
                self.assertEqual(result["state"], "failed")
                self.assertEqual(downloads.history(1)[0]["outcome"], "failed")
                self.assertEqual(self.audit.call_args.args[1], "download_failed")

    def test_cancel_and_retry(self):
        paused = threading.Event()

        def slow():
            yield {"status": "pulling a", "digest": "a", "total": 100, "completed": 12}
            paused.set()
            if not self.release.wait(5):
                raise RuntimeError("Test stream timed out")
            yield {"status": "success"}

        self.stream = slow
        self.start()
        self.assertTrue(paused.wait(5))
        with self.assertRaisesRegex(RuntimeError, "Already downloading Alpha"):
            downloads.start("beta", confirmed=True)
        with self.assertRaisesRegex(RuntimeError, "Already downloading Alpha"):
            downloads.delete(self.TAG, confirmed=True)
        with self.assertRaises(ValueError):
            downloads.retry()
        downloads.cancel()
        self.release.set()
        self.assertEqual(self.finished()["state"], "cancelled")
        self.assertEqual(downloads.history()[0]["bytes"], 12)
        self.assertEqual(self.audit.call_args.args[1], "download_cancelled")

        def resumed():
            self.weights = [self.WEIGHT]
            yield {"status": "success"}

        self.stream = resumed
        downloads.retry()
        self.assertEqual(self.finished()["state"], "done")
        self.assertEqual([r["outcome"] for r in downloads.history()], ["done", "cancelled"])

    def test_delete(self):
        with self.assertRaises(PermissionError):
            downloads.delete("alpha", confirmed=1)
        with self.assertRaisesRegex(RuntimeError, "choose another model first"):
            downloads.delete("alpha", confirmed=True, protected=(self.TAG,))
        self.assertEqual(self.requests, [])
        with self.assertRaisesRegex(ValueError, "not installed"):
            downloads.delete("alpha", confirmed=True)
        self.weights = [self.WEIGHT, {"name": "uncatalogued", "size": 123}]
        for model, tag in (("alpha", self.TAG), ("uncatalogued", "uncatalogued")):
            self.assertEqual(downloads.delete(model, confirmed=True), {"deleted": tag})
            self.assertEqual(self.requests[-1], ("DELETE", "/api/delete", {"model": tag}))
            self.audit.assert_any_call("models", "deleted", {"tag": tag})

    def test_history_skips_corrupt_line(self):
        self.weights = [self.WEIGHT]
        self.start()
        path = downloads.state.ROOT / "model_downloads.jsonl"
        with path.open("ab") as stream:
            stream.write(b"invalid \xff json\n")
        self.start()
        self.assertEqual(len(downloads.history()), 2)
        self.assertEqual(len(downloads.history(1)), 1)
        self.assertEqual(downloads.history(0), [])


class ProgressTotalTests(unittest.TestCase):
    def test_the_total_never_shrinks_below_the_catalog_size_while_layers_appear(self):
        # The first real download (qwen3.5:2b, 2026-12-02) showed 81% of the first layer, then fell back as the next
        # layers appeared. Until verifying, the total is at least the catalog's size.
        progress = downloads._Progress(0.0, expected=1000)
        with mock.patch.dict(downloads._job, downloads._new_job()):
            progress.update({"status": "pulling a", "digest": "sha256:a", "total": 200, "completed": 150})
            self.assertEqual((downloads._job["total"], downloads._job["percent"]), (1000, 15.0))
            progress.update({"status": "pulling b", "digest": "sha256:b", "total": 800, "completed": 400})
            self.assertEqual(downloads._job["percent"], 55.0)
            progress.update({"status": "verifying sha256 digest"})
            self.assertEqual(downloads._job["total"], 1000)  # the real layer sum from now on


if __name__ == "__main__":
    unittest.main()
