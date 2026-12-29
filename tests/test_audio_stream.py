"""PC sound preview. Synthetic stereo PCM and an in-process WebSocket, no hardware or network."""
import asyncio
from io import BytesIO
from pathlib import Path
import threading
import unittest
from unittest.mock import patch

import av
import numpy as np

from starlette.requests import Request

from jarvis_core import audio_stream as wire
from jarvis_core import audio_worker as worker
from jarvis_core.permissions import Caller
from jarvis_server import audio


class FakeCapture:
    def __init__(self):
        self.position = 0

    def read(self, samples=240):
        t = np.arange(self.position, self.position + samples)
        self.position += len(t)
        wave = (12000 * np.sin(t * 2 * np.pi * 440 / wire.RATE)).astype(np.int16)
        return np.column_stack((wave, -wave)), False


class EncodingTests(unittest.TestCase):
    def check_encoder(self, encoder):
        hello = encoder.header()
        codec = "opus" if hello["codec"] == "opus" else "aac"
        reader = av.CodecContext.create(codec, "r")
        if hello["description"]:
            reader.extradata = bytes.fromhex(hello["description"])
        capture = FakeCapture()
        decoded = []
        for _ in range(40):
            pcm, _ = capture.read()
            for packet in encoder.packets(pcm):
                decoded.extend(reader.decode(av.Packet(packet)))
        self.assertGreater(len(decoded), 4)
        for frame in decoded:
            self.assertEqual(frame.sample_rate, 48000)
            self.assertEqual(len(frame.layout.channels), 2)
            self.assertEqual(frame.samples, hello["samples"])
        self.assertEqual(encoder.pts + len(encoder.pending), capture.position)

    def test_installed_encoder(self):
        self.check_encoder(worker.Encoder())

    def test_missing_opus_uses_raw_aac_lc_with_decoder_description(self):
        create = av.CodecContext.create

        class CodecFactory:
            @staticmethod
            def create(name, mode):
                if name == "libopus":
                    raise ValueError("Unavailable")
                return create(name, mode)

        with patch.object(av, "CodecContext", CodecFactory):
            encoder = worker.Encoder()
        self.assertEqual(encoder.header()["codec"], "mp4a.40.2")
        self.assertEqual(encoder.samples, 1024)
        self.check_encoder(encoder)

    def test_worker_keeps_only_a_short_backlog_without_credit(self):
        wanted, stopped = threading.Event(), threading.Event()
        encoder = worker.Encoder()
        out = BytesIO()

        class Blocks(FakeCapture):
            def read(self):
                if self.position >= 30 * encoder.samples:
                    wanted.set()
                    stopped.set()
                return super().read(encoder.samples)

        worker.serve(Blocks(), encoder, wanted, stopped, out)
        out.seek(0)
        self.assertIn(b'"codec"', wire.read_record(out))
        packet = wire.read_record(out)
        first = wire.SEQ.unpack_from(packet)[0]
        self.assertGreater(first, 0)                                    # old sound is dropped
        self.assertLessEqual(encoder.pts // encoder.samples - first, worker.BACKLOG + 2)
        self.assertGreater(len(packet), wire.SEQ.size)
        self.assertEqual(out.read(), b"")

    def test_invalid_worker_lengths(self):
        with self.assertRaises(ValueError):
            wire.read_record(BytesIO(wire.LENGTH.pack(wire.MAX_RECORD + 1)))
        with self.assertRaises(EOFError):
            wire.read_record(BytesIO(wire.LENGTH.pack(4) + b"x"))

    def test_switch_in_phone_and_pc(self):
        page = (Path(__file__).resolve().parents[1] / "voice_call.html").read_text(encoding="utf-8")
        card = page.split('id="contCard"', 1)[1].split("</section>", 1)[0]
        self.assertIn('id="pcSoundSwitch"', card)
        self.assertIn('aria-checked="false">PC sound</button>', card)


class FakeSession:
    def __init__(self):
        self.encoder = worker.Encoder()
        self.source = FakeCapture()
        self.seq = 0
        self.closed = False

    def hello(self):
        return self.encoder.header()

    def next(self):
        while True:
            pcm, _ = self.source.read()
            packets = list(self.encoder.packets(pcm))
            if packets:
                data = wire.SEQ.pack(self.seq) + packets[0]
                self.seq += 1
                return data

    def close(self):
        self.closed = True


class Socket:
    def __init__(self):
        self.incoming = asyncio.Queue()
        self.frames = asyncio.Queue()
        self.code = None

    async def accept(self):
        pass

    async def close(self, code, reason=""):
        self.code = code

    async def send_json(self, config):
        self.config = config
        self.text("ready")

    async def send_bytes(self, packet):
        self.frames.put_nowait(packet)

    async def receive(self):
        return await self.incoming.get()

    def text(self, message):
        self.incoming.put_nowait({"type": "websocket.receive", "text": message})


class SocketTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ws = Socket()
        self.who = self.enterContext(patch.object(audio.web, "caller", return_value=Caller("phone", "paired")))
        self.auth = self.enterContext(patch.object(audio.web, "authorized", return_value=True))
        self.grant = self.enterContext(patch.object(audio.app_devices, "allowed", return_value=True))
        self.settings = {"connect_pc_audio": True}
        self.enterContext(patch.object(audio.state, "load_settings", return_value=self.settings))
        self.enterContext(patch.object(audio.state, "paused", return_value=False))
        self.enterContext(patch.object(audio.srv, "pc_locked", return_value=False))
        self.enterContext(patch.object(audio.sessions, "delegate", return_value=False))
        self.audit = self.enterContext(patch.object(audio.state, "audit"))
        self.start = self.enterContext(patch.object(wire, "AudioSession", side_effect=FakeSession))

    async def test_requires_authentication_pairing_grant_and_pc_opt_in(self):
        self.auth.return_value = False
        await audio.pc_audio(self.ws)
        self.assertEqual(self.ws.code, 4401)
        self.auth.return_value = True
        self.who.return_value = Caller()
        await audio.pc_audio(self.ws)
        self.assertEqual(self.ws.code, 4403)
        self.who.return_value = Caller("phone", "paired")
        self.grant.return_value = False
        await audio.pc_audio(self.ws)
        self.assertEqual(self.ws.code, 4403)
        self.grant.return_value = True
        self.settings.clear()
        await audio.pc_audio(self.ws)
        self.assertEqual(self.ws.code, 4403)
        self.start.assert_not_called()

    async def test_pc_opt_in_requires_local_caller(self):
        def request():
            async def receive():
                return {"type": "http.request", "body": b'{"enabled":true}'}
            return Request({"type": "http", "method": "POST",
                            "headers": [(b"content-type", b"application/json")]}, receive)

        with patch.object(audio.state, "save_settings") as save:
            response = await audio.audio_settings(request())
            self.assertEqual(response.status_code, 403)
            save.assert_not_called()
            self.who.return_value = Caller("desktop", "", True)
            response = await audio.audio_settings(request())
            self.assertEqual(response.status_code, 200)
            save.assert_called_once_with({"connect_pc_audio": True})

    async def test_credit_window_and_revocation_while_phone_is_stalled(self):
        session = FakeSession()
        self.start.side_effect = None
        self.start.return_value = session
        task = asyncio.create_task(audio.pc_audio(self.ws))
        try:
            packets = [await asyncio.wait_for(self.ws.frames.get(), 2) for _ in range(wire.WINDOW)]
            self.assertEqual(self.ws.config, session.hello())
            self.assertEqual([wire.SEQ.unpack_from(p)[0] for p in packets], list(range(wire.WINDOW)))
            with self.assertRaises(TimeoutError):
                await asyncio.wait_for(self.ws.frames.get(), 0.05)
            self.ws.text("ack 0")
            packet = await asyncio.wait_for(self.ws.frames.get(), 1)
            self.assertEqual(wire.SEQ.unpack_from(packet)[0], wire.WINDOW)
            self.grant.return_value = False
            await asyncio.wait_for(task, 2)
            self.assertEqual(self.ws.code, 4403)
            self.assertTrue(session.closed)
            self.assertTrue(any(c.args[:2] == ("connect_audio", "end") for c in self.audit.call_args_list))
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
