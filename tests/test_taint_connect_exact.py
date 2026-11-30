"""Regression tests for Connect recipient binding, approval audit redaction and streaming spoken style."""
import json
from unittest import mock

from starlette.applications import Starlette
from starlette.routing import Route
from starlette.testclient import TestClient

from jarvis_core import app_devices, broker, state, taint, tools_connect
from jarvis_server import voice
from tests.test_core import IsolatedState


class ConnectExactTests(IsolatedState):
    def setUp(self):
        super().setUp()
        self.phones = [
            {"id": "abcdef012345", "name": "Work Pixel", "type": "phone"},
            {"id": "123456abcdef", "name": "Home Pixel", "type": "phone"},
        ]
        registry = mock.patch.object(app_devices, "devices", return_value=self.phones)
        registry.start()
        self.addCleanup(registry.stop)

    def gate(self, tool, request, **args):
        return taint.needs_approval(tool, args, request, {"read_webpage"})

    def test_text_needs_the_complete_literal_and_its_recipient(self):
        request = "Send 'On my way' to Work Pixel"
        args = {"device": "abcdef012345", "text": "On my way"}
        self.assertIsNone(self.gate("connect_send_text", request, **args))
        self.assertIsNone(self.gate("connect_send_text", "Send abcdef012345: On my way", **args))
        for text in ("on my way", "On my", "my way", " On my way", "On  my way", ""):
            with self.subTest(text=text):
                self.assertIsNotNone(self.gate("connect_send_text", request, **{**args, "text": text}))
        for request in ("Send 'On my way' to Home Pixel", "Send 'On my way' to my phone",
                        "Send 'On my way' to Work Pixel XL", "Send 'On my way' to abcdef0123450"):
            with self.subTest(request=request):
                self.assertIsNotNone(self.gate("connect_send_text", request, **args))

    def test_duplicate_display_names_require_an_id(self):
        self.phones[1]["name"] = "Work Pixel"
        args = {"device": "abcdef012345", "text": "hello"}
        self.assertIsNotNone(self.gate("connect_send_text", "Send hello to Work Pixel", **args))
        self.assertIsNone(self.gate("connect_send_text", "Send hello to abcdef012345", **args))

    def test_link_matches_the_whole_url(self):
        url = "https://example.com/Reset?key=AbC#Top"
        request = f"Send {url} to Work Pixel"
        self.assertIsNone(self.gate("connect_send_link", request, device="abcdef012345", url=url))
        for other in ("https://example.com/other", url.replace("Reset", "reset"), url.replace("AbC", "abc"),
                      url.split("?")[0], url[:-1], url + "x"):
            with self.subTest(url=other):
                self.assertIsNotNone(self.gate("connect_send_link", request, device="abcdef012345", url=other))
        self.assertIsNotNone(self.gate("connect_send_link", request, device="123456abcdef", url=url))

    def test_explicit_ring_and_media_still_ask(self):
        for tool, action in (("connect_ring", "start"), ("connect_media", "next")):
            with self.subTest(tool=tool):
                self.assertIsNotNone(self.gate(tool, f"Send {action} to Work Pixel", device="abcdef012345", action=action))


class ApprovalAuditTests(IsolatedState):
    def test_unattended_denial_keeps_payloads_out_of_the_audit(self):
        guard = broker.Broker(tools_connect.TOOLS, "unattended")
        guard.note_result("read_webpage", "Page content.")
        guard.request_text = "Summarize this page."
        secret = "private-value"
        cases = (
            ("connect_send_link", {"device": "p1", "url": f"https://example.com/{secret}?key={secret}"},
             {"url": "example.com"}),
            ("connect_send_text", {"device": "p1", "text": secret}, {}),
        )
        for tool, args, logged in cases:
            with self.subTest(tool=tool), mock.patch.object(state, "audit") as audit:
                self.assertFalse(guard.before_tool_call(tool, args))
                approval, = [call.args for call in audit.call_args_list if call.args[0] == "approval"]
                self.assertEqual(approval[1], "denied")
                self.assertEqual(approval[2]["args"], logged)
                self.assertEqual(approval[2]["reason"], "untrusted_content_unattended")
                self.assertNotIn(secret, repr(audit.call_args_list))


class StreamingStyleTests(IsolatedState):
    def test_spoken_is_an_explicit_boolean_independent_of_audio(self):
        app = Starlette(routes=[Route("/api/v1/chat/stream", voice.text_stream, methods=["POST"])])
        with (
            TestClient(app) as client,
            mock.patch.object(voice.web, "authorized", return_value=True),
            mock.patch.object(voice.web, "capability_refused", return_value=None),
            mock.patch.object(voice.web, "session_token", return_value="session"),
            mock.patch.object(voice.srv, "ensure_ollama"),
            mock.patch.object(voice.srv, "run_turn", return_value=("Done.", [], None, False)) as turn,
        ):
            for flags, expected in (({"spoken": True, "speak": False}, True),
                                    ({"spoken": "true", "speak": True}, False), ({}, False)):
                with self.subTest(flags=flags):
                    response = client.post("/api/v1/chat/stream", json={"text": "Hello", **flags})
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(json.loads(response.text)["type"], "done")
                    self.assertIs(turn.call_args.kwargs["spoken"], expected)
                    self.assertIs(turn.call_args.kwargs["speak"], flags.get("speak") is True)
