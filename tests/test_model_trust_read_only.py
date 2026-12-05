import unittest

from jarvis_core import community_catalog, model_trust
from jarvis_core.broker import Broker
from jarvis_core.tooling import Assessment, ToolDef
from tests.test_core import IsolatedState

COMMUNITY = community_catalog.models()[0]["ollama_tag"]
DIGEST = "d" * 12


class ReadOnlyGrant(IsolatedState):
    def grant(self, **kw):
        args = dict(confirmed_by_user=True, acknowledged_failures=True)
        args.update(kw)
        return model_trust.grant_read_only(COMMUNITY, DIGEST, **args)

    def test_needs_confirmation_and_acknowledgement(self):
        for kw in ({"confirmed_by_user": False}, {"confirmed_by_user": "yes"}, {"acknowledged_failures": False},
                   {"acknowledged_failures": None}):
            with self.assertRaises(model_trust.TrustError):
                self.grant(**kw)
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)

    def test_refused_for_official_llamacpp_and_unidentified(self):
        for tag, digest in (("qwen3.5:9b", DIGEST), (model_trust.LLAMACPP_PREFIX + "x", DIGEST), (COMMUNITY, None)):
            with self.assertRaises(model_trust.TrustError):
                model_trust.grant_read_only(tag, digest, confirmed_by_user=True, acknowledged_failures=True)

    def test_level_is_read_only_not_full_tools_and_tied_to_the_digest(self):
        self.grant()
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.READ_ONLY)
        self.assertFalse(model_trust.tools_allowed(COMMUNITY, DIGEST))
        self.assertEqual(model_trust.level(COMMUNITY, "e" * 12), model_trust.CHAT_ONLY)
        self.assertTrue(model_trust.revoke(COMMUNITY))
        self.assertEqual(model_trust.level(COMMUNITY, DIGEST), model_trust.CHAT_ONLY)

    def test_allow_list_is_only_static_read_tools_without_content_readers(self):
        from jarvis_core import runtime, taint
        tools = {t.name: t for t in runtime.all_tools(lambda *a, **k: None)}
        for name in model_trust.READ_ONLY_TOOLS:
            self.assertEqual(tools[name].risk, "read", name)
            self.assertFalse(taint.is_untrusted(name), name)
        for name in ("list_memories", "memory_search", "read_document", "read_window", "web_search", "search_files", "browser_tabs"):
            self.assertNotIn(name, model_trust.READ_ONLY_TOOLS)

    def test_broker_asks_for_every_call_when_always_confirm(self):
        tool = ToolDef("peek", "x", lambda: "ok", risk="read")
        asked = []
        broker = Broker([tool], "dashboard", confirmer=lambda summary: asked.append(summary) or False, mode="standard", grants=[])
        broker.always_confirm = True
        self.assertFalse(broker.decide("peek", {})[0])
        self.assertEqual(len(asked), 1)
        plain = Broker([tool], "dashboard", confirmer=lambda s: asked.append(s) or False, mode="standard", grants=[])
        self.assertTrue(plain.decide("peek", {})[0])
        self.assertEqual(len(asked), 1)


if __name__ == "__main__":
    unittest.main()
