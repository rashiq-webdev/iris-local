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
        self.assertTrue(stored.pop("anthropic"))
        self.assertFalse(any(stored.values()))      # every other slot (Groq, Google and the added providers) is empty
        self.assertTrue({"groq", "google", "openrouter", "custom"} <= set(stored))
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


class AddedProviderKeysTests(SettingsKeysTests):
    """Providers added by key (jarvis_core/cloud_compat.py): the same slots, routes and protections as Groq."""

    def test_every_added_provider_has_a_slot_and_a_stored_key_is_never_returned_or_turns_cloud_on(self):
        from jarvis_core import cloud_compat

        names = {provider.secret for provider in cloud_compat.COMPAT.values()}
        listing = self.desk.get("/api/v1/settings/keys", headers=self.auth).json()
        self.assertTrue(names <= {item["name"] for item in listing["keys"]})
        for index, name in enumerate(sorted(names - {"google"})):
            before = state.load_settings()
            secret = f"test-key-{index}-{name}"
            response = self.post({"action": "set", "name": name, "value": secret})
            self.assertEqual(response.status_code, 200, name)
            self.assertNotIn(secret, response.text)
            self.assertNotIn(secret, self.desk.get("/api/v1/settings/keys", headers=self.auth).text)
            after = state.load_settings()
            self.assertEqual((after["cloud_brain"], after["cloud_scope"], after["cloud_provider"]),
                             (before["cloud_brain"], before["cloud_scope"], before["cloud_provider"]), name)
            self.assertEqual(self.vault[name], secret)
        stored = {item["name"]: item["stored"] for item in self.desk.get("/api/v1/settings/keys", headers=self.auth).json()["keys"]}
        self.assertTrue(all(stored[name] for name in names - {"google"}))

    def test_the_list_carries_notes_only_where_docs_say_so(self):
        listing = {item["name"]: item for item in self.desk.get("/api/v1/settings/keys", headers=self.auth).json()["keys"]}
        self.assertIn("free", listing["openrouter"]["note"])
        self.assertEqual(listing["mistral"]["note"], "")

    def test_removing_the_key_of_the_cloud_brain_in_use_turns_it_off(self):
        self.vault["mistral"] = "test-key-m"
        state.save_settings({"cloud_provider": "mistral", "cloud_brain": True})
        self.post({"action": "remove", "name": "mistral"})
        self.assertFalse(state.load_settings()["cloud_brain"])

    def custom(self, **body):
        return self.post({"action": "custom_endpoint", **body})

    def test_the_custom_endpoint_needs_confirmation_and_refuses_unsafe_addresses(self):
        from jarvis_core import cloud_compat

        good = {"url": "https://llm.example.org/v1", "model": "my-model", "tools": False}
        public = [(2, 1, 6, "", ("93.184.216.34", 443))]
        with mock.patch.object(cloud_compat.socket, "getaddrinfo", return_value=public):
            self.assertEqual(self.custom(**good).status_code, 400)                      # not confirmed
            self.assertEqual(state.load_settings()["custom_endpoint"], {})
            for url in ("http://llm.example.org/v1", "https://127.0.0.1/v1", "https://user:pw@llm.example.org/v1",
                        "https://llm.example.org/v1?x=1", "https://100.64.0.5/v1", "https://192.168.1.2/v1",
                        "https://10.0.0.2/v1", "https://172.16.0.2/v1", "https://[::1]/v1", "https://printer.local/v1"):
                self.assertEqual(self.custom(**{**good, "url": url, "confirmed": True}).status_code, 400, url)
            self.assertEqual(self.custom(**{**good, "model": "bad model", "confirmed": True}).status_code, 400)
            self.assertEqual(state.load_settings()["custom_endpoint"], {})
            response = self.custom(**good, confirmed=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["custom_endpoint"], {"base_url": "https://llm.example.org/v1",
                                                              "model": "my-model", "tools": False})
        self.assertNotIn("keys", str(state.load_settings()["custom_endpoint"]))
        # a DNS answer inside the LAN is refused when saving, too
        private = [(2, 1, 6, "", ("192.168.1.9", 443))]
        with mock.patch.object(cloud_compat.socket, "getaddrinfo", return_value=private):
            self.assertEqual(self.custom(**{**good, "url": "https://sneaky.example.org/v1", "confirmed": True}).status_code, 400)
        self.assertEqual(self.custom(url="").json()["custom_endpoint"]["base_url"], "")   # clearing needs no confirmation

    def test_the_custom_endpoint_only_from_this_pc(self):
        self.assertEqual(self.remote.post("/api/v1/settings/keys", headers=self.auth,
                                          json={"action": "custom_endpoint", "url": "https://a.example.org", "model": "m",
                                                "confirmed": True}).status_code, 401)

    def control(self, **body):
        return self.desk.post("/api/v1/control", json={"action": "brain_set", **body}, headers=self.auth)

    def test_picking_a_provider_as_the_brain_needs_its_key_and_a_valid_model(self):
        self.assertEqual(self.control(target="openrouter").status_code, 409)             # no key
        self.assertFalse(state.load_settings()["cloud_brain"])
        self.vault["openrouter"] = "test-key-o"
        self.assertEqual(self.control(target="openrouter", model="bad model!").status_code, 400)
        self.assertEqual(self.control(target="openrouter", model="meta-llama/llama-3.2-3b-instruct:free").status_code, 200)
        settings = state.load_settings()
        self.assertEqual((settings["cloud_brain"], settings["cloud_provider"], settings["cloud_scope"]),
                         (True, "openrouter", "safe"))
        self.assertEqual(settings["cloud_models"], {"openrouter": "meta-llama/llama-3.2-3b-instruct:free"})
        self.vault["mistral"] = "test-key-m"
        self.assertEqual(self.control(target="mistral", model="not-a-mistral-model").status_code, 400)
        self.assertEqual(self.control(target="custom").status_code, 409)                 # key but no endpoint saved
        self.assertEqual(self.control(target="local").status_code, 200)
        self.assertFalse(state.load_settings()["cloud_brain"])

    def test_the_settings_screen_lists_providers_that_have_a_key(self):
        listing = self.desk.get("/api/v1/security", headers=self.auth).json()["cloud"]
        self.assertEqual([item["id"] for item in listing["options"]], [])
        self.vault["xai"] = "test-key-x"
        self.assertEqual(self.control(target="xai").status_code, 200)
        cloud = self.desk.get("/api/v1/security", headers=self.auth).json()["cloud"]
        option = next(item for item in cloud["options"] if item["id"] == "xai")
        self.assertEqual((cloud["current"], cloud["on"], cloud["vendor"]), ("xai", True, "xAI Grok"))
        self.assertIn("grok-4.7", option["models"])
        self.assertNotIn("test-key-x", str(cloud))

    def test_switching_provider_withdraws_a_consent_given_to_another(self):
        self.vault.update(groq="test-key-g", deepseek="test-key-d")
        state.save_settings({"cloud_brain": True, "cloud_provider": "groq", "cloud_scope": "all",
                             "cloud_consent": {"scope": "all", "provider": "groq", "since": "2026-12-03T10:00:00+05:30"}})
        self.assertEqual(self.control(target="deepseek").status_code, 200)
        settings = state.load_settings()
        self.assertEqual((settings["cloud_scope"], settings["cloud_consent"]), ("safe", {}))
