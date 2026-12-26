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
        from tests.web_client import TestClient

        import voice_call_server as server

        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False),
                      mock.patch.object(hardware, "inventory", return_value=HW),
                      mock.patch("ollama_runtime.ensure_running"),  # never start the real one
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
        # The audit log masks long digit runs (phone numbers), and a random device id can contain one: compare the id the
        # way the log writes it, or this test fails whenever the random id happens to have 9 digits in a row.
        self.assertIn({"action": "models.download", "channel": "phone", "device": state.mask(self.device_id)},
                      [{key: d.get(key) for key in ("action", "channel", "device")} for d in details])

    def test_a_phone_with_every_grant_can_never_give_an_experimental_model_tools(self):
        from jarvis_core import community_catalog, model_trust

        self.grant("assistant", "models")
        tag = community_catalog.models()[0]["ollama_tag"]
        with mock.patch.object(model_trust, "grant") as grant:
            for body in ({"model": tag, "action": "grant", "confirmed": True}, {"model": tag, "action": "grant"}):
                answer = self.phone.post("/api/v1/ai-hub/community/trust", headers=self.headers, json=body)
                self.assertEqual(answer.status_code, 403, answer.text)
            grant.assert_not_called()

    def test_a_phone_cannot_import_models_even_with_the_models_grant(self):
        from jarvis_core import model_import

        self.grant("assistant", "models")
        with mock.patch.object(model_import, "register_ollama") as register, \
                mock.patch.object(model_import, "start_gguf_import") as start:
            for body in ({"action": "register_ollama", "model": "x/y:1b", "confirmed": True},
                         {"action": "import_gguf", "path": "C:/x.gguf", "confirmed": True}):
                answer = self.phone.post("/api/v1/ai-hub/import", headers=self.headers, json=body)
                self.assertEqual(answer.status_code, 403, answer.text)
            register.assert_not_called()
            start.assert_not_called()

    def test_a_phone_reads_the_community_list_but_choosing_needs_the_models_grant(self):
        from jarvis_server import model_manager
        from jarvis_core import community_catalog

        tag = community_catalog.models()[0]["ollama_tag"]
        self.grant("assistant")
        with mock.patch.object(model_manager, "_installed_community", return_value={tag: "d" * 12}):
            listing = self.phone.get("/api/v1/ai-hub/community", headers=self.headers)
            self.assertEqual(listing.status_code, 200, listing.text)
            self.assertTrue(all(item["experimental"] for item in listing.json()["models"]))
            body = {"model": tag, "acknowledge_experimental": True}
            self.assertEqual(self.phone.post("/api/v1/ai-hub/community/select", headers=self.headers,
                                             json=body).status_code, 403)
            self.grant("assistant", "models")
            chosen = self.phone.post("/api/v1/ai-hub/community/select", headers=self.headers, json=body)
            self.assertEqual(chosen.status_code, 200, chosen.text)
            self.assertEqual(chosen.json()["level"], "chat_only")

    def test_a_phone_cannot_start_the_security_lab(self):
        from jarvis_core import security_lab

        self.grant("assistant", "models")
        with mock.patch.object(security_lab, "start") as start:
            answer = self.phone.post("/api/v1/ai-hub/lab", headers=self.headers,
                                     json={"action": "run", "model": "qwen3.5:9b"})
            self.assertEqual(answer.status_code, 403, answer.text)
            start.assert_not_called()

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
