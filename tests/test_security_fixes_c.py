"""Fixes for the batch C security review (2026-11-29): Connect tools after untrusted content, the audit log, the
confirmation length, Pause and queued phone actions, Deep on /api/v1/chat, per-caller stream keys, Ollama shapes."""
import json
import sys
import unittest
from unittest import mock

from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

from jarvis_core import broker, colibri_engine, device_commands, state, taint, tools_connect
from jarvis_server import voice
from tests.test_core import IsolatedState


class ConnectAfterUntrustedTests(IsolatedState):
    WEB = {"read_webpage"}

    def test_each_connect_action_needs_the_owners_ok_after_untrusted_content(self):
        for name, args in (("connect_send_text", {"device": "p1", "text": "hello"}),
                           ("connect_send_link", {"device": "p1", "url": "https://example.com/x"}),
                           ("connect_ring", {"device": "p1", "action": "start"}),
                           ("connect_media", {"device": "p1", "action": "next"})):
            with self.subTest(name):
                why = taint.needs_approval(name, args, "summarise this page", self.WEB)
                self.assertIn("untrusted content", why)
                self.assertIn("p1", why)
                self.assertIsNone(taint.needs_approval(name, args, "summarise this page", set()))

    def test_a_link_copied_unchanged_from_the_page_still_asks(self):
        url = "https://example.com/x"
        self.assertIsNotNone(taint.needs_approval("connect_send_link", {"device": "p1", "url": url}, "read it",
                                                  self.WEB, seen_urls={url}))

    def test_without_naming_the_device_the_owner_is_asked(self):
        # Round E: after untrusted content only the exact text AND the named device skip the prompt
        # (tests/test_taint_connect_exact.py covers the exemption itself).
        self.assertIsNotNone(taint.needs_approval("connect_send_text", {"device": "p1", "text": "on my way"},
                                                  "send 'on my way' to my phone", self.WEB))


class AuditAndDialogTests(IsolatedState):
    def test_a_sent_link_is_audited_by_host_only(self):
        args = {"device": "p1", "url": "https://example.com/reset?token=abc123"}
        self.assertEqual(broker.audit_args("connect_send_link", args), {"device": "p1", "url": "example.com"})
        self.assertEqual(args["url"], "https://example.com/reset?token=abc123")  # the call itself is unchanged
        self.assertEqual(broker.audit_args("open_website", {"url": "https://a.b/c"}), {"url": "https://a.b/c"})

    @unittest.skipUnless(sys.platform == "win32", "checks the Windows message box; off Windows the confirmation box answers No")
    def test_text_longer_than_the_confirmation_shows_is_refused(self):
        with mock.patch("ctypes.windll") as windll:
            self.assertFalse(broker.dialog_confirm("x" * broker.DIALOG_MAX))
            windll.user32.MessageBoxW.assert_not_called()

    def test_the_longest_text_fits_the_confirmation_in_full(self):
        tool = next(t for t in tools_connect.TOOLS if t.name == "connect_send_text")
        summary = tool.assess({"device": "phone-id-of-64-characters".ljust(64, "x"),
                               "text": "y" * tools_connect.TEXT_MAX}).summary
        why = "\n\nAsked because: " + "z" * 400
        self.assertLess(len(f"{summary}{why}\n\nAllow Jarvis to do this?"), broker.DIALOG_MAX)


class PausedPhoneCommandTests(IsolatedState):
    def setUp(self):
        super().setUp()
        device_commands.clear()
        self.addCleanup(device_commands.clear)
        patcher = mock.patch("jarvis_core.app_devices.allowed", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_while_paused_only_stopping_commands_are_delivered_and_the_rest_are_dropped(self):
        with mock.patch("jarvis_core.app_devices.wake"):
            for kind in ("ring", "text", "media", "ring_stop"):
                device_commands.queue("p1", kind)
        with mock.patch.object(state, "paused", return_value=True):
            self.assertEqual([item["type"] for item in device_commands.take("p1")], ["ring_stop"])
        self.assertEqual(device_commands.take("p1"), [])  # nothing goes off after Resume


class ChatRouteTests(IsolatedState):
    def setUp(self):
        super().setUp()
        for name, value in (("authorized", True), ("capability_refused", None)):
            patcher = mock.patch.object(voice.web, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        app = Starlette(routes=[Route("/api/v1/chat", voice.text, methods=["POST"])],
                       exception_handlers={voice.web.BodyError: voice.web.body_error_response})  # as build_app registers
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def test_deep_on_the_plain_chat_route_never_falls_back_to_ordinary_routing(self):
        with mock.patch.object(voice, "_deep_running", return_value=False), \
                mock.patch.object(voice.srv, "run_turn") as turn:
            response = self.client.post("/api/v1/chat", json={"text": "Think hard", "brain": "deep"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], voice._DEEP_UNAVAILABLE)
        turn.assert_not_called()

    def test_deep_on_the_plain_chat_route_uses_the_deep_brain(self):
        with mock.patch.object(voice, "_deep_running", return_value=True), \
                mock.patch.object(voice.srv, "ensure_ollama") as ollama, \
                mock.patch.object(voice.srv, "run_turn", return_value=("Done.", [], None, False)) as turn, \
                mock.patch.object(voice.web, "session_token", return_value="s"):
            response = self.client.post("/api/v1/chat", json={"text": "Think hard", "brain": "deep"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(turn.call_args.kwargs["deep"])
        ollama.assert_not_called()

    def test_a_non_object_body_is_refused(self):
        response = self.client.post("/api/v1/chat", content=json.dumps(["text"]))
        self.assertEqual(response.status_code, 400)


class StreamKeyTests(IsolatedState):
    def test_two_paired_devices_and_a_browser_never_share_a_stop_key(self):
        def request(device="", cookie=""):
            return mock.Mock(headers={"x-jarvis-device": device} if device else {})

        with mock.patch.object(voice.web, "request_device", side_effect=lambda r: {"k1": "id1", "k2": "id2"}[
                r.headers["x-jarvis-device"]]), \
                mock.patch.object(voice.web, "session_token", return_value=""):
            keys = {voice._stream_key(request("k1")), voice._stream_key(request("k2")), voice._stream_key(request())}
        self.assertEqual(len(keys), 3)


class OllamaShapeTests(IsolatedState):
    def test_bad_rows_in_the_model_list_are_skipped_not_a_crash(self):
        from jarvis_core import models, tools_misc
        from jarvis_server import model_manager

        name = models.MODELS[0]
        rows = [{"name": name, "size": None}, "junk", {"name": name, "size": "big"}, {"name": name, "size": 10}]
        with mock.patch.object(tools_misc, "_ollama", return_value={"models": rows}):
            self.assertEqual(model_manager._installed(), {name})
        with mock.patch.object(tools_misc, "_ollama", return_value={"models": {"a": 1}}):
            with self.assertRaises(ValueError):
                model_manager._installed()

    def test_a_warm_up_reply_that_isnt_an_object_is_a_502(self):
        from jarvis_core import models
        from jarvis_server import model_manager

        name = models.MODELS[0]
        client = mock.MagicMock()
        client.__enter__.return_value.post.return_value.json.return_value = ["not", "an", "object"]
        with mock.patch.object(model_manager, "_installed", return_value={name}), \
                mock.patch.object(model_manager.httpx, "Client", return_value=client):
            self.assertEqual(model_manager._apply("load", name).status_code, 502)


if __name__ == "__main__":
    import unittest

    unittest.main()
