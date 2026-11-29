"""The user's own keys from Jarvis Desktop (public launch): stored yes/no only, never sent back, this PC only,
removal with the CLI's side effects. Credential Manager is replaced by a dict in every test: the real keys of the
PC running the suite are never read or written."""
from unittest import mock

from starlette.testclient import TestClient

from jarvis_core import app_devices, secret_store, state
from tests.test_core import IsolatedState


class SettingsKeysTests(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server

        self.vault = {}
        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        for patch in (
            mock.patch.object(server, "LOCAL_TOKEN", token_file),
            mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
            mock.patch.object(server, "pc_locked", return_value=False),
            mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
            mock.patch.object(secret_store, "win32cred", None),   # any real Credential Manager call fails loudly
            mock.patch.object(secret_store, "set_secret", side_effect=self.fake_set),
            mock.patch.object(secret_store, "get_secret", side_effect=self.vault.get),
            mock.patch.object(secret_store, "has_secret", side_effect=lambda name: bool(self.vault.get(name))),
            mock.patch.object(secret_store, "delete_secret", side_effect=lambda name: self.vault.pop(name, None)),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.app = server.build_app()
        self.desk = TestClient(self.app, client=("127.0.0.1", 50123))
        self.remote = TestClient(self.app, client=("100.101.102.103", 50123))
        self.addCleanup(self.desk.close)
        self.addCleanup(self.remote.close)
        session = self.desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]
        self.auth = {"Authorization": f"Bearer {session}"}

    def fake_set(self, name, value):
        if not value.strip() or " " in value.strip():
            raise ValueError("That doesn't look like an API key")
        self.vault[name] = value.strip()

    def post(self, body):
        return self.desk.post("/api/v1/settings/keys", json=body, headers=self.auth)

    def test_a_stored_key_is_reported_but_never_sent_back(self):
        response = self.post({"action": "set", "name": "anthropic", "value": "test-key-123456"})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("test-key-123456", response.text)
        listing = self.desk.get("/api/v1/settings/keys", headers=self.auth)
        self.assertNotIn("test-key-123456", listing.text)
        stored = {item["name"]: item["stored"] for item in listing.json()["keys"]}
        self.assertEqual(stored, {"anthropic": True, "groq": False, "google": False})
        self.assertEqual(self.vault, {"anthropic": "test-key-123456"})

    def test_storing_a_key_does_not_turn_a_cloud_brain_on(self):
        before = state.load_settings()
        self.post({"action": "set", "name": "groq", "value": "test-key-abcdef"})
        after = state.load_settings()
        self.assertEqual((after.get("cloud_brain"), after.get("cloud_scope")),
                         (before.get("cloud_brain"), before.get("cloud_scope")))

    def test_bad_input_is_refused(self):
        self.assertEqual(self.post({"action": "set", "name": "openai", "value": "x"}).status_code, 400)
        self.assertEqual(self.post({"action": "set", "name": "groq", "value": "two words"}).status_code, 400)
        self.assertEqual(self.post({"action": "launch"}).status_code, 400)
        self.assertEqual(self.vault, {})

    def test_removal_has_the_cli_side_effects(self):
        self.vault.update(anthropic="a", groq="g", google="k")
        state.save_settings({"cloud_provider": "claude", "cloud_brain": True, "tamil_voice": "gemini"})
        for name in ("anthropic", "groq", "google"):
            self.assertEqual(self.post({"action": "remove", "name": name}).status_code, 200)
        settings = state.load_settings()
        self.assertEqual(self.vault, {})
        self.assertEqual((settings["cloud_provider"], settings["cloud_brain"], settings["tamil_voice"]),
                         ("groq", False, "local"))

    def test_the_claude_endpoint_is_validated(self):
        self.assertEqual(self.post({"action": "endpoint", "url": "http://evil.example:18080"}).status_code, 400)
        response = self.post({"action": "endpoint", "url": "http://127.0.0.1:18080"})
        self.assertEqual(response.json()["claude_endpoint"], "http://127.0.0.1:18080")
        self.assertEqual(self.post({"action": "endpoint", "url": ""}).json()["claude_endpoint"], "")

    def test_only_from_this_pc(self):
        self.assertEqual(self.remote.get("/api/v1/settings/keys", headers=self.auth).status_code, 401)
        self.assertEqual(self.desk.get("/api/v1/settings/keys").status_code, 401)

    def test_while_paused_keys_can_only_be_removed(self):
        self.vault["groq"] = "g"
        state.save_settings({"paused": True})
        with mock.patch.object(state, "paused", return_value=True):
            self.assertEqual(self.post({"action": "set", "name": "anthropic", "value": "k1234567"}).status_code, 409)
            self.assertEqual(self.post({"action": "remove", "name": "groq"}).status_code, 200)

    def test_the_audit_never_holds_a_key(self):
        with mock.patch.object(state, "audit") as audit:
            self.post({"action": "set", "name": "anthropic", "value": "test-key-zzz999"})
        self.assertNotIn("test-key-zzz999", repr(audit.call_args_list))
