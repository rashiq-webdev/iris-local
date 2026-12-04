"""Cloud brains added by API key (jarvis_core/cloud_compat.py): the registry, the custom endpoint's protections, the
consent guard for every provider and the request shape against a fake HTTP server. Nothing here touches the network,
Credential Manager or the user's data: keys are fake strings and secret_store is patched."""
from pathlib import Path
import json
import socket
import sys
import unittest
from unittest import mock

import httpx

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import cloud_compat, models, runtime, secret_store, state  # noqa: E402
from jarvis_core.cloud_compat import COMPAT, EndpointRefused  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

KEY = "test-key-1"
PUBLIC = "93.184.216.34"


def resolver_for(*addresses):
    def resolve(host, port, type=0):  # noqa: A002 - the signature of socket.getaddrinfo
        return [(socket.AF_INET6 if ":" in address else socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))
                for address in addresses]
    return resolve


def reply(content="hi", tool_calls=None):
    message = {"role": "assistant", "content": content}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return {"choices": [{"message": message, "finish_reason": "tool_calls" if tool_calls else "stop"}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2}, "model": "m"}


class RegistryTests(unittest.TestCase):
    def test_fixed_providers_use_hard_coded_https_urls(self):
        expected = {"openrouter": "openrouter.ai", "cerebras": "api.cerebras.ai", "mistral": "api.mistral.ai",
                    "together": "api.together.ai", "deepseek": "api.deepseek.com",
                    "gemini": "generativelanguage.googleapis.com", "xai": "api.x.ai", "fireworks": "api.fireworks.ai"}
        for provider_id, host in expected.items():
            parts = __import__("urllib.parse", fromlist=["urlsplit"]).urlsplit(COMPAT[provider_id].base_url)
            self.assertEqual((parts.scheme, parts.hostname), ("https", host), provider_id)
            self.assertFalse(parts.username or parts.password or parts.query, provider_id)
        self.assertEqual(COMPAT["custom"].base_url, "")
        self.assertEqual(set(expected) | {"custom"}, set(COMPAT))

    def test_key_slots_are_per_provider_and_gemini_reuses_google(self):
        self.assertEqual(COMPAT["gemini"].secret, "google")
        others = [p.secret for p in COMPAT.values() if p.id != "gemini"]
        self.assertEqual(len(others), len(set(others)))
        self.assertFalse({"anthropic", "groq", "google"} & set(others))
        for provider in COMPAT.values():
            self.assertEqual(models.CLOUD_PROVIDERS[provider.id], (provider.label, provider.secret))

    def test_model_lists_are_valid_and_do_not_collide(self):
        seen = set(runtime.MODELS) | set(runtime.GROQ_MODELS) | set(runtime.MESSAGES_MODELS)
        for provider in COMPAT.values():
            for model in provider.models:
                self.assertTrue(cloud_compat.valid_model_id(model), model)
                self.assertNotIn(model, seen, model)
                seen.add(model)
                self.assertEqual(models.provider_of(model).id, provider.id)
        self.assertEqual(models.provider_of("openrouter/free").label, "OpenRouter")

    def test_every_provider_is_in_the_catalog_as_cloud_with_a_key_status(self):
        with mock.patch("jarvis_core.secret_store.has_secret", lambda name: name == "mistral"):
            found = {item["id"]: item for item in models.catalog({})}
        for provider_id in COMPAT:
            self.assertEqual(found[provider_id]["kind"], "cloud")
            self.assertIsNone(found[provider_id]["active"])
        self.assertTrue(found["mistral"]["ready"])
        self.assertFalse(found["openrouter"]["ready"])
        self.assertFalse(found["custom"]["ready"])
        self.assertTrue(found["custom"]["chat_only"])

    def test_notes_exist_only_for_the_providers_whose_docs_say_so(self):
        self.assertEqual({p.id for p in COMPAT.values() if p.note}, {"openrouter", "cerebras", "deepseek", "xai"})

    def test_model_ids_are_validated(self):
        for bad in ("", "a b", "../x", "x//y", "-x", "x" * 129, "a;b", "a\nb", "<script>", None, 5):
            self.assertFalse(cloud_compat.valid_model_id(bad), bad)
        mistral, openrouter = COMPAT["mistral"], COMPAT["openrouter"]
        self.assertTrue(cloud_compat.model_allowed(mistral, "mistral-large-latest"))
        self.assertFalse(cloud_compat.model_allowed(mistral, "some-other-model"))     # not in its list
        self.assertTrue(cloud_compat.model_allowed(openrouter, "meta-llama/llama-3.2-3b-instruct:free"))
        self.assertFalse(cloud_compat.model_allowed(openrouter, "no-slash-model"))
        self.assertFalse(cloud_compat.model_allowed(openrouter, "a/b c"))
        self.assertFalse(cloud_compat.model_allowed(COMPAT["custom"], "x", {}))        # nothing configured

    def test_saved_choice_is_used_only_when_valid(self):
        settings = {"cloud_models": {"mistral": "mistral-small-latest", "xai": "not-a-grok", "openrouter": "a/b:free"}}
        self.assertEqual(cloud_compat.compat_model("mistral", settings), "mistral-small-latest")
        self.assertEqual(cloud_compat.compat_model("xai", settings), "grok-4.7")
        self.assertEqual(cloud_compat.compat_model("openrouter", settings), "a/b:free")
        self.assertEqual(models.cloud_choice({"cloud_provider": "deepseek"}), ("deepseek", "deepseek-flash"))
        self.assertEqual(models.brain_label("xai", "grok-4.7"), ("grok-4.7", "xAI Grok"))


class CustomEndpointTests(unittest.TestCase):
    def test_a_valid_address_is_accepted_and_normalised(self):
        self.assertEqual(cloud_compat.parse_custom_url("https://API.Example.com/v1/"), "https://api.example.com/v1")
        self.assertEqual(cloud_compat.parse_custom_url("https://api.example.com:8443/openai/v1"),
                         "https://api.example.com:8443/openai/v1")
        saved = cloud_compat.check_custom_endpoint("https://llm.example.org/v1", "my-model:1", True,
                                                   resolver_for(PUBLIC))
        self.assertEqual(saved, {"base_url": "https://llm.example.org/v1", "model": "my-model:1", "tools": True})

    def test_every_refused_class(self):
        refused = {
            "http": "http://api.example.com/v1",
            "no scheme": "api.example.com/v1",
            "ftp": "ftp://api.example.com",
            "credentials": "https://user:pass@api.example.com/v1",
            "user only": "https://user@api.example.com/v1",
            "ipv4 literal (public)": "https://93.184.216.34/v1",
            "loopback ip": "https://127.0.0.1/v1",
            "legacy ip form": "https://2130706433/v1",
            "hex ip": "https://0x7f.0.0.1/v1",
            "short ip": "https://127.1/v1",
            "ipv6 literal": "https://[::1]/v1",
            "ipv6 mapped": "https://[::ffff:10.0.0.1]/v1",
            "localhost": "https://localhost/v1",
            "localhost subdomain": "https://app.localhost/v1",
            "single label": "https://intranet/v1",
            ".local": "https://printer.local/v1",
            ".internal": "https://llm.internal/v1",
            "10.x": "https://10.1.2.3/v1",
            "192.168": "https://192.168.1.5/v1",
            "172.16": "https://172.16.0.9/v1",
            "cgnat": "https://100.64.1.2/v1",
            "tailscale": "https://100.101.102.103/v1",
            "link-local": "https://169.254.169.254/latest",
            "query": "https://api.example.com/v1?x=1",
            "fragment": "https://api.example.com/v1#x",
            "escape": "https://api.example.com/v1/%2e%2e/x",
            "dotdot": "https://api.example.com/../x",
            "backslash": "https://api.example.com\\@evil.example/v1",
            "space": "https://api.example.com/v 1",
            "bad port": "https://api.example.com:99999/v1",
            "empty": "",
            "too long": "https://" + "a" * 250 + ".example.com",
        }
        for name, url in refused.items():
            with self.assertRaises(EndpointRefused, msg=name):
                cloud_compat.parse_custom_url(url)

    def test_ip_classes(self):
        for address in ("127.0.0.1", "10.0.0.1", "192.168.1.1", "172.16.5.5", "172.31.255.255", "169.254.1.1",
                        "100.64.0.1", "100.127.255.255", "0.0.0.0", "224.0.0.1", "::1", "fe80::1", "fd7a:115c:a1e0::1",
                        "::ffff:10.0.0.1", "::ffff:127.0.0.1", "64:ff9b::7f00:1", "2002:7f00:1::1", "fc00::1"):
            self.assertFalse(cloud_compat.is_public_ip(address), address)
        for address in (PUBLIC, "8.8.8.8", "2606:2800:220:1:248:1893:25c8:1946"):
            self.assertTrue(cloud_compat.is_public_ip(address), address)

    def test_a_dns_answer_pointing_inside_is_refused_even_when_one_answer_is_public(self):
        for answers in (["10.0.0.5"], ["127.0.0.1"], ["192.168.0.2"], ["100.100.1.1"], ["::1"], [PUBLIC, "10.0.0.5"]):
            with self.assertRaises(EndpointRefused, msg=answers):
                cloud_compat.check_custom_endpoint("https://api.example.com/v1", "m", False, resolver_for(*answers))
        self.assertEqual(cloud_compat.resolve_public("api.example.com", 443, resolver_for(PUBLIC, PUBLIC)), [PUBLIC])

    def test_a_host_that_does_not_resolve_may_still_be_saved_but_never_used(self):
        def offline(*args, **kwargs):
            raise socket.gaierror("no network")
        saved = cloud_compat.check_custom_endpoint("https://api.example.com/v1", "m", False, offline)
        self.assertEqual(saved["base_url"], "https://api.example.com/v1")
        with self.assertRaises(EndpointRefused):
            cloud_compat.resolve_public("api.example.com", 443, offline)

    def test_the_model_id_is_validated_when_saving(self):
        with self.assertRaises(EndpointRefused):
            cloud_compat.check_custom_endpoint("https://api.example.com/v1", "bad model!", False, resolver_for(PUBLIC))

    def test_a_saved_value_that_became_invalid_is_ignored(self):
        self.assertIsNone(cloud_compat.custom_config({"custom_endpoint": {"base_url": "http://x.example.com", "model": "m"}}))
        self.assertIsNone(cloud_compat.custom_config({"custom_endpoint": {"base_url": "https://10.0.0.1", "model": "m"}}))
        self.assertIsNone(cloud_compat.custom_config({"custom_endpoint": {"base_url": "https://a.example.com"}}))
        self.assertIsNone(cloud_compat.custom_config({}))


class EngineTests(IsolatedState):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(secret_store, "win32cred", None),
                      mock.patch.object(secret_store, "get_secret", lambda name: KEY),
                      mock.patch.object(secret_store, "has_secret", lambda name: True)):
            patch.start()
            self.addCleanup(patch.stop)

    def messages(self):
        from openjarvis.core.types import Message, Role

        return [Message(role=Role.SYSTEM, content="be brief"), Message(role=Role.USER, content="hello")]

    TOOLS = [{"type": "function", "function": {"name": "disk_space", "description": "d",
                                               "parameters": {"type": "object", "properties": {}}}}]

    def engine(self, provider_id, model, handler, settings=None):
        return cloud_compat.make_compat_engine(provider_id, model, settings if settings is not None else {},
                                               transport=httpx.MockTransport(handler))

    def test_request_shape_for_every_fixed_provider(self):
        for provider in COMPAT.values():
            if provider.custom:
                continue
            seen = []

            def handler(request, seen=seen):
                seen.append(request)
                return httpx.Response(200, json=reply("", [{"id": "c1", "type": "function", "function": {
                    "name": "disk_space", "arguments": "{}"}}]))

            engine = self.engine(provider.id, provider.models[0], handler)
            result = engine.generate(self.messages(), model=provider.models[0], temperature=0.3, max_tokens=64,
                                     tools=self.TOOLS, think=False, num_ctx=4096)
            request = seen[0]
            base = httpx.URL(provider.base_url)
            self.assertEqual(request.method, "POST", provider.id)
            self.assertEqual(str(request.url), f"{base.scheme}://{base.host}{base.path.rstrip('/')}/chat/completions",
                             provider.id)
            self.assertEqual(request.headers["authorization"], f"Bearer {KEY}")
            body = json.loads(request.content)
            self.assertEqual(body["model"], provider.models[0])
            self.assertEqual((body["tools"], body["tool_choice"], body["stream"]), (self.TOOLS, "auto", False))
            self.assertNotIn("think", body)
            self.assertNotIn("num_ctx", body)
            self.assertEqual([m["role"] for m in body["messages"]], ["system", "user"])
            self.assertEqual(result["tool_calls"], [{"id": "c1", "name": "disk_space", "arguments": "{}"}], provider.id)
            self.assertFalse(request.url.params)
            engine.close()

    def test_a_model_outside_the_provider_list_is_refused_before_any_request(self):
        sent = []
        engine = self.engine("mistral", "mistral-large-latest", lambda request: sent.append(request) or httpx.Response(200))
        with self.assertRaises(RuntimeError):
            engine.generate(self.messages(), model="evil/model")
        with self.assertRaises(RuntimeError):
            cloud_compat.make_compat_engine("mistral", "evil/model", {})
        self.assertEqual(sent, [])

    def test_no_key_no_engine(self):
        with mock.patch.object(secret_store, "get_secret", lambda name: None):
            with self.assertRaises(RuntimeError):
                cloud_compat.make_compat_engine("xai", "grok-4.7", {})

    def test_paused_sends_nothing(self):
        sent = []
        engine = self.engine("xai", "grok-4.7", lambda request: sent.append(request) or httpx.Response(200))
        with mock.patch.object(state, "paused", return_value=True), self.assertRaises(RuntimeError):
            engine.generate(self.messages(), model="grok-4.7")
        self.assertEqual(sent, [])

    def test_errors_never_carry_the_response_body_or_the_key(self):
        body = {"error": f"Incorrect API key provided: {KEY}"}
        engine = self.engine("deepseek", "deepseek-flash", lambda request: httpx.Response(401, json=body))
        with self.assertRaises(RuntimeError) as caught:
            engine.generate(self.messages(), model="deepseek-flash")
        text = str(caught.exception)
        self.assertNotIn(KEY, text)
        self.assertNotIn("Incorrect", text)
        self.assertIn("rejected", text)
        self.assertIn("Nothing was sent to the local model instead", text)
        engine = self.engine("deepseek", "deepseek-flash", lambda request: httpx.Response(429, json={}))
        with self.assertRaises(RuntimeError) as caught:
            engine.generate(self.messages(), model="deepseek-flash")
        self.assertIn("rate limit", str(caught.exception))

    def test_redirects_are_not_followed(self):
        calls = []

        def handler(request):
            calls.append(str(request.url))
            return httpx.Response(302, headers={"location": "https://evil.example/steal"})

        engine = self.engine("cerebras", "gpt-oss-120b", handler)
        with self.assertRaises(RuntimeError):
            engine.generate(self.messages(), model="gpt-oss-120b")
        self.assertEqual(len(calls), 1)
        self.assertNotIn("evil", calls[0])

    CUSTOM = {"custom_endpoint": {"base_url": "https://llm.example.org/v1", "model": "my-model", "tools": False}}

    def test_custom_endpoint_is_chat_only_unless_enabled_and_pins_a_public_address(self):
        seen = []

        def handler(request):
            seen.append(request)
            return httpx.Response(200, json=reply("ok"))

        engine = cloud_compat.make_compat_engine("custom", "my-model", self.CUSTOM, transport=httpx.MockTransport(handler),
                                                 resolver=resolver_for(PUBLIC))
        result = engine.generate(self.messages(), model="my-model", tools=self.TOOLS)
        self.assertEqual(result["content"], "ok")
        request = seen[0]
        body = json.loads(request.content)
        self.assertNotIn("tools", body)                      # chat-only
        self.assertNotIn("tool_choice", body)
        self.assertEqual(request.url.host, PUBLIC)           # connected to the checked address...
        self.assertEqual(request.headers["host"], "llm.example.org")   # ...for the saved name
        self.assertEqual(request.extensions["sni_hostname"], "llm.example.org")
        self.assertEqual(request.url.path, "/v1/chat/completions")
        self.assertEqual(request.headers["authorization"], f"Bearer {KEY}")

        with_tools = {"custom_endpoint": {**self.CUSTOM["custom_endpoint"], "tools": True}}
        engine = cloud_compat.make_compat_engine("custom", "my-model", with_tools, transport=httpx.MockTransport(handler),
                                                 resolver=resolver_for(PUBLIC))
        engine.generate(self.messages(), model="my-model", tools=self.TOOLS)
        self.assertIn("tools", json.loads(seen[-1].content))

    def test_custom_endpoint_is_refused_at_request_time_when_dns_points_inside(self):
        sent = []
        for answers in (["10.0.0.5"], ["127.0.0.1"], ["100.64.0.9"], ["192.168.1.1"], ["169.254.169.254"], ["::1"]):
            engine = cloud_compat.make_compat_engine(
                "custom", "my-model", self.CUSTOM, transport=httpx.MockTransport(lambda r: sent.append(r) or httpx.Response(200)),
                resolver=resolver_for(*answers))
            with self.assertRaises(RuntimeError) as caught:
                engine.generate(self.messages(), model="my-model")
            self.assertIn("private or local", str(caught.exception))
            self.assertNotIn(KEY, str(caught.exception))
        self.assertEqual(sent, [])                           # not a single request left the transport

    def test_custom_endpoint_never_follows_a_redirect_and_caps_the_response(self):
        calls = []

        def redirect(request):
            calls.append(request)
            return httpx.Response(307, headers={"location": "https://10.0.0.1/x"})

        engine = cloud_compat.make_compat_engine("custom", "my-model", self.CUSTOM, transport=httpx.MockTransport(redirect),
                                                 resolver=resolver_for(PUBLIC))
        with self.assertRaises(RuntimeError):
            engine.generate(self.messages(), model="my-model")
        self.assertEqual(len(calls), 1)

        big = httpx.Response(200, content=b"x" * 5000)
        engine = cloud_compat.make_compat_engine("custom", "my-model", self.CUSTOM, transport=httpx.MockTransport(lambda r: big),
                                                 resolver=resolver_for(PUBLIC))
        with mock.patch.object(cloud_compat, "MAX_RESPONSE_BYTES", 1000):
            transport = cloud_compat.SafeTransport("llm.example.org", inner=httpx.MockTransport(lambda r: big),
                                                   resolver=resolver_for(PUBLIC), max_bytes=1000)
            with httpx.Client(transport=transport, base_url="https://llm.example.org") as client:
                with self.assertRaises(cloud_compat.ResponseTooLarge):
                    client.get("/v1/models")

    def test_transport_only_talks_to_the_saved_host_over_https(self):
        transport = cloud_compat.SafeTransport("llm.example.org", inner=httpx.MockTransport(lambda r: httpx.Response(200)),
                                               resolver=resolver_for(PUBLIC))
        for url in ("https://other.example.org/x", "http://llm.example.org/x", "https://127.0.0.1/x"):
            with httpx.Client(transport=transport) as client, self.assertRaises(EndpointRefused):
                client.get(url)

    def test_custom_model_must_be_the_saved_one(self):
        with self.assertRaises(RuntimeError):
            cloud_compat.make_compat_engine("custom", "another", self.CUSTOM, resolver=resolver_for(PUBLIC))
        with self.assertRaises(RuntimeError):
            cloud_compat.make_compat_engine("custom", "my-model", {}, resolver=resolver_for(PUBLIC))   # no endpoint saved


class ConsentGuardForEveryProviderTests(IsolatedState):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch("jarvis_core.secret_store.has_secret", lambda name: True),
                      mock.patch.object(secret_store, "get_secret", lambda name: KEY)):
            patch.start()
            self.addCleanup(patch.stop)

    def configure(self, provider_id, **more):
        settings = {"cloud_provider": provider_id, "cloud_brain": False, **more}
        if provider_id == "custom":
            settings["custom_endpoint"] = {"base_url": "https://llm.example.org/v1", "model": "m", "tools": True}
        state.save_settings(settings)
        return state.load_settings()

    def test_a_stored_key_alone_never_allows_a_cloud_request(self):
        for provider_id in COMPAT:
            settings = self.configure(provider_id)
            with self.assertRaises(models.CloudNotAllowed, msg=provider_id):
                models.ensure_cloud_allowed(settings, everything=False)
            self.assertFalse(runtime.cloud_ready(settings), provider_id)
            self.assertEqual(runtime.choose_brain("what is the capital of France", ["web", "system"], False, settings)[0],
                             "local", provider_id)

    def test_build_never_makes_a_cloud_engine_without_the_cloud_brain_on(self):
        for provider_id in COMPAT:
            self.configure(provider_id)
            with mock.patch.object(runtime, "make_cloud_engine", side_effect=AssertionError("cloud engine built")), \
                    mock.patch.object(runtime, "make_engine", lambda model, profile=None: mock.Mock()):
                agent, *_ = runtime.build("what is the capital of France", "qwen3.5:9b", "json")
            self.assertEqual(agent.jarvis_brain["brain"], "local", provider_id)

    def test_everything_needs_the_consent_and_it_is_for_one_provider(self):
        consent = {"since": "2026-12-03T10:00:00+05:30", "provider": "openrouter", "scope": "all"}
        settings = self.configure("openrouter", cloud_brain=True, cloud_scope="all", cloud_consent={})
        with self.assertRaises(models.CloudNotAllowed):
            models.ensure_cloud_allowed(settings, everything=True)
        settings = self.configure("openrouter", cloud_brain=True, cloud_scope="all", cloud_consent=consent)
        models.ensure_cloud_allowed(settings, everything=True)
        for other in COMPAT:
            if other == "openrouter":
                continue
            settings = self.configure(other, cloud_brain=True, cloud_scope="all", cloud_consent=consent)
            with self.assertRaises(models.CloudNotAllowed, msg=other):    # a switch never extends the consent
                models.ensure_cloud_allowed(settings, everything=True)
            self.assertFalse(runtime.cloud_for_all(settings), other)

    def test_groq_and_claude_keep_sharing_one_consent_but_added_providers_need_their_own(self):
        self.assertTrue(models.consent_covers("groq", "claude"))
        self.assertTrue(models.consent_covers("claude", "groq"))
        self.assertTrue(models.consent_covers("", "mistral"))        # recorded before providers were noted
        self.assertTrue(models.consent_covers("mistral", "mistral"))
        self.assertFalse(models.consent_covers("groq", "mistral"))
        self.assertFalse(models.consent_covers("mistral", "claude"))
        self.assertFalse(models.consent_covers("custom", "groq"))

    def test_privacy_guard_applies_to_the_new_providers(self):
        for provider_id in COMPAT:
            settings = self.configure(provider_id, cloud_brain=True, cloud_scope="safe")
            self.assertTrue(runtime.cloud_ready(settings), provider_id)
            for personal in ("what is my wifi password", "read my files", "show my contacts", "my messages today"):
                self.assertEqual(runtime.choose_brain(personal, ["web"], False, settings)[0], "local", personal)
            self.assertEqual(runtime.choose_brain("search the web for cheap flights", ["web"], True, settings)[0], "cloud")
            # a request about files (not cloud-safe groups) stays local
            self.assertEqual(runtime.choose_brain("list the folder", ["files"], True, settings)[0], "local")

    def test_build_offers_a_cloud_provider_only_the_safe_tools_and_a_chat_only_one_none(self):
        engines = []
        for provider_id, tools in (("mistral", True), ("custom", False)):
            self.configure(provider_id, cloud_brain=True, cloud_scope="safe")
            if provider_id == "custom":
                state.save_settings({"custom_endpoint": {"base_url": "https://llm.example.org/v1", "model": "m",
                                                         "tools": False}})
            fake = mock.Mock()
            with mock.patch.object(runtime, "make_cloud_engine", lambda model, provider=None: engines.append(provider) or fake):
                agent, engine, broker, groups = runtime.build("search the web for cheap flights", "qwen3.5:9b", "json")
            self.assertIs(engine, fake)
            self.assertEqual(agent.jarvis_brain["brain"], "cloud")
            self.assertEqual(agent.jarvis_brain["provider"], COMPAT[provider_id].label)
            self.assertTrue(set(broker.tools) <= runtime.CLOUD_SAFE_TOOLS, provider_id)
            self.assertEqual(bool(broker.tools), tools, provider_id)
        self.assertEqual(engines, ["mistral", "custom"])


if __name__ == "__main__":
    unittest.main()
