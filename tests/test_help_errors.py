"""Error taxonomy: raw codes and messages to plain language, security failures never hidden, details sanitised."""
import unittest

from jarvis_core import help_errors as errors, help_kb

AT = chr(64)
SLASH = chr(92)
UNIX_PATH = "/" + "home" + "/bob/.config/app.json"


def windows_path(name):
    return "C:" + SLASH + "Users" + SLASH + name + SLASH + "Documents" + SLASH + "secret.txt"


CASES = [
    # raw -> (rule code, retry, is_security)
    ("ConnectionRefusedError: [WinError 10061] actively refused it 127.0.0.1:11436 (ollama)", "engine_refused", "after_fix", False),
    ("connect ECONNREFUSED 192.168.1.20:8766", "connection_refused", "after_fix", False),
    ("ECONNRESET", "connection_reset", "yes", False),
    ("ETIMEDOUT", "timeout", "yes", False),
    ("httpx.ReadTimeout: timed out", "timeout", "yes", False),
    (504, "timeout", "yes", False),
    ("getaddrinfo failed", "dns_failure", "yes", False),
    (401, "unauthorized", "after_fix", True),
    ({"status": 403, "message": "Forbidden"}, "forbidden", "after_fix", True),
    (413, "payload_too_large", "after_fix", False),
    (415, "unsupported_media", "after_fix", False),
    (429, "rate_limited", "yes", False),
    ("model 'qwen3.5:9b' not found, try pulling it first", "model_missing", "after_fix", False),
    ("CUDA error: out of memory", "out_of_memory", "after_fix", False),
    ("OSError: [Errno 28] No space left on device (ENOSPC)", "disk_full", "after_fix", False),
    ("PermissionError: [WinError 5] Access is denied", "file_access", "after_fix", False),
    ("Pairing code expired", "pairing_problem", "after_fix", False),
    ("RECORD_AUDIO permission denied", "mic_permission", "after_fix", False),
    ("SYSTEM_ALERT_WINDOW not granted", "overlay_permission", "after_fix", False),
    ("Local-only mode is on: this stays on your PC.", "local_only_blocked", "no", True),
    (503, "server_error", "yes", False),
    (404, "not_found", "after_fix", False),
    (400, "bad_request", "after_fix", False),
]


class TaxonomyTests(unittest.TestCase):
    def test_cases(self):
        for raw, code, retry, security in CASES:
            result = errors.explain_error(raw)
            self.assertEqual(result["code"], code, raw)
            self.assertEqual(result["retry"], retry, raw)
            self.assertEqual(result["is_security"], security, raw)
            self.assertTrue(result["known"])
            for key in ("what_happened", "why", "what_to_do", "help_article_id", "technical_details", "category"):
                self.assertIn(key, result)
            self.assertTrue(result["what_to_do"])

    def test_security_failures_are_never_hidden_as_network_or_retry(self):
        for raw in ("ssl.SSLCertVerificationError: CERTIFICATE_VERIFY_FAILED", "TLS handshake failure", "certificate has expired",
                    "sha256 mismatch", "checksum failed", "signature is invalid", "digest mismatch"):
            result = errors.explain_error(raw)
            self.assertTrue(result["is_security"], raw)
            self.assertEqual(result["category"], "security", raw)
            self.assertEqual(result["retry"], "no", raw)
            self.assertNotIn("network", (result["category"], result["code"]), raw)
            self.assertNotIn("timeout", result["code"], raw)
        tls = errors.explain_error("certificate verify failed")
        self.assertTrue(any("not turn off" in step.lower() for step in tls["what_to_do"]))

    def test_401_and_403_are_not_called_network_errors(self):
        for raw in (401, 403, "HTTP 401 Unauthorized", "403 Forbidden: grant required"):
            result = errors.explain_error(raw)
            self.assertIn(result["category"], ("auth", "permission"))
            self.assertIn("not a network problem", result["why"])
            self.assertNotEqual(result["category"], "network")
            self.assertEqual(result["retry"], "after_fix")

    def test_a_401_covers_both_the_device_and_a_cloud_provider_key(self):
        text = " ".join(errors.explain_error("HTTP 401 Unauthorized: invalid api key")["what_to_do"]).lower()
        self.assertIn("pair it again", text)
        self.assertIn("cloud provider", text)
        self.assertIn("api key", text)
        self.assertIn("cloud provider", " ".join(errors.explain_error(403)["what_to_do"]).lower())

    def test_user_facing_strings_use_the_brand_constants_only(self):
        import re
        from pathlib import Path
        from jarvis_core import help_brand, help_troubleshoot
        for name in ("help_errors.py", "help_troubleshoot.py", "help_diagnostics.py", "help_search.py", "help_registry.py"):
            source = (Path(errors.__file__).parent / name).read_text(encoding="utf-8")
            if name in ("help_errors.py", "help_troubleshoot.py"):
                self.assertIsNone(re.search(r"Jarvis|\bIRIS\b|\bIris\b", source), name)
        for rule in errors.RULES:
            for text in (rule["what_happened"], rule["why"], *rule["what_to_do"]):
                self.assertNotIn(help_brand.LEGACY_NAME, text)
        result = errors.explain_error("connect ECONNREFUSED 192.168.1.20:8766")
        self.assertIn(help_brand.PRODUCT_NAME, " ".join(result["what_to_do"]))
        self.assertNotIn("{", " ".join(result["what_to_do"]))
        flow = help_troubleshoot.run_flow("pc_disconnected", {"connectivity": "pc_unreachable", "pairing": "paired"})
        self.assertIn(help_brand.PRODUCT_NAME, flow["steps"][2]["explanation"])
        self.assertNotIn("{product}", str(flow))

    def test_a_timeout_that_mentions_a_certificate_stays_a_security_failure(self):
        self.assertEqual(errors.explain_error("TLS handshake timed out: certificate")["code"], "tls_failure")

    def test_an_exception_object_is_understood(self):
        self.assertEqual(errors.explain_error(ConnectionResetError("connection reset by peer"))["code"], "connection_reset")
        self.assertEqual(errors.explain_error(TimeoutError("the read operation timed out"))["code"], "timeout")

    def test_unknown_errors_are_called_unknown_and_keep_sanitised_details(self):
        result = errors.explain_error("flux capacitor misaligned at " + windows_path("alice"))
        self.assertFalse(result["known"])
        self.assertEqual(result["code"], "unknown")
        self.assertIn("unknown", result["why"].lower())
        self.assertIn("flux capacitor", result["technical_details"])
        self.assertNotIn("alice", result["technical_details"])

    def test_odd_input_never_raises(self):
        for raw in (None, "", 0, 99999, [], {}, {"status": "x"}, object(), b"bytes", True, "\x00" * 50, "x" * 100000):
            result = errors.explain_error(raw)
            self.assertIn("what_happened", result)
            self.assertLessEqual(len(result["technical_details"]), errors.MAX_DETAILS)

    def test_help_article_ids_exist(self):
        kb = help_kb.load_kb()
        self.assertTrue(errors.ARTICLE_IDS <= set(kb.articles), errors.ARTICLE_IDS - set(kb.articles))

    def test_every_listed_error_code_in_the_kb_resolves_to_an_article_that_lists_it(self):
        kb = help_kb.load_kb()
        listed = {code for a in kb.articles.values() for code in a.error_codes}
        for code in ("ECONNREFUSED", "ETIMEDOUT", "HTTP_401", "HTTP_403", "HTTP_413", "HTTP_415", "HTTP_429", "ENOSPC", "MODEL_NOT_FOUND"):
            self.assertIn(code, listed)


class SanitiserTests(unittest.TestCase):
    def test_paths_users_ips_hosts_urls_emails_and_ssids_are_removed(self):
        ip4 = ".".join(["192", "168", "7", "9"])
        tailscale = ".".join(["100", "64", "3", "4"])
        host = ".".join(["alice-laptop", "tail1234", "ts", "net"])
        url = "https://" + "api.example.org/v1/key?token=abc"
        email = "alice" + AT + "example.org"
        text = (f"failed at {windows_path('alice')} and {UNIX_PATH} from {ip4}:8766 via {tailscale} "
                f"host {host} url {url} mail {email} ssid: HomeWifi mac 00:11:22:33:44:55 ipv6 fe80::1ff:fe23:4567:890a")
        clean = errors.sanitize_text(text, limit=2000)
        for leaked in ("alice", "bob", ip4, tailscale, "ts.net", "example.org", "HomeWifi", "00:11:22", "fe80", "app.json", "secret.txt"):
            self.assertNotIn(leaked, clean, leaked)
        for marker in ("<path>", "<ip>", "<url>", "<email>", "<host>"):
            self.assertIn(marker, clean)

    def test_keys_and_tokens_are_removed(self):
        secrets = [
            "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8",
            "sk" + "-" + "proj" + "-" + "abcdefghijklmnopqrstuvwxyz0123456789",
            "eyJ" + "hbGciOi" + "JIUzI1NiJ9." + "eyJzdWIiOiIxMjM0NTY3ODkwIn0." + "abcdefghijklmnopqrstuvwxyz",
            "AIza" + "SyA-1234567890abcdefghijklmnopqrstuv",
            "Bearer " + "abcdef0123456789ABCDEF",
        ]
        for secret in secrets:
            clean = errors.sanitize_text(f"request failed with credential {secret} for the call")
            self.assertNotIn(secret[8:], clean, secret[:8])
        clean = errors.sanitize_text("password=hunter2hunter2 and api_key: s3cr3tvalue123 and token = zzzzzz999 cookie=abcd1234")
        for leaked in ("hunter2", "s3cr3t", "zzzzzz999", "abcd1234"):
            self.assertNotIn(leaked, clean)

    def test_the_current_windows_user_name_is_removed(self):
        import os
        name = os.environ.get("USERNAME") or os.environ.get("USER") or ""
        if len(name) >= 3:
            self.assertNotIn(name.lower(), errors.sanitize_text(f"opened by {name} just now").lower())

    def test_plain_text_and_length_limits(self):
        self.assertEqual(errors.sanitize_text("Connection refused by the engine"), "Connection refused by the engine")
        self.assertEqual(len(errors.sanitize_text("word " * 500)), errors.MAX_DETAILS)
        self.assertNotIn("\x00", errors.sanitize_text("a\x00b\x07c"))


if __name__ == "__main__":
    unittest.main()
