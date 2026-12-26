"""The diagnostic snapshot: allow-listed sources and fields only, redaction proven, nothing real is called in tests."""
import json
import unittest
from unittest import mock

from jarvis_core import help_diagnostics as diag, help_troubleshoot

AT = chr(64)
SLASH = chr(92)
USER_PATH = "C:" + SLASH + "Users" + SLASH + "alice" + SLASH + "AppData" + SLASH + "Local" + SLASH + "OpenJarvisLocal" + SLASH + "settings.json"
TAILSCALE_IP = ".".join(["100", "64", "9", "8"])
LAN_IP = ".".join(["192", "168", "1", "77"])
GITHUB_TOKEN = "gh" + "p_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4J3i2"
EMAIL = "alice" + AT + "example.org"
HOST = ".".join(["alice-pc", "tail9876", "ts", "net"])
LEAKS = ("alice", TAILSCALE_IP, LAN_IP, GITHUB_TOKEN, EMAIL, HOST, "settings.json", "AppData", "hunter2hunter2")

HOSTILE = {
    "app_version": "2.0.0",
    "free_storage_gb": 41.7, "free_memory_gb": 9.25, "installed_model_count": 3,
    "engine_health": "ok", "connectivity": "pc_reachable", "pairing": "paired",
    "model_dir": USER_PATH, "token": GITHUB_TOKEN, "password": "hunter2hunter2", "email": EMAIL,
    "host": HOST, "ip": TAILSCALE_IP, "settings": {"call_pin": "123456"}, "conversation": ["secret chat"],
    "model_status": USER_PATH,                       # a path where an enum belongs
    "pairing_code": "123456",
    "permissions": {"microphone": "granted", "wifi_ssid": "HomeWifi", "token": GITHUB_TOKEN, "overlay": USER_PATH},
    "services": {"background_service": "running", "tailscale_ip": TAILSCALE_IP, "updater": GITHUB_TOKEN},
    "features": {"ai_hub": "available", USER_PATH: "available", "remote_desktop": USER_PATH},
    "last_error": f"ConnectionError at {USER_PATH} to {LAN_IP}:8766 via {TAILSCALE_IP} host {HOST} mail {EMAIL} "
                  f"Authorization: Bearer {GITHUB_TOKEN} password=hunter2hunter2",
}


class NormaliseTests(unittest.TestCase):
    def test_nothing_sensitive_survives_in_any_field(self):
        snapshot = diag.normalize_snapshot(HOSTILE)
        text = json.dumps(snapshot)
        for leaked in LEAKS:
            self.assertNotIn(leaked, text, leaked)
        for marker in ("<path>", "<ip>", "<host>", "<email>"):
            self.assertIn(marker, snapshot["last_error"])

    def test_only_allow_listed_fields_remain(self):
        snapshot = diag.normalize_snapshot(HOSTILE)
        self.assertLessEqual(set(snapshot), set(diag.SNAPSHOT_FIELDS))
        for dropped in ("model_dir", "token", "password", "email", "host", "ip", "settings", "conversation", "pairing_code"):
            self.assertNotIn(dropped, snapshot)
        self.assertEqual(snapshot["permissions"], {"microphone": "granted"})
        self.assertEqual(snapshot["services"], {"background_service": "running"})
        self.assertEqual(snapshot["features"], {"ai_hub": "available"})
        self.assertNotIn("model_status", snapshot)  # a value outside the allowed set is dropped, not echoed

    def test_values_are_coerced_to_safe_types(self):
        snapshot = diag.normalize_snapshot({"free_memory_gb": "9", "free_storage_gb": True, "needed_storage_gb": float("inf"),
                                            "installed_model_count": -1, "setup_ready": "yes", "app_version": "v2.0",
                                            "engine_health": "OK", "last_error": 12345})
        self.assertEqual(set(snapshot), {"snapshot_version", "last_error"})
        self.assertIsNone(snapshot["last_error"])
        self.assertEqual(diag.normalize_snapshot(None), {"snapshot_version": diag.SNAPSHOT_VERSION})
        self.assertEqual(diag.normalize_snapshot("text"), {"snapshot_version": diag.SNAPSHOT_VERSION})

    def test_last_error_is_capped_and_an_empty_error_is_none(self):
        self.assertEqual(len(diag.normalize_snapshot({"last_error": "word " * 1000})["last_error"]), 300)
        self.assertIsNone(diag.normalize_snapshot({"last_error": "  "})["last_error"])

    def test_normalising_twice_changes_nothing(self):
        once = diag.normalize_snapshot(HOSTILE)
        self.assertEqual(diag.normalize_snapshot(once), once)

    def test_the_input_is_not_modified(self):
        raw = json.loads(json.dumps(HOSTILE))
        diag.normalize_snapshot(raw)
        self.assertEqual(raw, HOSTILE)


class BetaVersionTests(unittest.TestCase):
    def test_a_beta_number_is_kept_and_the_help_of_its_number_applies(self):
        from jarvis_core import help_kb

        for text in ("2.0.0-beta.5", "2.0.0-beta.4.1"):
            self.assertEqual(diag.normalize_snapshot({"app_version": text})["app_version"], text)
        self.assertNotIn("app_version", diag.normalize_snapshot({"app_version": "2.0.0-beta.5 " + USER_PATH}))
        article = help_kb.load_kb().get("inst.check-for-updates")
        self.assertTrue(article.applies_to("2.0.0-beta.5"))
        self.assertFalse(article.applies_to("1.0.0-beta.5"))


class BuildTests(unittest.TestCase):
    FAKES = {
        "version": lambda: {"app_version": "2.0.0"},
        "inventory": lambda: {"free_memory_gb": 12.5, "free_storage_gb": 80, "engine_health": "down", "installed_model_count": 0,
                              "model_dir": USER_PATH},
        "last_download": lambda: {"model_status": "failed"},
    }

    def test_build_uses_only_the_given_sources_and_redacts(self):
        snapshot = diag.build_snapshot(self.FAKES, {"connectivity": "online", "last_error": f"failed for {USER_PATH} {GITHUB_TOKEN}"})
        self.assertEqual(snapshot["app_version"], "2.0.0")
        self.assertEqual(snapshot["engine_health"], "down")
        self.assertEqual(snapshot["model_status"], "failed")
        self.assertEqual(snapshot["connectivity"], "online")
        self.assertEqual(snapshot["sources_failed"], [])
        text = json.dumps(snapshot)
        for leaked in LEAKS:
            self.assertNotIn(leaked, text)
        self.assertNotIn("model_dir", snapshot)

    def test_a_source_outside_the_allow_list_is_refused(self):
        for name in ("settings", "audit", "conversations", "read_file", "tokens"):
            with self.assertRaises(ValueError):
                diag.build_snapshot({name: lambda: {"engine_health": "ok"}})
        self.assertEqual(set(diag.ALLOWED_SOURCES), {"version", "inventory", "last_download"})
        self.assertEqual(set(diag.DEFAULT_SOURCES), set(diag.ALLOWED_SOURCES))

    def test_a_failing_source_is_skipped_and_named_without_its_message(self):
        def broken():
            raise RuntimeError("cannot open " + USER_PATH)

        snapshot = diag.build_snapshot({"version": broken, "inventory": lambda: {"engine_health": "ok"}})
        self.assertEqual(snapshot["sources_failed"], ["version"])
        self.assertEqual(snapshot["engine_health"], "ok")
        self.assertNotIn("alice", json.dumps(snapshot))

    def test_extra_facts_win_and_nested_groups_merge(self):
        snapshot = diag.build_snapshot({"inventory": lambda: {"engine_health": "ok", "services": {"updater": "ok"}}},
                                       {"engine_health": "down", "services": {"startup": "failed"}})
        self.assertEqual(snapshot["engine_health"], "down")
        self.assertEqual(snapshot["services"], {"updater": "ok", "startup": "failed"})

    def test_the_snapshot_drives_a_flow(self):
        snapshot = diag.build_snapshot(self.FAKES)
        result = help_troubleshoot.run_flow("no_model_installed", snapshot)
        self.assertEqual(result["outcome"], "problem_found")
        self.assertEqual(help_troubleshoot.run_flow("insufficient_memory", {**snapshot, "needed_memory_gb": 20.0})["primary"], "enough_memory")

    def test_the_default_sources_call_only_existing_read_only_functions(self):
        with mock.patch("jarvis_core.updates.current", return_value="2.0.0") as current, \
             mock.patch("jarvis_core.hardware.inventory", return_value={
                 "memory": {"available_gb": 7.5, "total_gb": 16}, "storage": {"free_gb": 33.0, "model_dir": USER_PATH},
                 "engines": {"ollama": {"running": True, "endpoint": "http://" + LAN_IP}}, "models": [{"name": "a"}],
                 "power": {"on_battery": False}, "errors": ["x: " + USER_PATH]}) as inventory, \
             mock.patch("jarvis_core.model_downloads.history", return_value=[{"outcome": "failed", "tag": USER_PATH}]) as history, \
             mock.patch("jarvis_core.model_downloads.status", side_effect=AssertionError("status() writes a journal")), \
             mock.patch("jarvis_core.state.load_settings", side_effect=AssertionError("settings must not be read")), \
             mock.patch("jarvis_core.state.recent_audit", side_effect=AssertionError("audit must not be read")):
            snapshot = diag.build_snapshot()
        current.assert_called_once()
        inventory.assert_called_once_with(settings={})
        history.assert_called_once_with(1)
        self.assertEqual(snapshot["free_memory_gb"], 7.5)
        self.assertEqual(snapshot["free_storage_gb"], 33.0)
        self.assertEqual(snapshot["engine_health"], "ok")
        self.assertEqual(snapshot["installed_model_count"], 1)
        self.assertEqual(snapshot["model_status"], "failed")
        text = json.dumps(snapshot)
        for leaked in ("alice", LAN_IP, "model_dir", "endpoint"):
            self.assertNotIn(leaked, text)


if __name__ == "__main__":
    unittest.main()
