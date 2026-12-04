"""Configurable brain profiles: defaults, validation, auto routing, the build, the routes and the trust rules."""
from unittest import mock

from jarvis_core import brain_profiles as bp
from jarvis_core import community_catalog, model_choice, model_trust, models, runtime, state
from tests.test_core import IsolatedState
from tests.test_models_recommendation import SignedIn

COMMUNITY = community_catalog.models()[0]["ollama_tag"]
INSTALLED = {"qwen3.5:9b", "qwen3.5:4b", "qwen3.5:2b", "qwen2.5-coder:7b", COMMUNITY}


class ProfileTests(IsolatedState):
    def test_nothing_configured_resolves_to_the_everyday_model_with_the_performance_preset(self):
        for kwargs, model in (({}, model_choice.DEFAULT), ({"spoken": True}, bp.VOICE_DEFAULT_MODEL)):
            picked = bp.resolve(**kwargs)
            self.assertEqual(picked.model, model)  # spoken turns use the Voice profile (the benchmark's choice)
            self.assertIsNone(picked.num_ctx)
            self.assertIsNone(picked.max_tokens)
        self.assertEqual(bp.resolve().engine_options(4096), {})
        self.assertEqual(bp.resolve(spoken=True).engine_options(4096), {})
        self.assertEqual(bp.active(), "auto")

    def test_the_voice_default_is_one_constant_chosen_by_the_benchmark(self):
        self.assertEqual(bp.VOICE_DEFAULT_MODEL, "qwen3.5:4b")
        with mock.patch.object(bp, "_installed_or_none", return_value=INSTALLED | {"qwen3.5:4b"}):
            self.assertEqual(bp.resolve(spoken=True).model, "qwen3.5:4b")
            self.assertEqual(bp.resolve("auto").profile, "balanced")
        with mock.patch.object(bp, "_installed_or_none", return_value=INSTALLED - {"qwen3.5:4b"}):
            fallback = bp.resolve(spoken=True)  # not installed: Jarvis keeps talking with the everyday model
            self.assertNotEqual(fallback.model, "qwen3.5:4b")

    def test_auto_routes_by_request(self):
        with mock.patch.object(bp, "_installed_or_none", return_value=INSTALLED), \
                mock.patch.object(bp, "recommended_model", side_effect=lambda p, s=None: {
                    "coding": "qwen2.5-coder:7b", "lite": "qwen3.5:2b"}.get(p, "qwen3.5:9b")):
            self.assertEqual(bp.resolve(spoken=True).profile, "voice")
            coding = bp.resolve(prompt="debug this python function")
            self.assertEqual((coding.profile, coding.model), ("coding", "qwen2.5-coder:7b"))
            self.assertEqual(bp.resolve(deep=True).profile, "deep")
            reflex = bp.resolve(fixed=True)
            self.assertEqual((reflex.profile, reflex.model), ("reflex", None))
            self.assertEqual(bp.resolve(prompt="what is the capital of France").profile, "balanced")
            with mock.patch.object(bp, "pc_fits_balanced", return_value=False):
                lite = bp.resolve(prompt="hello")
                self.assertEqual((lite.profile, lite.model), ("lite", "qwen3.5:2b"))
                self.assertIn("cannot run the everyday model", lite.reason)

    def test_auto_falls_back_to_balanced_when_a_profile_model_is_not_installed(self):
        with mock.patch.object(bp, "_installed_or_none", return_value={"qwen3.5:9b"}), \
                mock.patch.object(bp, "recommended_model", return_value="qwen2.5-coder:7b"):
            picked = bp.resolve(prompt="fix this bug in my code")
            self.assertEqual(picked.profile, "balanced")
            self.assertIn("not installed", picked.reason)

    def test_auto_never_picks_community_or_custom(self):
        state.save_settings({bp.PROFILES_SETTING: {"coding": {"model": COMMUNITY}}})
        with mock.patch.object(bp, "_installed_or_none", return_value=INSTALLED):
            picked = bp.resolve(prompt="debug this python function")
        self.assertEqual(picked.profile, "balanced")
        seen = {bp.resolve(prompt=p, spoken=s, deep=d).profile for p in ("", "write code", "hi")
                for s in (False, True) for d in (False, True)}
        self.assertFalse(seen & {"community", "custom"})

    def test_an_explicit_reflex_profile_has_no_model(self):
        state.save_settings({bp.ACTIVE_SETTING: "reflex"})
        picked = bp.resolve()
        self.assertTrue(picked.reflex)
        self.assertIsNone(picked.model)

    def test_a_missing_community_model_falls_back_with_a_reason(self):
        picked = bp.resolve("community")
        self.assertEqual(picked.profile, "balanced")
        self.assertIn("community profile can't run", picked.reason)

    def test_validation_drops_unknown_keys_and_explains_refusals(self):
        clean = bp.validate("lite", {"model": "qwen3.5:2b", "num_ctx": 2048, "evil": 1}, installed=INSTALLED)
        self.assertNotIn("evil", clean)
        cases = [
            ("lite", {"model": "qwen3.5:27b"}, "Install this model"),
            ("lite", {"model": COMMUNITY}, "official models"),
            ("community", {"model": "qwen3.5:9b"}, "community catalog"),
            ("custom", {"model": COMMUNITY}, "you imported"),
            ("lite", {"num_ctx": 3}, "context size"),
            ("lite", {"max_tokens": 10}, "Answer length"),
            ("lite", {"think": "yes"}, "Thinking"),
            ("lite", {"keep_alive": "forever"}, "Keep loaded"),
            ("nope", {}, "Unknown"),
        ]
        for profile, config, text in cases:
            with self.assertRaises(bp.BrainProfileError, msg=str(config)) as caught:
                bp.validate(profile, config, installed=INSTALLED)
            self.assertIn(text, str(caught.exception))

    def test_set_activate_reset_round_trip(self):
        bp.set_profile("lite", {"model": "qwen3.5:2b", "num_ctx": 2048}, installed=INSTALLED)
        self.assertEqual(bp.get("lite")["model"], "qwen3.5:2b")
        bp.activate("lite")
        self.assertEqual(bp.active(), "lite")
        bp.reset("lite")
        self.assertIsNone(bp.get("lite")["model"])
        self.assertEqual(bp.active(), "auto")  # the active profile was reset

    def test_a_stored_bad_value_never_leaks_through_get(self):
        state.save_settings({bp.PROFILES_SETTING: {"lite": {"model": "x", "junk": 1}}, bp.ACTIVE_SETTING: "bogus"})
        self.assertNotIn("junk", bp.get("lite"))
        self.assertEqual(bp.active(), "auto")


class BuildTests(IsolatedState):
    def build(self, prompt="hello", **kwargs):
        with mock.patch.object(runtime, "make_engine", return_value=mock.Mock()) as make:
            agent, engine, broker, groups = runtime.build(prompt, runtime.MODELS[0], "phone", **kwargs)
        return agent, broker, make

    def test_the_default_build_is_unchanged(self):
        agent, broker, make = self.build()
        make.assert_called_once_with(model_choice.DEFAULT, "balanced")
        self.assertEqual(agent.jarvis_brain["model"], model_choice.DEFAULT)
        self.assertEqual(agent._max_tokens, models.PROFILES["balanced"]["max_tokens"])

    def test_a_profile_context_and_answer_length_reach_the_engine(self):
        state.save_settings({bp.ACTIVE_SETTING: "lite", bp.PROFILES_SETTING: {
            "lite": {"model": "qwen3.5:4b", "num_ctx": 2048, "max_tokens": 300}}})
        with mock.patch.object(bp, "_installed_or_none", return_value=INSTALLED):
            agent, broker, make = self.build()
        make.assert_called_once_with("qwen3.5:4b", "balanced", num_ctx=2048)
        self.assertEqual(agent._max_tokens, 300)
        audit = [e for e in state.recent_audit(20) if e["kind"] == "brain"][-1]
        self.assertIn("lite", audit["details"])

    def test_reflex_runs_no_model(self):
        state.save_settings({bp.ACTIVE_SETTING: "reflex"})
        with self.assertRaises(bp.ReflexOnly):
            self.build()

    def test_activating_community_never_gives_it_tools(self):
        state.save_settings({bp.ACTIVE_SETTING: "community", bp.PROFILES_SETTING: {"community": {"model": COMMUNITY}}})
        with mock.patch.object(bp, "_installed_or_none", return_value=INSTALLED), \
                mock.patch.object(model_trust, "current_digest", return_value="d" * 12):
            agent, broker, make = self.build("open notepad")
        self.assertEqual(agent.jarvis_brain["model"], COMMUNITY)
        self.assertEqual(broker.tools, {})

    def test_the_engine_options_share_engines_and_never_close_them(self):
        a = models.make_engine("qwen3.5:9b", "balanced", num_ctx=2048)
        self.assertIs(a, models.make_engine("qwen3.5:9b", "balanced", num_ctx=2048))
        self.assertIsNot(a, models.make_engine("qwen3.5:9b", "balanced"))
        self.assertTrue(a.jarvis_shared)
        a._client = mock.Mock()
        models.release_engine(a)
        a._client.close.assert_not_called()

    def test_the_engine_allowlist_covers_profile_models_only(self):
        self.assertTrue(models.local_model_allowed("qwen2.5-coder:7b"))
        self.assertTrue(models.local_model_allowed(COMMUNITY))
        self.assertFalse(models.local_model_allowed("random/unknown:1b"))


class BrainRouteTests(SignedIn):
    URL = "/api/v1/ai-hub/brains"

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(bp, "installed_tags", return_value=frozenset(INSTALLED)))
        self.enterContext(mock.patch.object(bp, "recommended_model", return_value="qwen3.5:2b"))
        self.enterContext(mock.patch.object(state, "paused", return_value=False))

    def post(self, **body):
        return self.desk.post(self.URL, headers=self.auth, json=body)

    def test_unsigned_requests_are_refused(self):
        self.assertEqual(self.desk.get(self.URL).status_code, 401)
        self.assertEqual(self.desk.post(self.URL, json={"action": "activate", "profile": "lite"}).status_code, 401)

    def test_get_lists_profiles_active_auto_and_validity(self):
        view = self.desk.get(self.URL, headers=self.auth).json()
        self.assertEqual(view["active"], "auto")
        self.assertEqual(set(view["profiles"]), set(bp.PROFILE_NAMES))
        self.assertEqual(view["auto"]["profile"], "balanced")
        self.assertTrue(view["auto"]["reason"])
        self.assertTrue(view["profiles"]["community"]["experimental"])
        self.assertFalse(view["profiles"]["community"]["valid"])  # nothing chosen yet
        self.assertTrue(view["profiles"]["lite"]["valid"])

    def test_set_activate_and_reset(self):
        done = self.post(action="set", profile="lite", config={"model": "qwen3.5:2b", "num_ctx": 2048})
        self.assertEqual(done.status_code, 200, done.text)
        self.assertEqual(done.json()["profiles"]["lite"]["model"], "qwen3.5:2b")
        self.assertEqual(self.post(action="activate", profile="lite").json()["active"], "lite")
        self.assertEqual(self.post(action="reset", profile="lite").json()["active"], "auto")

    def test_invalid_models_and_actions_are_refused(self):
        for body in ({"action": "set", "profile": "lite", "config": {"model": "qwen3.5:27b"}},
                     {"action": "set", "profile": "lite", "config": {"model": COMMUNITY}},
                     {"action": "set", "profile": "balanced", "config": {"model": "evil:1b"}},
                     {"action": "set", "profile": "lite", "config": "x"},
                     {"action": "activate", "profile": "nope"},
                     {"action": "explode", "profile": "lite"}):
            answer = self.post(**body)
            self.assertEqual(answer.status_code, 400, body)
            self.assertTrue(answer.json()["error"].endswith("."), answer.text)
        self.assertEqual(state.load_settings()["brain_profiles"], {})

    def test_activating_a_community_profile_writes_no_trust_grant(self):
        self.post(action="set", profile="community", config={"model": COMMUNITY})
        with mock.patch.object(model_trust, "grant") as grant:
            self.assertEqual(self.post(action="activate", profile="community").status_code, 200)
        grant.assert_not_called()
        self.assertEqual(model_trust.level(COMMUNITY, "d" * 12), model_trust.CHAT_ONLY)

    def test_a_phone_with_every_grant_cannot_change_brains_but_can_read(self):
        from starlette.testclient import TestClient

        import voice_call_server as server
        from jarvis_core import app_devices

        key = app_devices.register("Pixel")
        app_devices.update(app_devices.devices()[0]["id"], grants=list(app_devices.CAPABILITIES))
        phone = TestClient(server.build_app(), base_url="https://jarvis-pc.example.ts.net")
        headers = {"X-Jarvis-Device": key}
        self.assertEqual(phone.get(self.URL, headers=headers).status_code, 200)
        for body in ({"action": "activate", "profile": "lite"},
                     {"action": "set", "profile": "lite", "config": {"model": "qwen3.5:2b"}}):
            self.assertEqual(phone.post(self.URL, headers=headers, json=body).status_code, 403)
        self.assertEqual(bp.active(), "auto")
