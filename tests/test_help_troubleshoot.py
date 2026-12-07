"""Troubleshooting flows: deterministic results for crafted snapshots, valid next actions, no mutation, no I/O."""
import copy
import json
import unittest
from unittest import mock

from jarvis_core import help_kb, help_registry, help_troubleshoot as ts

EXPECTED_FLOWS = {
    "engine_unavailable", "no_model_installed", "no_compatible_model", "download_interrupted", "insufficient_storage",
    "insufficient_memory", "pc_disconnected", "pairing_failed", "network_timeout", "mic_permission_denied",
    "voice_recognition_failure", "bluetooth_audio", "remote_lag", "blank_remote_display", "video_engine_failure",
    "companion_missing", "overlay_permission_denied", "background_service_stopped", "battery_optimization",
    "app_startup_failure", "update_failure",
}

# (flow, snapshot that must fail, id of the check that must be reported first)
FAILING = [
    ("engine_unavailable", {"setup_ready": True, "engine_health": "down"}, "engine_running"),
    ("engine_unavailable", {"setup_ready": False, "engine_health": "ok"}, "setup_complete"),
    ("no_model_installed", {"engine_health": "ok", "installed_model_count": 0}, "model_present"),
    ("no_compatible_model", {"model_fits": False}, "model_fits"),
    ("no_compatible_model", {"model_fits": True, "free_memory_gb": 2.0, "needed_memory_gb": 6.0}, "enough_memory"),
    ("download_interrupted", {"model_status": "download_interrupted"}, "download_state"),
    ("download_interrupted", {"model_status": "ready", "connectivity": "offline"}, "device_online"),
    ("insufficient_storage", {"free_storage_gb": 1.5, "needed_storage_gb": 5.2}, "enough_storage"),
    ("insufficient_memory", {"free_memory_gb": 1.0, "needed_memory_gb": 5.0}, "enough_memory"),
    ("pc_disconnected", {"connectivity": "offline", "pairing": "paired"}, "device_online"),
    ("pc_disconnected", {"connectivity": "pc_unreachable", "pairing": "paired"}, "pc_reachable"),
    ("pc_disconnected", {"connectivity": "online", "pairing": "unpaired"}, "paired"),
    ("pc_disconnected", {"connectivity": "online", "pairing": "paired", "last_error": "401 unauthorized"}, "signin_accepted"),
    ("pairing_failed", {"connectivity": "online", "pairing": "expired"}, "pairing_state"),
    ("network_timeout", {"connectivity": "timeout"}, "answers_in_time"),
    ("mic_permission_denied", {"permissions": {"microphone": "denied"}}, "mic_allowed"),
    ("voice_recognition_failure", {"permissions": {"microphone": "granted"}, "services": {"audio_input": "silent"}}, "hears_sound"),
    ("voice_recognition_failure", {"permissions": {"microphone": "granted"}, "services": {"audio_input": "ok", "speech": "failed"}}, "speech_engine"),
    ("bluetooth_audio", {"services": {"bluetooth_audio": "disconnected"}}, "bt_connected"),
    ("remote_lag", {"connectivity": "online", "services": {"remote_latency": "high"}}, "link_speed"),
    ("blank_remote_display", {"services": {"privacy_mode": "off", "video_stream": "failed"}}, "video_ok"),
    ("blank_remote_display", {"services": {"privacy_mode": "off", "video_stream": "ok", "remote_display": "blank"}}, "display_state"),
    ("video_engine_failure", {"services": {"video_stream": "fell_back"}}, "stream_state"),
    ("video_engine_failure", {"services": {"video_stream": "ok", "video_engine": "native"}}, "engine_choice"),
    ("companion_missing", {"services": {"companion": "missing"}}, "companion_present"),
    ("companion_missing", {"services": {"companion": "installed"}, "permissions": {"overlay": "denied"}}, "overlay_allowed"),
    ("overlay_permission_denied", {"permissions": {"overlay": "denied"}}, "overlay_allowed"),
    ("background_service_stopped", {"services": {"background_service": "stopped"}}, "service_running"),
    ("background_service_stopped", {"services": {"background_service": "running"}, "permissions": {"battery_optimization": "optimized"}}, "battery_unrestricted"),
    ("battery_optimization", {"permissions": {"battery_optimization": "optimized"}}, "battery_unrestricted"),
    ("app_startup_failure", {"services": {"startup": "failed"}}, "started_ok"),
    ("app_startup_failure", {"services": {"startup": "ok"}, "setup_ready": False}, "setup_complete"),
    ("update_failure", {"services": {"updater": "failed"}}, "update_state"),
    ("update_failure", {"services": {"updater": "ok"}, "connectivity": "offline"}, "device_online"),
    ("update_failure", {"services": {"updater": "ok"}, "connectivity": "online", "last_error": "sha256 mismatch on the download"}, "update_not_security"),
]

HEALTHY = {
    "setup_ready": True, "engine_health": "ok", "installed_model_count": 2, "model_status": "ready", "model_fits": True,
    "free_memory_gb": 20.0, "needed_memory_gb": 6.0, "free_storage_gb": 200.0, "needed_storage_gb": 5.0,
    "connectivity": "pc_reachable", "pairing": "paired", "last_error": None,
    "permissions": {"microphone": "granted", "overlay": "granted", "battery_optimization": "exempt"},
    "services": {"background_service": "running", "companion": "on", "updater": "ok", "startup": "ok", "privacy_mode": "off",
                 "video_engine": "python", "video_stream": "ok", "remote_display": "ok", "remote_latency": "good",
                 "speech": "ok", "bluetooth_audio": "connected", "audio_input": "ok"},
}


class FlowCatalogueTests(unittest.TestCase):
    def test_the_exact_set_of_flows(self):
        self.assertEqual(set(ts.FLOW_IDS), EXPECTED_FLOWS)
        self.assertEqual(len(ts.FLOW_IDS), ts.EXPECTED_FLOW_COUNT)

    def test_flow_data_is_valid(self):
        self.assertEqual(ts.validate_flows(), [])
        kb = help_kb.load_kb()
        for flow in ts.FLOWS.values():
            self.assertIn(flow.article_id, kb.articles)
            ids = [c.id for c in flow.checks]
            self.assertEqual(len(ids), len(set(ids)), flow.id)

    def test_every_next_action_is_a_registered_navigation_or_a_plain_instruction(self):
        for flow in ts.FLOWS.values():
            for check in flow.checks:
                for action in check.actions:
                    if action["type"] == "navigate":
                        self.assertIsNone(help_registry.validate_action({"action": action["action"], "params": action["params"]}))
                    else:
                        self.assertEqual(set(action), {"type", "text"})
                        for forbidden in ("http", "powershell", "cmd /c", ".exe", "\\\\"):
                            self.assertNotIn(forbidden, action["text"].lower())


class FlowResultTests(unittest.TestCase):
    def test_failing_snapshots_report_the_right_check(self):
        for flow_id, snapshot, check_id in FAILING:
            result = ts.run_flow(flow_id, snapshot)
            self.assertEqual(result["outcome"], "problem_found", (flow_id, snapshot))
            self.assertEqual(result["primary"], check_id, (flow_id, snapshot))
            self.assertTrue(result["next_actions"], (flow_id, check_id))
            self.assertEqual(result["article_id"], ts.FLOWS[flow_id].article_id)

    def test_every_flow_is_covered_by_a_failing_case(self):
        self.assertEqual({flow for flow, _, _ in FAILING}, EXPECTED_FLOWS)

    def test_a_healthy_snapshot_passes_every_flow(self):
        for flow_id in ts.FLOW_IDS:
            result = ts.run_flow(flow_id, HEALTHY)
            self.assertEqual(result["outcome"], "all_checks_passed", (flow_id, [s for s in result["steps"] if s["status"] != "ok"]))
            self.assertEqual(result["next_actions"], [])

    def test_an_empty_or_junk_snapshot_is_inconclusive_never_an_error(self):
        for snapshot in ({}, None, [], "text", 7, {"engine_health": 5, "services": "x", "permissions": [1], "free_memory_gb": float("nan")}):
            for flow_id in ts.FLOW_IDS:
                result = ts.run_flow(flow_id, snapshot)
                self.assertEqual(result["outcome"], "inconclusive", (flow_id, snapshot))
                self.assertIsNone(result["primary"])
                self.assertTrue(all(s["status"] == "unknown" for s in result["steps"]))

    def test_results_are_deterministic_and_the_snapshot_is_never_modified(self):
        for flow_id, snapshot, _ in FAILING:
            before = copy.deepcopy(snapshot)
            first = json.dumps(ts.run_flow(flow_id, snapshot), sort_keys=True)
            self.assertEqual(first, json.dumps(ts.run_flow(flow_id, snapshot), sort_keys=True))
            self.assertEqual(snapshot, before)

    def test_storage_and_memory_compare_needed_with_free_and_invent_no_threshold(self):
        self.assertEqual(ts.run_flow("insufficient_storage", {"free_storage_gb": 5.0, "needed_storage_gb": 5.0})["outcome"], "all_checks_passed")
        self.assertEqual(ts.run_flow("insufficient_storage", {"free_storage_gb": 4.99, "needed_storage_gb": 5.0})["outcome"], "problem_found")
        self.assertEqual(ts.run_flow("insufficient_storage", {"free_storage_gb": 0.1})["outcome"], "inconclusive")  # no "needed": no guess
        self.assertEqual(ts.run_flow("insufficient_memory", {"needed_memory_gb": 8.0})["outcome"], "inconclusive")
        self.assertEqual(ts.run_flow("insufficient_memory", {"free_memory_gb": True, "needed_memory_gb": 8.0})["outcome"], "inconclusive")

    def test_blank_display_checks_privacy_mode_first_and_calls_it_expected(self):
        result = ts.run_flow("blank_remote_display", {"services": {"privacy_mode": "on", "video_stream": "failed"}})
        self.assertEqual(result["outcome"], "expected_behavior")
        self.assertEqual(result["primary"], "privacy_mode")
        self.assertEqual(result["steps"][0]["id"], "privacy_mode")
        self.assertIn("on purpose", result["steps"][0]["explanation"])

    def test_a_security_rejection_is_a_security_problem_not_a_network_one(self):
        result = ts.run_flow("update_failure", {"services": {"updater": "ok"}, "connectivity": "online",
                                                 "last_error": "digest mismatch for the file"})
        self.assertEqual(result["primary"], "update_not_security")
        self.assertIn("security check", result["steps"][-1]["explanation"])
        self.assertTrue(any("official" in a.get("text", "") for a in result["next_actions"]))

    def test_an_authorisation_error_is_reported_as_sign_in_not_network(self):
        result = ts.run_flow("pc_disconnected", {"connectivity": "online", "pairing": "paired", "last_error": "HTTP 403 forbidden"})
        self.assertEqual(result["primary"], "signin_accepted")
        self.assertIn("permission problem", result["steps"][-1]["explanation"])

    def test_the_bluetooth_flow_says_it_is_untested(self):
        self.assertTrue(ts.run_flow("bluetooth_audio", {})["notes"])

    def test_running_a_flow_does_no_file_or_network_io(self):
        with mock.patch("builtins.open", side_effect=AssertionError("file read")), \
             mock.patch("socket.socket", side_effect=AssertionError("network")), \
             mock.patch("subprocess.Popen", side_effect=AssertionError("process")):
            for flow_id, snapshot, _ in FAILING:
                ts.run_flow(flow_id, snapshot)

    def test_an_unknown_flow_id_is_a_key_error(self):
        with self.assertRaises(KeyError):
            ts.run_flow("not_a_flow", {})


if __name__ == "__main__":
    unittest.main()
