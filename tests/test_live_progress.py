"""Live progress across the observer, NDJSON stream, speech draft and call-page poll."""
import asyncio
import json
import threading
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import patch

from jarvis_core import chat_sessions
from jarvis_core.live_progress import progress_phrase
from jarvis_live.agent import ReplyDraft, parse_event, split_sentences
from jarvis_server import live_voice, voice
from tests.test_jarvis_live_server import request


class Phrases(unittest.TestCase):
    def test_common_tools_and_unknown_tool(self):
        cases = [
            ("open_app", {"name": "CHROME.EXE"}, "Opening Chrome."),
            ("open_website", {}, "Opening the website."),
            ("screen_elements", {}, "Looking at the screen."),
            ("screen_act", {"action": "click", "label": "Office"}, "Clicking."),  # labels are never spoken
            ("describe_screen", {}, "Looking at the screen."),
            ("list_windows", {}, "Checking the open windows."),
            ("press_shortcut", {}, "Using a keyboard shortcut."),
            ("type_text", {}, "Typing."),
            ("play_on_youtube", {}, "Opening YouTube."),
            ("search_files", {}, "Looking for files."),
            ("another_tool", {}, "Working on it."),
        ]
        for name, args, expected in cases:
            with self.subTest(name=name):
                self.assertEqual(progress_phrase(name, args), expected)

    def test_private_arguments_never_become_labels(self):
        private = "private-canary"
        args = dict.fromkeys(("text", "password", "contents", "query", "label", "app", "shortcut"), private)
        args.update(action="click", url=f"https://example.org/reset?token={private}")
        for name in ("open_app", "open_website", "screen_act", "type_text", "press_shortcut",
                     "play_on_youtube", "search_files", "read_file"):
            for details in (args, json.dumps(args), private, None):
                with self.subTest(name=name, format=type(details).__name__):
                    self.assertNotIn(private, progress_phrase(name, details))

    def test_progress_is_ready_to_speak_before_reset_or_done(self):
        draft = ReplyDraft()
        event = parse_event(b'{"type":"progress","text":"Looking at the screen."}\n')
        reset, piece = draft.apply(event)
        self.assertFalse(reset)
        sentences, tail = split_sentences(piece)
        self.assertEqual(sentences, ["Looking at the screen."])
        self.assertFalse(tail.strip())
        self.assertEqual(draft.text, "")
        self.assertEqual(draft.apply(("reset", "")), (True, ""))
        self.assertEqual(draft.apply(("text", "Chrome ")), (False, "Chrome "))
        draft.apply(event)
        self.assertEqual(draft.apply(("done", "Chrome is open.")), (False, "is open."))
        self.assertEqual(draft.text, "Chrome is open.")
        draft = ReplyDraft()
        draft.apply(event)
        self.assertEqual(draft.apply(("done", "Finished.")), (False, "Finished."))


class LiveProgress(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.srv = voice.srv
        self.enterContext(patch.dict(self.srv.LIVE, steps=deque(maxlen=40), pending=None, timing={}))
        self.enterContext(patch.object(voice, "_streams", {}))
        self.enterContext(patch.object(self.srv, "ensure_ollama"))
        self.enterContext(patch.object(self.srv.state, "paused", return_value=False))
        self.enterContext(patch.object(self.srv.state, "audit"))
        self.enterContext(patch.object(chat_sessions, "record"))  # not the owner's chats: never the real folder
        self.clock = self.enterContext(patch.object(self.srv, "time"))
        self.clock.monotonic.return_value = 100.0

    async def stream(self, key):
        def run(*args, observer, **kwargs):
            observer("allowed", "open_app", "allowed")
            observer("running", "open_app", {"name": "chrome"})
            observer("done", "open_app")
            self.clock.monotonic.return_value += 3.99
            observer("running", "type_text", {"text": "private-canary"})
            self.clock.monotonic.return_value += 0.02
            observer("running", "screen_elements")
            kwargs["cancel"].on_text("reset")
            kwargs["cancel"].on_text("text", "Ready.")
            return "Ready.", [], None

        with patch.object(self.srv.assistant, "run_request", side_effect=run):
            response = await voice.text_stream_for_caller(
                request(b'{"text":"do the task","spoken":true,"brain":"live"}', token="test"),
                session=key, stream_key=key)
            events = [json.loads(line) async for line in response.body_iterator]
        for _ in range(300):  # the server releases its turn lock just after it sends "done": wait, or the next turn sees "busy"
            if not self.srv._turn_lock.locked():
                break
            await asyncio.sleep(0.01)
        return events

    async def test_only_live_turns_speak_and_each_turn_has_its_own_limit(self):
        for key in ("live:room", "live:room", "session:typed", "device:phone"):
            with self.subTest(key=key):
                events = await self.stream(key)
                progress = [e["text"] for e in events if e["type"] == "progress"]
                expected = ["Opening Chrome.", "Looking at the screen."] if key.startswith("live:") else []
                self.assertEqual(progress, expected)
                self.assertEqual([e["type"] for e in events[-3:]], ["reset", "text", "done"])
                self.assertEqual(events[-1]["reply"], "Ready.")

    async def test_status_shape_scope_and_authorization(self):
        req = request(b"", token="test")
        who = SimpleNamespace(channel="phone", device="pixel")
        authorized = self.enterContext(patch.object(live_voice.web, "authorized", return_value=True))
        self.enterContext(patch.object(live_voice.web, "caller", return_value=who))
        grant = self.enterContext(patch.object(live_voice.permissions, "authorize", return_value=None))
        token = SimpleNamespace(live_owner=("phone", "pixel"), live_steps=deque(maxlen=4),
                                cancelled=False, next_progress=float("inf"))
        voice._streams["live:first"] = token
        self.srv.LIVE["pending"] = {"id": "a", "summary": "Approve action", "event": threading.Event()}
        self.srv.record_step("request", "", "private command")
        for _ in range(5):
            self.srv.record_step("running", "type_text", {"text": "private text"}, live_request=token)
        self.srv.record_step("failed", "type_text", "private failure", live_request=token)
        self.srv.record_step("done", "unrelated background task")

        response = await live_voice.pending(req)
        approval = {"id": "a", "summary": "Approve action"}
        self.assertEqual(json.loads(response.body), {
            "pending": approval, "busy": True,
            "steps": [{"tool": "type_text", "summary": "Typing."}] * 4,
        })
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        grant.assert_called_with("live.session", {}, who, quiet=True)
        who.device = "tablet"
        idle = {"pending": approval, "busy": False, "steps": []}
        self.assertEqual(json.loads((await live_voice.pending(req)).body), idle)
        who.device = "pixel"
        del voice._streams["live:first"]
        self.assertEqual(json.loads((await live_voice.pending(req)).body), idle)

        for signed_in, channel, device, refusal in [
            (False, "phone", "pixel", None), (True, "web", "", None),
            (True, "phone", "", None), (True, "phone", "pixel", ("Revoked", 403)),
        ]:
            with self.subTest(channel=channel, device=device, signed_in=signed_in):
                authorized.return_value = signed_in
                who.channel, who.device = channel, device
                grant.return_value = refusal
                denied = await live_voice.pending(req)
                self.assertEqual(denied.status_code, 401)  # web.denied()
                self.assertNotIn("steps", json.loads(denied.body))
