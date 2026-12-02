"""The AI Hub from a paired phone (2026-12-02): it can read the Hub, never the PC's folders; it can download, delete
or switch models only with its own "models" grant (off by default), through the same permission broker."""
import unittest
from unittest import mock

from jarvis_core import app_devices, hardware, model_downloads, model_measure, state
from tests.test_core import IsolatedState

HW = {"schema": 1, "os": {}, "cpu": {"arch": "x64", "features": {"avx2": True}},
      "memory": {"total_gb": 32, "available_gb": 20},
      "gpus": [{"name": "GPU", "vendor": "nvidia", "integrated": False, "dedicated_vram_gb": 7.8,
                "shared_memory_gb": 16, "free_vram_gb": 6, "driver": "1", "acceleration": ["cuda"]}],
      "primary_gpu": 0, "storage": {"model_dir": r"C:\Users\someone\.ollama\models", "free_gb": 300},
      "power": {"on_battery": False}, "engines": {"ollama": {"running": True}},
      "models": [{"name": "qwen3.5:9b", "size_gb": 6.6}], "loaded": [], "errors": []}


class PhoneHubTests(IsolatedState):
    def setUp(self):
        super().setUp()
        from starlette.testclient import TestClient

        import voice_call_server as server

        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False),
                      mock.patch.object(hardware, "inventory", return_value=HW),
                      mock.patch.object(model_measure, "_ps", return_value=[]),
                      mock.patch.object(model_downloads, "storage",
                                        return_value={"model_dir": r"C:\Users\someone\.ollama\models",
                                                      "free_gb": 300, "used_by_models_gb": 6.6})):
            patch.start()
            self.addCleanup(patch.stop)
        self.key = app_devices.register("Pixel")
        self.device_id = app_devices.devices()[0]["id"]
        self.phone = TestClient(server.build_app(), base_url="https://jarvis-pc.example.ts.net")
        self.headers = {"X-Jarvis-Device": self.key}

    def grant(self, *grants):
        app_devices.update(self.device_id, grants=list(grants))

    def test_the_models_grant_is_off_for_new_phones(self):
        self.assertIn("models", app_devices.CAPABILITIES)
        self.assertNotIn("models", app_devices.DEFAULT_GRANTS)

    def test_a_phone_reads_the_hub_without_the_pc_folders(self):
        self.grant("assistant")
        view = self.phone.get("/api/v1/ai-hub", headers=self.headers).json()
        self.assertIsNone(view["hardware"]["storage"]["model_dir"])
        self.assertIsNone(view["storage"]["model_dir"])
        self.assertNotIn("someone", str(view))
        self.assertFalse(view["can_manage"])
        self.grant("assistant", "models")
        self.assertTrue(self.phone.get("/api/v1/ai-hub", headers=self.headers).json()["can_manage"])

    def test_without_the_grant_a_phone_cannot_download_delete_or_switch(self):
        self.grant("assistant")
        with mock.patch.object(model_downloads, "start") as start, \
                mock.patch.object(model_downloads, "delete") as delete:
            for path, body in (("/api/v1/ai-hub/downloads", {"action": "start", "model": "qwen3.5-2b", "confirmed": True}),
                               ("/api/v1/ai-hub/models/delete", {"model": "qwen3.5:2b", "confirmed": True}),
                               ("/api/v1/models/choice", {"action": "select", "model": "qwen3.5:4b"})):
                with self.subTest(path=path):
                    self.assertEqual(self.phone.post(path, headers=self.headers, json=body).status_code, 403)
            start.assert_not_called()
            delete.assert_not_called()

    def test_with_the_grant_a_confirmed_download_goes_ahead(self):
        self.grant("assistant", "models")
        with mock.patch.object(model_downloads, "start") as start, \
                mock.patch.object(model_downloads, "status", return_value={"running": True}):
            unconfirmed = self.phone.post("/api/v1/ai-hub/downloads", headers=self.headers,
                                          json={"action": "start", "model": "qwen3.5-2b"})
            self.assertEqual(unconfirmed.status_code, 400)
            start.assert_not_called()
            ok = self.phone.post("/api/v1/ai-hub/downloads", headers=self.headers,
                                 json={"action": "start", "model": "qwen3.5-2b", "confirmed": True})
        self.assertEqual(ok.status_code, 200, ok.text)
        start.assert_called_once_with("qwen3.5-2b", confirmed=True)
        import json

        entries = [json.loads(line) for line in state.AUDIT.read_text(encoding="utf-8").splitlines()]
        details = [json.loads(entry["details"]) for entry in entries if entry["kind"] == "direct_action"]
        self.assertIn({"action": "models.download", "channel": "phone", "device": self.device_id},
                      [{key: d.get(key) for key in ("action", "channel", "device")} for d in details])

    def test_a_browser_page_over_tailscale_cannot_manage_models(self):
        # Signed in, but not this PC and not a paired device.
        import voice_call_server as server
        from jarvis_server import web

        with mock.patch.object(web, "authorized", return_value=True):
            response = self.phone.post("/api/v1/ai-hub/downloads",
                                       json={"action": "start", "model": "qwen3.5-2b", "confirmed": True},
                                       headers={"Tailscale-User-Login": "someone@example.com"})
        self.assertEqual(response.status_code, 403)
        del server


if __name__ == "__main__":
    unittest.main()
