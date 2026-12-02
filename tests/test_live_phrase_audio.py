"""Jarvis Live keeps its fixed phrases as ready audio, and per-second re-checks don't flood the audit (emulator call,
2026-12-01: the greeting took 7.0 s to synthesize after an idle hour; the call page wrote an audit entry a second)."""
import asyncio
import json
import unittest
from unittest.mock import Mock, patch

from jarvis_core import live_progress, livekit_server as lk, permissions, runtime
from jarvis_live import agent
from jarvis_server import live_voice as live
from tests.test_jarvis_live_server import request


class PhraseAudioTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.config = lk.Config("100.64.1.2", "key", "secret", "agent-token")
        self.enterContext(patch.object(live.state, "audit"))
        self.enterContext(patch.object(live.state, "paused", return_value=False))
        self.enterContext(patch.object(lk, "enabled", return_value=True))
        self.enterContext(patch.object(lk.supervisor, "snapshot", return_value=self.config))
        entry = self.enterContext(patch.object(live.web.srv._sessions, "entry"))
        entry.side_effect = lambda t: {"exp": 10**12, "device": "desktop"} if t == "desktop-token" else None
        self.enterContext(patch.dict(live._phrase_audio, clear=True))
        self.synth = self.enterContext(patch.object(live, "_pcm", side_effect=lambda s, lang, e: iter([bytes(3840)])))

    async def speak(self, text, lang="en"):
        req = request(json.dumps({"text": text, "lang": lang}).encode())
        response = await live.tts(req)
        self.assertEqual(response.status_code, 200)
        sent = []

        async def send(event):
            if event["type"] == "http.response.body" and event.get("body"):
                sent.append(event["body"])

        async def receive():
            await asyncio.Future()

        await response(req.scope, receive, send)
        return b"".join(sent)

    def test_every_greeting_ack_and_progress_phrase_is_kept(self):
        keys = live._fixed_phrases()
        texts = [(agent.greeting("en", hour), "en") for hour in range(24)] + [(agent.greeting("ta", 9), "ta")]
        texts += [(text, lang) for lang, text in runtime.LIVE_ACK.items()]
        texts += [(text, "en") for text in live_progress.phrases()]
        for text, lang in texts:
            for sentence in live._split(live.speech.clean_for_speech(text, lang)):
                self.assertIn((sentence, lang), keys, text)
        self.assertIn("Opening Chrome.", live_progress.phrases())

    async def test_a_fixed_phrase_is_synthesized_once_then_served_from_memory(self):
        greeting = agent.greeting("en", 20)
        first = await self.speak(greeting)
        self.assertEqual(self.synth.call_count, 2)  # two sentences
        again = await self.speak(greeting)
        self.assertEqual(self.synth.call_count, 2)
        self.assertEqual(first, again)
        self.assertEqual(len(first), 2 * 3840)

    async def test_ordinary_replies_are_never_kept(self):
        await self.speak("It's 4:59 PM.")
        await self.speak("It's 4:59 PM.")
        self.assertEqual(self.synth.call_count, 2)
        self.assertEqual(live._phrase_audio, {})

    def test_warm_up_prefills_english_only_and_is_registered(self):
        self.assertIn(live._prefill_phrases, lk.warm_hooks)
        live._prefill_phrases()
        langs = {lang for _, lang in live._phrase_audio}
        self.assertEqual(langs, {"en"})  # Tamil's voice is never loaded just for this
        self.assertEqual({k for k in live._fixed_phrases() if k[1] == "en"}, set(live._phrase_audio))
        calls = self.synth.call_count
        live._prefill_phrases()
        self.assertEqual(self.synth.call_count, calls)


class QuietRecheckTests(unittest.TestCase):
    def test_quiet_skips_the_allowed_entry_but_never_a_refusal(self):
        who = permissions.Caller("phone", "pixel", False)
        with patch.object(permissions.state, "audit") as audit, \
                patch.object(permissions.state, "paused", return_value=False), \
                patch.object(permissions, "_granted", return_value=True):
            self.assertIsNone(permissions.authorize("live.session", {}, who, quiet=True))
            audit.assert_not_called()
            self.assertIsNone(permissions.authorize("live.session", {}, who))
            audit.assert_called_once()
        with patch.object(permissions.state, "audit") as audit, \
                patch.object(permissions, "_granted", return_value=False):
            self.assertIsNotNone(permissions.authorize("live.session", {}, who, quiet=True))
            self.assertEqual(audit.call_args.args[1], "refused")

    def test_the_call_page_poll_and_speech_checks_are_quiet(self):
        import inspect

        self.assertIn("quiet=True", inspect.getsource(live.pending))
        self.assertIn("quiet=True", inspect.getsource(live.tts))
        self.assertIn("quiet=True", inspect.getsource(live.stt))
        self.assertNotIn("quiet=True", inspect.getsource(live.chat))  # each spoken turn is still audited


if __name__ == "__main__":
    unittest.main()
