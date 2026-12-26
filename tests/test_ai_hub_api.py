"""Exercise the AI Hub through the signed-in desktop HTTP interface."""

import json
from datetime import datetime
from unittest import mock

import httpx

import ollama_runtime
from jarvis_core import (
    gpu, hardware, model_catalog, model_choice, model_downloads, model_measure, state,
)
from tests.test_models_recommendation import SignedIn


HUB = "/api/v1/ai-hub"
DOWNLOADS = HUB + "/downloads"
DELETE = HUB + "/models/delete"
GIB = 2**30


def ollama_entries():
    return [entry for entry in model_catalog.models() if entry.get("engines", {}).get("ollama")]


def tag(entry):
    return entry["engines"]["ollama"]["tag"]


class HubTests(SignedIn):
    def setUp(self):
        super().setUp()
        self.entry = ollama_entries()[0]
        self.tag = tag(self.entry)
        # The real hardware.inventory() shape (an 8 GB RTX 4070 laptop).
        device = {
            "name": "NVIDIA GeForce RTX 4070 Laptop GPU", "vendor": "nvidia", "vendor_id": 0x10DE,
            "integrated": False, "dedicated_vram_gb": 7.8, "shared_memory_gb": 15.9, "free_vram_gb": 7.0,
            "driver": "616.56", "acceleration": ["cuda", "vulkan"],
        }
        self.other = {
            "name": "personal-model:latest", "size_gb": 2, "family": "llama",
            "parameter_size": "3B", "quantization": "Q4_K_M",
        }
        self.hw = {
            "schema": 1, "os": {}, "cpu": {},
            "memory": {"total_gb": 32, "available_gb": 24},
            "gpus": [device], "primary_gpu": 0, "storage": {"free_gb": 300}, "power": {"on_battery": False},
            "engines": {"ollama": {"running": True}}, "models": [dict(self.other, name=self.tag), self.other],
            "loaded": [self.tag], "errors": [],
        }
        self.inventory = self.enterContext(mock.patch.object(
            hardware, "inventory", return_value=self.hw,
        ))
        self.ps = self.enterContext(mock.patch.object(model_measure, "_ps", return_value=[]))
        self.loaded = self.enterContext(mock.patch.object(gpu, "loaded_models", return_value=[]))
        self.paused = self.enterContext(mock.patch.object(state, "paused", return_value=False))
        self.download_functions = self.enterContext(mock.patch.multiple(
            model_downloads, **{name: mock.DEFAULT for name in (
                "start", "cancel", "retry", "delete", "status", "history", "storage",
            )},
        ))
        self.engine = self.enterContext(mock.patch.object(ollama_runtime, "ensure_running"))  # never start the real one
        self.download_functions["status"].return_value = {"state": "idle"}
        self.download_functions["history"].return_value = [{"model": self.tag}]
        self.download_functions["storage"].return_value = {"free_gb": 50}

    def post(self, path, **body):
        return self.desk.post(path, headers=self.auth, json=body)

    def test_hub(self):
        response = self.desk.get(HUB, headers=self.auth)
        self.assertEqual(response.status_code, 200)
        view = response.json()
        entries = model_catalog.models()
        self.assertEqual([row["id"] for row in view["models"]], [e["id"] for e in entries])
        self.assertEqual(set(view["recommendations"]), set(model_catalog.PURPOSES))
        ids = {entry["id"] for entry in entries}
        for ranking in view["recommendations"].values():
            self.assertTrue(set(ranking) <= ids)
        for row in view["models"]:
            self.assertIsNotNone(row["fit"])
            present = row["id"] == self.entry["id"]
            self.assertEqual(row["installed"], present)
            self.assertEqual(row["loaded"], present)
            self.assertEqual(set(row["recommended_for"]), {
                purpose for purpose, ranking in view["recommendations"].items()
                if row["id"] in ranking
            })
        expected = self.other.copy()
        expected["tag"] = expected.pop("name")
        self.assertEqual(view["other_installed"], [expected])
        self.assertFalse(view["reflex_only"])
        self.assertEqual(view.get("errors", {}), {})
        self.ps.assert_called_once_with()

    def test_a_measured_model_uses_its_own_measurement(self):
        # Each model's card uses its own measurement, never another model's (review fix, 2026-12-02).
        sample = {"vram_gb": 5.55, "ram_gb": 0.0, "context_tokens": 4096, "at": "2026-12-02T10:00:00+00:00"}
        with mock.patch.object(model_measure, "measured", return_value={"qwen3.5-9b": sample}):
            view = self.desk.get(HUB, headers=self.auth).json()
        fits = {row["id"]: row["fit"] for row in view["models"]}
        self.assertTrue(fits["qwen3.5-9b"]["measured"])
        self.assertEqual(fits["qwen3.5-9b"]["need_gb"], 5.55)
        self.assertFalse(fits["qwen3.5-4b"]["measured"])

    def test_inventory_failure_still_returns_catalog(self):
        self.inventory.side_effect = OSError("inventory unavailable")
        response = self.desk.get(HUB, headers=self.auth)
        self.assertEqual(response.status_code, 200)
        view = response.json()
        self.assertIn("inventory unavailable", view["hardware"]["errors"])
        self.assertEqual(len(view["models"]), len(model_catalog.models()))
        self.assertTrue(all(not row["installed"] for row in view["models"]))

    def test_downloads_read(self):
        response = self.desk.get(DOWNLOADS, headers=self.auth)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "download": {"state": "idle"}, "history": [{"model": self.tag}],
        })
        self.download_functions["history"].assert_called_once_with(20)

    def test_start(self):
        start = self.download_functions["start"]
        self.assertEqual(self.post(DOWNLOADS, action="start", model=self.tag).status_code, 400)
        start.assert_not_called()
        response = self.post(DOWNLOADS, action="start", model=self.tag, confirmed=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"state": "idle"})
        start.assert_called_once_with(self.tag, confirmed=True)

    def test_retry(self):
        retry = self.download_functions["retry"]
        self.assertEqual(self.post(DOWNLOADS, action="retry").status_code, 400)
        retry.assert_not_called()
        self.assertEqual(self.post(DOWNLOADS, action="retry", confirmed=True).status_code, 200)
        retry.assert_called_once_with()

    def test_a_new_pc_can_download_its_first_model(self):
        """Nothing else starts Iris's own Ollama on a fresh install or after a PC restart (found 2026-12-24: the wizard's
        first download answered "Couldn't reach the local Ollama server")."""
        order = []
        self.engine.side_effect = lambda: order.append("engine")
        for action in ("start", "retry"):
            self.download_functions[action].side_effect = lambda *a, **k: order.append("download")
            self.assertEqual(self.post(DOWNLOADS, action=action, model=self.tag, confirmed=True).status_code, 200)
        self.assertEqual(order, ["engine", "download"] * 2)

    def test_a_missing_or_broken_engine_is_said_plainly(self):
        self.engine.side_effect = RuntimeError("Ollama executable is missing")
        for present, words in ((False, "isn't on this PC yet"), (True, "didn't start. Restart the PC")):
            with self.subTest(present=present), mock.patch.object(ollama_runtime, "installed", return_value=present):
                response = self.post(DOWNLOADS, action="start", model=self.tag, confirmed=True)
                self.assertEqual(response.status_code, 409)
                self.assertIn(words, response.json()["error"])
        self.download_functions["start"].assert_not_called()

    def test_the_hub_starts_the_engine_after_a_restart(self):
        stopped = {**self.hw, "engines": {"ollama": {"running": False}}, "models": [], "loaded": None}
        with mock.patch.object(ollama_runtime, "installed", return_value=True):
            self.inventory.side_effect = [stopped, self.hw]
            view = self.desk.get(HUB, headers=self.auth).json()
        self.engine.assert_called_once_with()
        self.assertTrue(next(row for row in view["models"] if row["id"] == self.entry["id"])["installed"])
        self.assertTrue(view["hardware"]["engines"]["ollama"]["installed"])
        with mock.patch.object(ollama_runtime, "installed", return_value=False):
            self.inventory.side_effect = [stopped]
            view = self.desk.get(HUB, headers=self.auth).json()
        self.assertFalse(view["hardware"]["engines"]["ollama"]["installed"])
        self.engine.assert_called_once_with()

    def test_cancel_even_while_paused(self):
        for paused in (False, True):
            with self.subTest(paused=paused):
                self.paused.return_value = paused
                self.assertEqual(self.post(DOWNLOADS, action="cancel").status_code, 200)
        self.assertEqual(self.download_functions["cancel"].call_count, 2)

    def test_pause_blocks_start_and_retry(self):
        self.paused.return_value = True
        for action in ("start", "retry"):
            with self.subTest(action=action):
                response = self.post(DOWNLOADS, action=action, model=self.tag, confirmed=True)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()["error"], "Iris is paused. Tap Resume first.")
                self.download_functions[action].assert_not_called()

    def test_download_errors(self):
        for error, status, message in (
            (RuntimeError("busy"), 409, "busy"),
            (ValueError("unknown model"), 400, "unknown model"),
            (PermissionError("protected"), 400, "protected"),
            (httpx.ConnectError("offline"), 409, "The local AI engine didn't start. Restart the PC, then try again."),
        ):
            with self.subTest(error=error):
                self.download_functions["start"].side_effect = error
                response = self.post(DOWNLOADS, action="start", model=self.tag, confirmed=True)
                self.assertEqual(response.status_code, status)
                self.assertEqual(response.json()["error"], message)

    def test_unknown_action_and_body_limit(self):
        self.assertEqual(self.post(DOWNLOADS, action="other").status_code, 400)
        for path in (DOWNLOADS, DELETE):
            with self.subTest(path=path):
                response = self.post(path, action="start", model="x" * 1024, confirmed=True)
                self.assertEqual(response.status_code, 413)
        self.download_functions["start"].assert_not_called()
        self.download_functions["delete"].assert_not_called()

    def test_delete(self):
        delete = self.download_functions["delete"]
        delete.return_value = self.tag
        self.assertEqual(self.post(DELETE, model=self.entry["id"]).status_code, 400)
        delete.assert_not_called()
        self.loaded.return_value = ["currently-loaded:latest"]
        response = self.post(DELETE, model=self.entry["id"], confirmed=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"deleted": self.tag})
        delete.assert_called_once_with(
            self.entry["id"], confirmed=True,
            protected={model_choice.everyday_model(state.load_settings()), "currently-loaded:latest"},
        )

    def test_requires_sign_in(self):
        for method, path in (("GET", HUB), ("GET", DOWNLOADS), ("POST", DOWNLOADS), ("POST", DELETE)):
            with self.subTest(method=method, path=path):
                response = self.desk.request(method, path)
                self.assertEqual(response.status_code, 401)
        self.inventory.assert_not_called()
        self.download_functions["status"].assert_not_called()
        self.download_functions["delete"].assert_not_called()


class MeasurementTests(SignedIn):
    def setUp(self):
        super().setUp()
        self.path = state.ROOT / "model_measurements.json"
        self.first, self.second = ollama_entries()[:2]
        self.ps = self.enterContext(mock.patch.object(model_measure, "_ps"))

    @staticmethod
    def item(name, vram=4 * GIB, context=4096):
        return {"name": name, "size": 4 * GIB, "size_vram": vram, "context_length": context}

    def test_records_only_full_gpu_catalog_models(self):
        self.ps.return_value = [
            self.item(tag(self.first)), self.item(tag(self.second), GIB),
            self.item("personal-model:latest"),
        ]
        self.assertEqual(model_measure.record_loaded(), [self.first["id"]])
        samples = model_measure.measured()
        self.assertEqual(set(samples), {self.first["id"]})
        sample = samples[self.first["id"]]
        self.assertEqual(sample["vram_gb"], 4)
        self.assertEqual(sample["ram_gb"], 0)
        self.assertEqual(sample["context_tokens"], 4096)
        self.assertIsNotNone(datetime.fromisoformat(sample["at"]).tzinfo)

    def test_merges_and_refreshes(self):
        for entry, context in ((self.first, 4096), (self.second, 8192), (self.first, 16384)):
            self.ps.return_value = [self.item(tag(entry), context=context)]
            self.assertEqual(model_measure.record_loaded(), [entry["id"]])
        samples = model_measure.measured()
        self.assertEqual(samples[self.first["id"]]["context_tokens"], 16384)
        self.assertEqual(samples[self.second["id"]]["context_tokens"], 8192)
        self.ps.side_effect = httpx.ConnectError("offline")
        self.assertEqual(model_measure.record_loaded(), [])
        self.assertEqual(model_measure.measured(), samples)

    def test_missing_or_corrupt(self):
        self.assertEqual(model_measure.measured(), {})
        self.path.write_text("{", encoding="utf-8")
        self.assertEqual(model_measure.measured(), {})

    def test_filters_bad_numbers_and_unknown_ids(self):
        valid = {"vram_gb": 4, "ram_gb": 0, "context_tokens": 4096,
                 "at": "2026-12-02T00:00:00+00:00"}
        for key, value in (
            ("vram_gb", 0), ("vram_gb", float("nan")), ("vram_gb", True),
            ("ram_gb", -1), ("ram_gb", float("inf")), ("context_tokens", 0),
            ("context_tokens", 1.5), ("context_tokens", "4096"),
        ):
            with self.subTest(key=key, value=value):
                self.path.write_text(json.dumps({
                    self.first["id"]: valid, self.second["id"]: {**valid, key: value},
                    "unknown-id": valid,
                }), encoding="utf-8")
                self.assertEqual(model_measure.measured(), {self.first["id"]: valid})
