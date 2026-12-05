"""GET /api/v1/diag/threads: thread names and CPU time, this PC only."""
import json
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_core import diagnostics, permissions  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402
from tests.test_local_only import device_patches  # noqa: E402

URL = "/api/v1/diag/threads"


class ThreadCpu(IsolatedState):
    def test_lists_named_threads_with_cpu_and_no_absolute_paths(self):
        stop = threading.Event()
        worker = threading.Thread(target=stop.wait, name="unit-test-thread", daemon=True)
        worker.start()
        self.addCleanup(stop.set)
        data = diagnostics.thread_cpu()
        names = {row["name"] for row in data["threads"]}
        self.assertIn("unit-test-thread", names)
        self.assertGreaterEqual(data["process_cpu_s"], 0)
        for row in data["threads"]:
            self.assertEqual(set(row), {"name", "id", "cpu_s", "where"})
            self.assertNotIn("\\", row["where"])
            self.assertNotIn(":\\", json.dumps(row))
        self.assertEqual([r["cpu_s"] for r in data["threads"]], sorted((r["cpu_s"] for r in data["threads"]), reverse=True))

    def test_cpu_time_only_grows(self):
        first = {r["id"]: r["cpu_s"] for r in diagnostics.thread_cpu()["threads"]}
        sum(i * i for i in range(300000))
        second = {r["id"]: r["cpu_s"] for r in diagnostics.thread_cpu()["threads"]}
        for tid, value in first.items():
            if tid in second:
                self.assertGreaterEqual(second[tid], value)


class ThreadRoute(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server
        from starlette.testclient import TestClient

        self.client = TestClient(server.build_app(), client=("127.0.0.1", 50123), raise_server_exceptions=False)
        for patch in device_patches():
            patch.start()
            self.addCleanup(patch.stop)

    def desktop(self, this_pc=True):
        from jarvis_server import web

        for patch in (mock.patch.object(web, "authorized", return_value=True),
                      mock.patch.object(web, "caller", return_value=permissions.Caller("desktop", "", this_pc))):
            patch.start()
            self.addCleanup(patch.stop)

    def test_signed_out_is_401(self):
        self.assertEqual(self.client.get(URL).status_code, 401)

    def test_a_paired_phone_is_refused(self):
        self.assertIn(self.client.get(URL, headers={"X-Jarvis-Device": "phone"}).status_code, (401, 403))

    def test_signed_in_but_not_this_pc_is_refused(self):
        self.desktop(this_pc=False)
        self.assertEqual(self.client.get(URL).status_code, 403)

    def test_this_pc_gets_the_threads(self):
        self.desktop()
        reply = self.client.get(URL)
        self.assertEqual(reply.status_code, 200)
        body = reply.json()
        self.assertTrue(body["threads"])
        self.assertIn("process_cpu_s", body)


if __name__ == "__main__":
    unittest.main()
