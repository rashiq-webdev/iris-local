"""Strict local-only mode (jarvis_core/strict_local.py, docs/intelligence/LOCAL_ONLY.md).

Every audited cloud path is tested twice: with the mode ON the network/engine factory is never reached and the user
gets the local-only sentence; with it OFF the old behaviour is unchanged. Nothing here makes a real network call.
"""
import io
import json
from pathlib import Path
import re
import sys
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import cloud_compat, models, permissions, runtime, speech, state, strict_local  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

SENTENCE = "Local-only mode is on: this stays on your PC."


def on():
    state.save_settings({"local_only_mode": True})


def audit_text():
    return state.AUDIT.read_text(encoding="utf-8") if state.AUDIT.exists() else ""


class CentralTests(IsolatedState):
    def test_default_is_off_and_sentence_is_exact(self):
        self.assertFalse(state.load_settings()["local_only_mode"])
        self.assertFalse(strict_local.enabled())
        self.assertEqual(strict_local.SENTENCE, SENTENCE)

    def test_models_ensure_cloud_allowed(self):
        settings = {"cloud_brain": True, "local_only_mode": True}
        with self.assertRaises(models.CloudNotAllowed) as caught:
            models.ensure_cloud_allowed(settings, everything=False)
        self.assertEqual(str(caught.exception), SENTENCE)
        models.ensure_cloud_allowed({"cloud_brain": True}, everything=False)  # OFF: unchanged
        self.assertIs(models.CloudNotAllowed, strict_local.CloudNotAllowed)

    def test_every_cloud_engine_factory_refuses_before_reading_a_key_or_opening_a_client(self):
        on()
        with mock.patch("jarvis_core.secret_store.get_secret", return_value="k") as key, \
                mock.patch("httpx.Client") as client, mock.patch("anthropic.Anthropic") as sdk:
            for call in (lambda: models.make_cloud_engine("openai/gpt-oss-120b"),
                         lambda: models.make_cloud_engine("openai/gpt-oss-120b", "groq"),
                         lambda: models.make_claude_engine("claude-haiku-5-5"),
                         lambda: models.make_cloud_engine("claude-haiku-5-5"),
                         lambda: models.engine_for("claude-haiku-5-5"),
                         lambda: models.engine_for("openai/gpt-oss-20b"),
                         *[(lambda pid=pid: cloud_compat.make_compat_engine(pid, "x")) for pid in cloud_compat.COMPAT]):
                with self.assertRaises(models.CloudNotAllowed) as caught:
                    call()
                self.assertEqual(str(caught.exception), SENTENCE)
        key.assert_not_called()
        client.assert_not_called()
        sdk.assert_not_called()

    def test_groq_engine_built_before_the_switch_stops_sending(self):
        with mock.patch("jarvis_core.secret_store.get_secret", return_value="k"):
            engine = models.make_cloud_engine("openai/gpt-oss-120b")
        on()
        from openjarvis.core.types import Message, Role
        from openjarvis.engine._openai_compat import _OpenAICompatibleEngine

        with mock.patch.object(_OpenAICompatibleEngine, "generate") as send, self.assertRaises(models.CloudNotAllowed):
            engine.generate([Message(role=Role.USER, content="hello")], model="openai/gpt-oss-120b")
        send.assert_not_called()

    def test_claude_engine_built_before_the_switch_stops_sending(self):
        with mock.patch("jarvis_core.secret_store.get_secret", return_value="k"),                 mock.patch("anthropic.Anthropic") as sdk:
            engine = models.make_claude_engine("claude-haiku-5-5")
            on()
            from openjarvis.core.types import Message, Role

            with self.assertRaises(models.CloudNotAllowed):
                engine.generate([Message(role=Role.USER, content="hello")], model="claude-haiku-5-5")
        self.assertEqual(sdk.return_value.messages.method_calls, [])

    def test_claude_through_a_localhost_proxy_is_refused_too(self):
        on()
        state.save_settings({"claude_base_url": "http://127.0.0.1:18080"})
        with mock.patch("anthropic.Anthropic") as sdk, self.assertRaises(models.CloudNotAllowed):
            models.make_claude_engine("claude-haiku-5-5")
        sdk.assert_not_called()

    def test_a_cloud_tag_on_the_ollama_path_is_refused(self):
        on()
        with mock.patch.object(models, "_local_engine") as local, self.assertRaises(models.CloudNotAllowed):
            models.make_engine("gpt-oss:120b-cloud")
        local.assert_not_called()

    def test_off_behaviour_is_unchanged(self):
        with mock.patch("jarvis_core.secret_store.get_secret", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "No Groq API key"):
                models.make_cloud_engine("openai/gpt-oss-120b")
            with self.assertRaisesRegex(RuntimeError, "No Claude API key"):
                models.make_claude_engine("claude-haiku-5-5")

    def test_a_cloud_engine_built_before_the_switch_stops_sending(self):
        calls = []
        import httpx

        def handler(request):
            calls.append(request)
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "hi"}}]})

        state.save_settings({"cloud_brain": True})
        with mock.patch("jarvis_core.secret_store.get_secret", return_value="k"):
            engine = cloud_compat.make_compat_engine("openrouter", "openai/gpt-oss-120b",
                                                     transport=httpx.MockTransport(handler))
        on()
        from openjarvis.core.types import Message, Role

        with self.assertRaises(models.CloudNotAllowed):
            engine.generate([Message(role=Role.USER, content="hello")], model="openai/gpt-oss-120b")
        self.assertEqual(calls, [])

    def test_blocked_attempts_are_audited_without_content(self):
        on()
        with self.assertRaises(models.CloudNotAllowed):
            models.make_cloud_engine("openai/gpt-oss-120b", "groq")
        text = audit_text()
        entry = [json.loads(line) for line in text.splitlines() if '"local_only"' in line][-1]
        self.assertEqual((entry["kind"], entry["outcome"]), ("local_only", "blocked"))
        details = json.loads(entry["details"]) if isinstance(entry["details"], str) else entry["details"]
        self.assertEqual(details, {"kind": "cloud_brain", "provider": "groq"})


class RuntimeTests(IsolatedState):
    CLOUD = {"cloud_brain": True, "cloud_scope": "all", "cloud_provider": "groq",
             "cloud_consent": {"scope": "all", "provider": "groq", "since": "2026-11-27T10:00:00+05:30"}}

    def test_cloud_ready_and_for_all_are_false_in_strict_mode(self):
        state.save_settings(self.CLOUD)
        with mock.patch("jarvis_core.secret_store.has_secret", return_value=True):
            self.assertTrue(runtime.cloud_ready())
            self.assertTrue(runtime.cloud_for_all(state.load_settings()))
            on()
            self.assertFalse(runtime.cloud_ready())
            self.assertFalse(runtime.cloud_for_all(state.load_settings()))
            self.assertEqual(runtime.choose_brain("what is the weather in Chennai", ["web"], True,
                                                  state.load_settings())[0], "local")

    def test_build_stays_local_and_never_builds_a_cloud_engine(self):
        state.save_settings(self.CLOUD)
        on()
        local = mock.Mock()
        with mock.patch("jarvis_core.secret_store.has_secret", return_value=True), \
                mock.patch.object(runtime, "make_cloud_engine") as cloud, \
                mock.patch.object(runtime, "make_engine", return_value=local):
            agent, engine, _broker, _groups = runtime.build("what is the weather in Chennai", runtime.MODELS[0],
                                                            "dashboard", confirmer=lambda summary: False)
        cloud.assert_not_called()
        self.assertIs(engine, local)
        self.assertEqual(agent.jarvis_brain["brain"], "local")

    def test_a_forced_cloud_choice_in_build_is_blocked_and_audited(self):
        state.save_settings(self.CLOUD)
        on()
        local = mock.Mock()
        with mock.patch.object(runtime, "choose_brain", return_value=("cloud", ["web"])), \
                mock.patch.object(runtime, "make_cloud_engine") as cloud, \
                mock.patch.object(runtime, "make_engine", return_value=local):
            agent, *_ = runtime.build("hello there", runtime.MODELS[0], "dashboard", confirmer=lambda s: False)
        cloud.assert_not_called()
        self.assertEqual(agent.jarvis_brain["brain"], "local")
        self.assertIn('"blocked"', audit_text())

    def test_off_still_picks_the_cloud(self):
        state.save_settings(self.CLOUD)
        with mock.patch("jarvis_core.secret_store.has_secret", return_value=True):
            self.assertEqual(runtime.choose_brain("what is the weather in Chennai", ["web"], True,
                                                  state.load_settings())[0], "cloud")


class SpeechTests(IsolatedState):
    def test_gemini_tts_makes_no_call_in_strict_mode(self):
        on()
        with mock.patch("httpx.post") as post, mock.patch("jarvis_core.secret_store.get_secret") as key, \
                self.assertRaises(models.CloudNotAllowed):
            speech.gemini_wav("hello")
        post.assert_not_called()
        key.assert_not_called()

    def test_synthesize_uses_the_pc_voice_and_never_gemini(self):
        state.save_settings({"english_voice": "gemini"})
        on()
        with mock.patch.object(speech, "gemini_wav") as gemini, mock.patch("httpx.post") as post, \
                mock.patch.object(speech, "english_wav", return_value=b"RIFFlocal") as local:
            self.assertEqual(speech.synthesize("Hello there", "en"), b"RIFFlocal")
        gemini.assert_not_called()
        post.assert_not_called()
        local.assert_called_once()
        self.assertIn("cloud_speech", audit_text())

    def test_off_still_uses_gemini_when_chosen(self):
        state.save_settings({"english_voice": "gemini"})
        with mock.patch.object(speech, "gemini_wav", return_value=b"RIFFgemini") as gemini:
            self.assertEqual(speech.synthesize("Hello there", "en"), b"RIFFgemini")
        gemini.assert_called_once()


class ExternalAgentTests(IsolatedState):
    def test_claude_and_codex_functions_refuse(self):
        from jarvis_core import codex_status, tools_misc

        on()
        with mock.patch.object(tools_misc.subprocess, "run") as run, mock.patch.object(tools_misc.subprocess,
                                                                                     "Popen") as popen:
            for call in (lambda: tools_misc.claude_code_send("go"), lambda: tools_misc.claude_code_start("do it"),
                         lambda: tools_misc.open_claude_code_window(""),
                         lambda: tools_misc.claude_terminal_type({}, "x"), lambda: tools_misc.claude_app_type({}, "x"),
                         lambda: codex_status.send("t", "x")):
                with self.assertRaises(models.CloudNotAllowed):
                    call()
        run.assert_not_called()
        popen.assert_not_called()

    def test_broker_denies_the_send_to_claude_tools(self):
        from jarvis_core.broker import Broker

        broker = Broker(runtime.all_tools(None), "dashboard", confirmer=lambda summary: True, mode="advanced")
        on()
        for name in sorted(strict_local.EXTERNAL_AI_TOOLS):
            allowed, why = broker.decide(name, {"message": "hi", "task": "x"})
            self.assertFalse(allowed, name)
            self.assertIn(SENTENCE, why)

    def test_direct_actions_are_refused_with_the_sentence(self):
        on()
        for action in ("claude.send", "claude.start", "codex.send"):
            reason = permissions.authorize(action, {"confirmed": True}, permissions.Caller("desktop", "", True))
            self.assertEqual(reason[1], 403, action)
            self.assertIn(SENTENCE, reason[0])

    def test_direct_actions_are_unchanged_when_off(self):
        reason = permissions.authorize("claude.send", {"confirmed": True}, permissions.Caller("desktop", "", True))
        self.assertIsNone(reason)


class PermissionTests(IsolatedState):
    PC = permissions.Caller("desktop", "", True)
    PHONE = permissions.Caller("phone", "dev1", False)

    def test_pc_can_turn_it_on_and_off_off_needs_confirm(self):
        self.assertIsNone(permissions.authorize("settings.local_only", {"on": True}, self.PC))
        self.assertEqual(permissions.authorize("settings.local_only", {"on": False}, self.PC)[1], 400)
        self.assertIsNone(permissions.authorize("settings.local_only", {"on": False, "confirmed": True}, self.PC))

    def test_a_phone_with_the_assistant_grant_can_turn_it_on_but_never_off(self):
        with mock.patch("jarvis_core.app_devices.allowed", return_value=True):
            self.assertIsNone(permissions.authorize("settings.local_only", {"on": True}, self.PHONE))
            for data in ({"on": False}, {"on": False, "confirmed": True}, {}):
                self.assertEqual(permissions.authorize("settings.local_only", data, self.PHONE)[1], 403, data)

    def test_a_phone_without_the_grant_cannot_turn_it_on(self):
        with mock.patch("jarvis_core.app_devices.allowed", return_value=False):
            self.assertEqual(permissions.authorize("settings.local_only", {"on": True}, self.PHONE)[1], 403)

    def test_on_works_while_paused_off_does_not(self):
        with mock.patch.object(state, "paused", return_value=True):
            self.assertIsNone(permissions.authorize("settings.local_only", {"on": True}, self.PC))
            self.assertEqual(permissions.authorize("settings.local_only", {"on": False, "confirmed": True},
                                                   self.PC)[1], 409)


def device_patches():
    from jarvis_core import app_devices

    return [mock.patch.object(app_devices, "device", return_value={"id": "dev1", "name": "Pixel"}),
            mock.patch.object(app_devices, "check", return_value=True),
            mock.patch.object(app_devices, "allowed", return_value=True),
            mock.patch.object(app_devices, "exists", return_value=True)]


class RouteTests(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server
        from starlette.testclient import TestClient

        self.server = server
        self.client = TestClient(server.build_app(), client=("127.0.0.1", 50123), raise_server_exceptions=False)
        for patch in device_patches():
            patch.start()
            self.addCleanup(patch.stop)
        relay = mock.patch.object(server, "_relay_calls", {})
        relay.start()
        self.addCleanup(relay.stop)

    PHONE = {"X-Jarvis-Device": "phone"}
    BODY = {"model": "claude-haiku-5-5", "max_tokens": 10, "messages": [{"role": "user", "content": "hi"}]}

    def desktop(self):
        from jarvis_server import web

        patches = [mock.patch.object(web, "authorized", return_value=True),
                   mock.patch.object(web, "caller", return_value=permissions.Caller("desktop", "", True))]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    # --- the toggle route
    def test_signed_out_is_401(self):
        self.assertEqual(self.client.post("/api/v1/settings/local-only", json={"on": True}).status_code, 401)
        self.assertFalse(state.load_settings()["local_only_mode"])

    def test_phone_turns_it_on_but_cannot_turn_it_off(self):
        reply = self.client.post("/api/v1/settings/local-only", json={"on": True}, headers=self.PHONE)
        self.assertEqual((reply.status_code, reply.json()["local_only_mode"]), (200, True))
        self.assertTrue(state.load_settings()["local_only_mode"])
        reply = self.client.post("/api/v1/settings/local-only", json={"on": False, "confirmed": True},
                                 headers=self.PHONE)
        self.assertEqual(reply.status_code, 403)
        self.assertTrue(state.load_settings()["local_only_mode"])

    def test_phone_without_the_assistant_grant_is_refused(self):
        from jarvis_core import app_devices

        with mock.patch.object(app_devices, "allowed", return_value=False):
            reply = self.client.post("/api/v1/settings/local-only", json={"on": True}, headers=self.PHONE)
        self.assertEqual(reply.status_code, 403)
        self.assertFalse(state.load_settings()["local_only_mode"])

    def test_the_pc_turns_it_off_only_when_confirmed(self):
        on()
        self.desktop()
        self.assertEqual(self.client.post("/api/v1/settings/local-only", json={"on": False}).status_code, 400)
        self.assertTrue(state.load_settings()["local_only_mode"])
        reply = self.client.post("/api/v1/settings/local-only", json={"on": False, "confirmed": True})
        self.assertEqual(reply.status_code, 200)
        self.assertFalse(state.load_settings()["local_only_mode"])

    def test_the_value_must_be_a_real_boolean(self):
        self.desktop()
        for bad in ({"on": "yes"}, {"on": 1}, {}):
            self.assertEqual(self.client.post("/api/v1/settings/local-only", json=bad).status_code, 400, bad)

    # --- the phone relay and the Google key
    def test_relay_makes_no_call_in_strict_mode(self):
        on()
        sent = []

        async def fake_post(self, url, content, headers):
            sent.append(url)

        with mock.patch("httpx.AsyncClient.post", fake_post), \
                mock.patch("jarvis_core.secret_store.get_secret", return_value="k"):
            reply = self.client.post("/brain/v1/messages", json=self.BODY, headers=self.PHONE)
        self.assertEqual(sent, [])
        self.assertEqual(reply.status_code, 403)
        self.assertEqual(reply.json()["error"]["message"], SENTENCE)
        self.assertIn("phone_relay", audit_text())

    def test_relay_with_a_localhost_proxy_is_refused_too(self):
        on()
        state.save_settings({"claude_base_url": "http://127.0.0.1:18080"})
        with mock.patch("httpx.AsyncClient.post") as post, \
                mock.patch("jarvis_core.secret_store.get_secret", return_value="k"):
            reply = self.client.post("/brain/v1/messages", json=self.BODY, headers=self.PHONE)
        post.assert_not_called()
        self.assertEqual(reply.status_code, 403)

    def test_relay_off_is_unchanged(self):
        class Reply:
            status_code, content = 200, b"{}"

        async def fake_post(self, url, content, headers):
            return Reply()

        with mock.patch("httpx.AsyncClient.post", fake_post), \
                mock.patch("jarvis_core.secret_store.get_secret", return_value="k"):
            reply = self.client.post("/brain/v1/messages", json=self.BODY, headers=self.PHONE)
        self.assertEqual(reply.status_code, 200)

    def test_google_key_is_not_handed_to_the_phone_in_strict_mode(self):
        on()
        with mock.patch("jarvis_core.secret_store.get_secret", return_value="test-google-key") as key:
            reply = self.client.post("/app/google-key", headers=self.PHONE)
        self.assertEqual(reply.status_code, 403)
        self.assertNotIn("test-google-key", reply.text)
        self.assertEqual(reply.json()["error"], SENTENCE)
        key.assert_not_called()
        with mock.patch("jarvis_core.secret_store.get_secret", return_value="test-google-key"):
            state.save_settings({"local_only_mode": False})
            self.assertEqual(self.client.post("/app/google-key", headers=self.PHONE).json(),
                             {"key": "test-google-key"})

    # --- the phone learns the setting
    def test_connect_info_publishes_the_flag(self):
        from jarvis_core import app_devices, connect_lan, connect_vpn

        quiet = {"running": False, "fingerprint": "", "port": 0, "addresses": [], "domain": ""}
        with mock.patch.object(connect_lan, "status", return_value=quiet), \
                mock.patch.object(connect_vpn, "status", return_value=quiet), \
                mock.patch.object(app_devices, "identity", return_value={"state": "none"}):
            self.assertIs(self.client.get("/app/connect-info", headers=self.PHONE).json()["local_only_mode"], False)
            on()
            self.assertIs(self.client.get("/app/connect-info", headers=self.PHONE).json()["local_only_mode"], True)

    def test_status_and_settings_payload_expose_the_flag(self):
        on()
        self.assertTrue(self.server._cloud_status(state.load_settings())["local_only_mode"])
        self.assertFalse(self.server._cloud_status(state.load_settings())["on"])

    # --- typed chat, voice and the brain switch
    def test_ask_cloud_by_voice_gets_the_sentence_and_nothing_runs(self):
        on()
        self.desktop()
        with mock.patch.object(self.server, "run_turn") as run, \
                mock.patch.object(self.server, "ensure_ollama"):
            reply = self.client.post("/api/v1/chat", json={"text": "what is two plus two", "brain": "cloud"})
            stream = self.client.post("/api/v1/chat/stream", json={"text": "hello", "brain": "cloud"})
        run.assert_not_called()
        self.assertEqual(reply.json()["reply"], SENTENCE)
        done = json.loads(stream.text.strip().splitlines()[-1])
        self.assertEqual((done["type"], done["reply"]), ("done", SENTENCE))

    def test_a_blocked_turn_shows_the_plain_sentence_not_jarvis_error(self):
        on()
        self.desktop()
        with mock.patch.object(self.server, "run_turn", side_effect=models.CloudNotAllowed(SENTENCE)), \
                mock.patch.object(self.server, "ensure_ollama"):
            reply = self.client.post("/api/v1/chat", json={"text": "hello"})
        self.assertEqual((reply.status_code, reply.json()["error"]), (403, SENTENCE))

    def test_picking_a_cloud_brain_is_refused(self):
        on()
        self.desktop()
        with mock.patch("jarvis_core.secret_store.has_secret", return_value=True):
            for body in ({"action": "brain_set", "target": "groq"}, {"action": "brain_claude"},
                         {"action": "brain_cloud"}):
                reply = self.client.post("/control", json=body)
                self.assertEqual(reply.status_code, 409, body)
                self.assertEqual(reply.json()["error"], SENTENCE)
        self.assertEqual(self.client.post("/control", json={"action": "brain_local"}).status_code, 200)


class WebQueryTests(IsolatedState):
    def test_strict_mode_asks_before_a_query_that_is_not_the_users_words(self):
        from jarvis_core import taint

        tainted = {"read_document"}
        args = {"query": "salary of Asha Rao 4821 Park Lane"}
        self.assertIsNone(taint.needs_approval("web_search", args, "look something up", tainted))  # off: ungated
        on()
        for name in ("web_search", "youtube_search", "play_on_youtube"):
            self.assertIn("strict local-only", taint.needs_approval(name, args, "look something up", tainted))
        self.assertIsNone(taint.needs_approval("web_search", {"query": "weather in Chennai"},
                                               "search weather in Chennai", tainted))     # the user's own words
        self.assertIsNone(taint.needs_approval("web_search", args, "look something up", set()))  # nothing read first


class VoiceRouteTests(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server
        from starlette.testclient import TestClient
        from jarvis_server import web

        self.server = server
        self.client = TestClient(server.build_app(), client=("127.0.0.1", 50123), raise_server_exceptions=False)
        for patch in (mock.patch.object(web, "authorized", return_value=True),
                      mock.patch.object(web, "caller", return_value=permissions.Caller("desktop", "", True)),
                      mock.patch.object(server, "ensure_ollama")):
            patch.start()
            self.addCleanup(patch.stop)

    def test_stream_error_is_the_plain_sentence(self):
        on()
        with mock.patch.object(self.server, "run_turn", side_effect=models.CloudNotAllowed(SENTENCE)):
            reply = self.client.post("/api/v1/chat/stream", json={"text": "hello"})
        last = json.loads(reply.text.strip().splitlines()[-1])
        self.assertEqual((last["type"], last["error"]), ("error", SENTENCE))

    def test_voice_turn_is_the_plain_sentence(self):
        import numpy

        on()
        pcm = numpy.zeros(16000, dtype="<i2").tobytes()
        from jarvis_core import voiceprint

        with mock.patch.object(voiceprint, "gate", side_effect=models.CloudNotAllowed(SENTENCE)):
            reply = self.client.post("/api/v1/voice", content=pcm)
        self.assertEqual((reply.status_code, reply.json()["error"]), (403, SENTENCE))


class BrowserVoiceTests(unittest.TestCase):
    def test_the_call_page_only_speaks_with_a_local_voice_in_strict_mode(self):
        html = (PROJECT / "voice_call.html").read_text(encoding="utf-8")
        self.assertIn("window.strictLocalOnly = live.local_only_mode === true", html)
        self.assertRegex(html, r"strictLocalOnly\)\s*\{[^}]*localService")


class SettingsCliTests(IsolatedState):
    def run_cli(self, *args, answer=None):
        import settings as cli

        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["settings.py", *args]), mock.patch("sys.stdout", out), \
                mock.patch("builtins.input", return_value=answer or ""):
            code = cli.main()
        return code, out.getvalue()

    def test_show_on_off(self):
        self.assertIn("off", self.run_cli("local-only")[1])
        self.assertEqual(self.run_cli("local-only", "on")[0], 0)
        self.assertTrue(state.load_settings()["local_only_mode"])
        self.assertIn("ON", self.run_cli("local-only", "show")[1])
        self.assertEqual(self.run_cli("local-only", "off", answer="no")[0], 1)  # not confirmed: stays on
        self.assertTrue(state.load_settings()["local_only_mode"])
        self.assertEqual(self.run_cli("local-only", "off", answer="yes")[0], 0)
        self.assertFalse(state.load_settings()["local_only_mode"])


# ------------------------------------------------------------------ the static guard
CLOUD_HOSTS = re.compile(r"api\.groq\.com|api\.anthropic\.com|generativelanguage\.googleapis\.com|openrouter\.ai|"
                         r"api\.cerebras\.ai|api\.mistral\.ai|api\.together\.(?:ai|xyz)|api\.deepseek\.com|"
                         r"(?<![\w.-])api\.x\.ai|api\.fireworks\.ai", re.I)
CLOUD_SDKS = re.compile(r"^\s*(?:import|from)\s+(?:anthropic|openai|groq|google\.generativeai|google\.genai|"
                        r"mistralai|cohere)\b", re.M)
# Audited modules that may name a cloud AI host or SDK. Each one must route through strict_local (checked below),
# except state.py (a comment) and the pure-data/UI pieces listed with a reason.
AUDITED = {
    "jarvis_core/models.py": "Groq + Claude engines: strict_local.guard at build and per call",
    "jarvis_core/cloud_compat.py": "OpenAI-compatible providers: strict_local.guard at build and per call",
    "jarvis_core/speech.py": "Gemini TTS: strict_local.guard in gemini_wav, skipped in synthesize",
    "jarvis_server/phone_app.py": "the phone's Claude relay: refused in strict mode",
}
# Files that may mention a host or SDK without calling it: the exact matching lines are pinned, so a new call added
# to the same file still fails.
NO_GUARD_NEEDED = {
    "jarvis_core/state.py": {"\"claude_base_url\": \"\",  # empty = api.anthropic.com; or a local Anthropic-compatible proxy"},
    "settings.py": {"\"'direct' = api.anthropic.com\").add_argument(\"url\")"},
    "voice_call_server.py": {"import anthropic  # noqa: F401"},
}


def scan(text):
    return bool(CLOUD_HOSTS.search(text) or CLOUD_SDKS.search(text))


def matching_lines(text):
    return {line.strip() for line in text.splitlines() if scan(line)}


def python_files():
    for folder in ("jarvis_core", "jarvis_server", "jarvis_live"):
        yield from sorted((PROJECT / folder).rglob("*.py"))
    yield from sorted(PROJECT.glob("*.py"))


class StaticGuardTests(unittest.TestCase):
    def test_the_scanner_sees_a_planted_violation(self):
        self.assertTrue(scan('httpx.post("https://api.groq.com/openai/v1/x")'))
        self.assertTrue(scan("import anthropic"))
        self.assertTrue(scan('requests.get("https://api.x.ai/v1/models")'))
        self.assertTrue(scan('urllib.request.urlopen("https://generativelanguage.googleapis.com/v1")'))
        self.assertFalse(scan('url = "https://example.com/max.api"'))

    def test_no_new_cloud_ai_call_outside_the_audited_modules(self):
        offenders = []
        allowed = set(AUDITED) | set(NO_GUARD_NEEDED)
        for path in python_files():
            relative = path.relative_to(PROJECT).as_posix()
            text = path.read_text(encoding="utf-8", errors="replace")
            if relative in NO_GUARD_NEEDED:
                if matching_lines(text) != NO_GUARD_NEEDED[relative]:
                    offenders.append(relative + ": " + repr(sorted(matching_lines(text))))
            elif relative not in allowed and scan(text):
                offenders.append(relative)
        self.assertEqual(offenders, [], "a new cloud AI host or SDK appeared: audit it, gate it with "
                         "jarvis_core.strict_local, add it to AUDITED and to docs/intelligence/LOCAL_ONLY.md")

    def test_every_audited_module_uses_the_guard_and_still_exists(self):
        for relative in AUDITED:
            text = (PROJECT / relative).read_text(encoding="utf-8")
            self.assertTrue(scan(text), relative + " no longer names a cloud host: drop it from AUDITED")
            self.assertIn("strict_local", text, relative)

    def test_the_doc_lists_every_audited_module(self):
        doc = (PROJECT / "docs/intelligence/LOCAL_ONLY.md").read_text(encoding="utf-8")
        for relative in AUDITED:
            self.assertIn(relative, doc)


if __name__ == "__main__":
    unittest.main()
