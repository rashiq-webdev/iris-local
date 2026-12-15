"""Exercise the Live TTS response at the ASGI body boundary with a delayed Kokoro batch."""
import asyncio
import importlib.util
import json
import threading
import unittest
from unittest.mock import AsyncMock, patch

import numpy
from starlette.requests import Request

from jarvis_core import speech
from jarvis_server import live_voice as live


def request(data):
    scope = {"type": "http", "method": "POST", "headers": [],
             "asgi": {"version": "3.0", "spec_version": "2.4"}}
    event = {"type": "http.request", "body": json.dumps(data).encode(), "more_body": False}
    return Request(scope, AsyncMock(return_value=event))


@unittest.skipUnless(importlib.util.find_spec("kokoro_onnx"), "optional package kokoro_onnx (local speech) is not installed")
class StreamingSpeech(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(live, "_access", new=AsyncMock(return_value=(("agent", "room"), None, None))))
        self.enterContext(patch.object(live, "_unavailable", return_value=None))
        self.enterContext(patch.object(live.web, "authorized", return_value=False))
        self.enterContext(patch.object(live.gpu, "touch"))
        self.audit = self.enterContext(patch.object(live.state, "audit"))
        self.model = self.enterContext(patch.object(speech, "_kokoro")).return_value
        self.model.tokenizer.phonemize.side_effect = lambda text, lang: text

    async def stream(self, *, cancel):
        second_started = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()
        batches = []
        sent = []

        def render(phonemes, voice, speed, trim, pause):
            batches.append(phonemes)
            if len(batches) == 2:
                loop.call_soon_threadsafe(second_started.set)
                if not release.wait(5):
                    raise TimeoutError("Test did not release the second batch")
            value = 0.5 if len(batches) == 1 else -0.5
            return numpy.full(480, value, dtype="float32"), None

        async def send(event):
            if event["type"] == "http.response.body" and event.get("body"):
                sent.append(event["body"])

        async def receive():
            await asyncio.Future()

        self.model._create_batch.side_effect = render
        text = "A little sunlight falls across the quiet garden " * 3 + "today."
        speech_id = "streamtest01"
        req = request({"text": text, "speech_id": speech_id})
        response = await live.tts(req)
        self.assertEqual(response.headers["x-jarvis-tts-id"], speech_id)
        active = asyncio.create_task(response(req.scope, receive, send))
        try:
            await asyncio.wait_for(second_started.wait(), 5)
            positive = numpy.full(480, 16383, dtype="<i2").tobytes()
            self.assertEqual(sent, [positive])
            if cancel:
                reply = await live.cancel(request({"speech_id": speech_id}))
                self.assertTrue(json.loads(reply.body)["stopped"])
        finally:
            release.set()
            await asyncio.wait_for(active, 5)

        if cancel:
            self.assertEqual(len(batches), 2)
            self.assertEqual(sent, [positive])
        else:
            self.assertEqual(" ".join(batches), text)
            negative = numpy.full(480, -16383, dtype="<i2").tobytes()
            self.assertEqual(sent, [positive] + [negative] * (len(batches) - 1))
        self.assertNotIn(speech_id, live._streams)
        details = self.audit.call_args.args[2]
        self.assertEqual(details["bytes"], sum(map(len, sent)))
        self.assertLessEqual(0, details["tts_first_byte_ms"])
        self.assertLessEqual(details["tts_first_byte_ms"], details["ms"])

    async def test_first_pcm_arrives_while_same_sentence_is_still_being_synthesized(self):
        await self.stream(cancel=False)

    async def test_cancel_during_inference_discards_batch_and_stops_further_inference(self):
        await self.stream(cancel=True)
