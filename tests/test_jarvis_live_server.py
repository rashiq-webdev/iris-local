"""Jarvis Live tests using in-memory requests, model doubles and a fake LiveKit child."""
import base64
import hashlib
import hmac
import io
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import numpy
from starlette.requests import Request

from jarvis_core import livekit_server as lk, livekit_tokens as jwt, permissions, speech, voiceprint
from jarvis_server import live_voice as live


def parts(token):
    return [base64.urlsafe_b64decode(s + "=" * (-len(s) % 4)) for s in token.split(".")]


class Tokens(unittest.TestCase):
    def test_claims_signature_and_bounds(self):
        with patch.object(jwt.time, "time", return_value=1000):
            token = jwt.room_token("test-key", "test-secret", "room-a", "caller-a", "Desktop")
        header, claims, signature = parts(token)
        self.assertEqual(json.loads(header), {"typ": "JWT", "alg": "HS256"})
        self.assertEqual(json.loads(claims), {"iss": "test-key", "sub": "caller-a", "name": "Desktop",
                                              "nbf": 1000, "exp": 1600,
                                              "video": {"room": "room-a", "roomJoin": True, "canPublish": True,
                                                        "canSubscribe": True, "canPublishData": False}})
        message = token.rsplit(".", 1)[0].encode("ascii")
        self.assertEqual(signature, hmac.new(b"test-secret", message, hashlib.sha256).digest())
        for ttl in (0, -1, 3601, True, 1.5):
            with self.subTest(ttl=ttl), self.assertRaises(ValueError):
                jwt.room_token("k", "s", "room", "id", "name", ttl=ttl)
        self.assertTrue(jwt.room_token("k", "s", "room", "id", "name", ttl=3600))


class Lifecycle(unittest.TestCase):
    def test_prepare_preserves_credentials_and_sets_private_files(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(lk, "_owner_sid", return_value="S-1-5-21-1"), \
                patch.object(lk, "_run") as run, patch.object(lk, "node_ip", return_value="100.64.1.2"), \
                patch.object(lk, "live_address", return_value=""):  # never the real settings
            folder = Path(tmp)
            first = lk.prepare(folder)
            self.assertEqual(lk.prepare(folder), first)
            config = (folder / "livekit.yaml").read_text(encoding="utf-8")
            self.assertIn("node_ip: 100.64.1.2", config)
            self.assertIn("127.0.0.1", config)
            self.assertEqual((folder / "agent-token").read_text().strip(), first.agent)
            self.assertNotEqual(first.agent, first.secret)
            if sys.platform == "win32":
                grants = [c.args[0] for c in run.call_args_list if "/grant:r" in c.args[0]]
                self.assertEqual(len(grants), 4)
                self.assertTrue(all("/inheritance:r" in cmd and cmd[-1] == "*S-1-5-21-1:F" for cmd in grants))
            else:  # Linux: owner-only file mode instead of an ACL, and no icacls call
                self.assertEqual([c for c in run.call_args_list if "/grant:r" in c.args[0]], [])
                for name in ("livekit.yaml", "agent-token"):
                    self.assertEqual((folder / name).stat().st_mode & 0o777, 0o600, name)

    def test_node_address(self):
        with patch.object(lk, "_run", return_value=SimpleNamespace(stdout="100.64.1.2\n")):
            self.assertEqual(lk.node_ip(), "100.64.1.2")
        with patch.object(lk, "_run", return_value=SimpleNamespace(stdout="172.31.0.4\n")):
            self.assertEqual(lk.node_ip(), "127.0.0.1")

    def test_session_creates_one_room_and_returns_only_participant_credentials(self):
        config = lk.Config("100.64.1.2", "key", "secret", "agent")
        with patch.object(lk, "_http", return_value=(200, b'{"sid": "RM_one"}')) as post, patch.object(lk, "_rooms", {}):
            result = lk.create_session(config, "phone:one", True)
        (create, dispatch) = (call.args for call in post.call_args_list)
        method, path, body, headers = create
        self.assertEqual((method, path), ("POST", "/twirp/livekit.RoomService/CreateRoom"))
        room = json.loads(body)["name"]
        self.assertTrue(room.startswith("jarvis-live-"))
        self.assertEqual(json.loads(parts(headers["Authorization"][7:])[1])["video"], {"roomCreate": True})
        # Then the agent is sent into that one room, with an admin grant for that room only.
        method, path, body, headers = dispatch
        self.assertEqual((method, path), ("POST", "/twirp/livekit.AgentDispatchService/CreateDispatch"))
        sent = json.loads(body)
        self.assertEqual({k: sent[k] for k in ("agent_name", "room")}, {"agent_name": "jarvis-live", "room": room})
        # The agent's room proof travels only in the dispatch (job metadata), never to the participant.
        self.assertGreaterEqual(len(sent["metadata"]), 32)
        self.assertNotIn(sent["metadata"], json.dumps(result))
        self.assertEqual(json.loads(parts(headers["Authorization"][7:])[1])["video"], {"room": room, "roomAdmin": True})
        claims = json.loads(parts(result["token"])[1])
        self.assertEqual((claims["sub"], claims["video"]["room"]), ("phone:one", room))
        self.assertEqual(set(result), {"url", "token"})
        self.assertEqual(result["url"], "ws://100.64.1.2:7880")

    @unittest.skipUnless(sys.platform == "win32", "delivers Ctrl+C through a console helper")
    def test_graceful_stop_and_timeout(self):
        child = Mock()
        child.poll.return_value = None
        with patch.object(lk, "_run") as signal:
            lk._stop_child(child)
        signal.assert_called_once()
        child.terminate.assert_not_called()
        child.wait.side_effect = [subprocess.TimeoutExpired("livekit", 8), None]
        with patch.object(lk, "_run"):
            lk._stop_child(child)
        child.terminate.assert_called_once()

    @unittest.skipIf(sys.platform == "win32", "the Linux way: SIGTERM, then SIGKILL after the timeout")
    def test_graceful_stop_and_timeout_off_windows(self):
        child = Mock()
        child.poll.return_value = None
        with patch.object(lk, "_run") as signal:
            lk._stop_child(child)
        signal.assert_not_called()
        child.terminate.assert_called_once()
        child.kill.assert_not_called()
        child = Mock()
        child.poll.return_value = None
        child.wait.side_effect = [subprocess.TimeoutExpired("livekit", 8), None]
        lk._stop_child(child)
        child.terminate.assert_called_once()
        child.kill.assert_called_once()

    def test_spawn_health_log_and_exit(self):
        child = Mock(stdout=io.StringIO("server started\n"))
        child.poll.side_effect = [None, 1, 1]
        config = lk.Config("127.0.0.1", "key", "secret", "agent")
        with tempfile.TemporaryDirectory() as tmp:
            supervisor = lk.Supervisor(Path(tmp))
            folder = Path(tmp) / "livekit"
            folder.mkdir()
            with patch.object(lk, "enabled", return_value=True), patch.object(lk, "prepare", return_value=config), \
                    patch.object(lk, "healthy", side_effect=[False, True]), patch.object(supervisor._stop, "wait"), \
                    patch.object(lk.subprocess, "Popen", return_value=child) as spawn,                     patch.object(lk, "_children_job", return_value=None), patch.object(lk, "warm_up"), \
                    patch.object(supervisor, "_publish", wraps=supervisor._publish) as publish:
                self.assertFalse(supervisor._serve())
            self.assertEqual(spawn.call_args.kwargs["creationflags"], getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.assertEqual([c.args[0] for c in publish.call_args_list], [config, None])
            self.assertIsNone(supervisor.snapshot())
            self.assertIn("server started", (folder / "server.log").read_text())

    def test_disabled_and_backoff(self):
        supervisor = lk.Supervisor()
        with patch.object(lk, "enabled", return_value=False), patch.object(lk.threading, "Thread") as thread:
            supervisor.start()
            thread.assert_not_called()
        with patch.object(lk, "enabled", return_value=True), patch.object(supervisor, "_serve", return_value=False), \
                patch.object(supervisor._stop, "wait", side_effect=[False, False, True]) as wait:
            supervisor._watch()
        self.assertEqual([c.args[0] for c in wait.call_args_list], [1, 2, 4])


def request(body=b"", *, token="desktop-token", headers=None, query=b"", host="127.0.0.1", transport=None):
    fields = {"authorization": "Bearer " + token} if token else {}
    fields.update(headers or {})
    scope = {"type": "http", "method": "POST", "path": "/", "query_string": query, "client": (host, 1234),
             "asgi": {"version": "3.0", "spec_version": "2.4"},
             "headers": [(k.encode(), v.encode()) for k, v in fields.items()]}
    if transport:
        scope["jarvis_transport"] = transport
    return Request(scope, AsyncMock(return_value={"type": "http.request", "body": body, "more_body": False}))


class Routes(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.config = lk.Config("100.64.1.2", "key", "secret", "agent-token")
        self.audit = self.enterContext(patch.object(live.state, "audit"))
        self.enterContext(patch.object(live.state, "paused", return_value=False))
        self.enterContext(patch.object(lk, "enabled", return_value=True))
        self.enterContext(patch.object(lk.supervisor, "snapshot", return_value=self.config))
        entry = self.enterContext(patch.object(live.web.srv._sessions, "entry"))
        entry.side_effect = lambda t: {"exp": 10**12, "device": "desktop"} if t == "desktop-token" else None
        # Agent-token requests run inside a room it was dispatched to (room ownership: tests/test_jarvis_live_callers).
        self.enterContext(patch.object(lk, "room_caller", return_value=permissions.Caller("phone", "phone-1", False)))
        self.enterContext(patch.object(live.permissions, "authorize", return_value=None))
        self.enterContext(patch.object(lk, "warm_for_call"))  # never load real models in tests

    async def test_media_credentials(self):
        for req in (request(host="100.64.1.2"), request(headers={"x-forwarded-for": "127.0.0.1"}),
                    request(transport="lan"), request(token="wrong"), request(headers={"x-jarvis-device": "d"}),
                    request(token="", headers={"cookie": "jarvis_call=desktop-token"})):
            self.assertIsNone(live._media_owner(req))
        self.assertEqual(live._media_owner(request())[0], "desktop")
        self.assertEqual(live._media_owner(request(token=self.config.agent))[0], "agent")
        response = await live.session(request(token=self.config.agent))
        self.assertEqual(response.status_code, 401)

    async def test_stt_limits_and_pause(self):
        with patch.object(live, "_recognize") as hear:
            for body, query, status in [(b"", b"", 400), (b"a", b"", 400), (bytes(960002), b"", 413),
                                        (bytes(32), b"lang=fr", 400)]:
                self.assertEqual((await live.stt(request(body, query=query))).status_code, status)
            with patch.object(live.state, "paused", return_value=True):
                self.assertEqual((await live.stt(request(bytes(32)))).status_code, 409)
            hear.assert_not_called()

    async def test_stt_english_tamil_and_voice_lock(self):
        def model(text, confidence):
            segment = SimpleNamespace(text=text, avg_logprob=confidence, compression_ratio=1, no_speech_prob=0)
            result = Mock()
            result.transcribe.side_effect = lambda *a, **kw: (iter([segment]), None)
            return result

        pcm = numpy.full(16000, 8192, dtype="<i2").tobytes()
        english = model("private speech", -0.3)
        tamil = model("வணக்கம்", -0.3)
        with patch.object(voiceprint, "gate", return_value={"ok": True, "speech": []}), \
                patch.object(voiceprint, "verify", return_value={"ok": True}) as verify, \
                patch.object(speech, "recognizer", return_value=english), \
                patch.object(speech, "tamil_recognizer", return_value=tamil) as fallback:
            first = await live.stt(request(pcm))
            self.assertEqual(json.loads(first.body), {"text": "private speech", "language": "en", "seconds": 1})
            fallback.assert_not_called()
            english.transcribe.side_effect = model("weak guess", -1.2).transcribe.side_effect
            second = await live.stt(request(pcm, query=b"lang=ta", token=self.config.agent))
            self.assertEqual(json.loads(second.body)["text"], "வணக்கம்")
            self.assertEqual(verify.call_args.args[-1], "app")
            for recognizer in (english, tamil):
                opts = recognizer.transcribe.call_args.kwargs
                self.assertEqual((opts["beam_size"], opts["vad_filter"]), (1, False))
            verify.return_value = {"ok": False}
            self.assertEqual(json.loads((await live.stt(request(pcm))).body)["text"], "")
        self.assertNotIn("private speech", str(self.audit.call_args_list))
        self.assertNotIn("வணக்கம்", str(self.audit.call_args_list))

    async def test_stt_says_when_a_clip_was_dropped_for_being_quiet(self):
        quiet = (numpy.full(16000, 0.018) * 32768).astype("<i2").tobytes()
        # the voice gate refuses a quiet clip: the reply says so, with numbers only
        with patch.object(voiceprint, "gate", return_value={"ok": False, "reason": "background voice or noise", "loudness": 0.0184,
                                                           "minimum": 0.035, "speech": []}), \
                patch.object(voiceprint, "verify") as verify:
            body = json.loads((await live.stt(request(quiet))).body)
        self.assertEqual(body["text"], "")
        self.assertEqual(body["dropped"], {"reason": "too_quiet", "loudness": 0.018, "needed": 0.035})
        verify.assert_not_called()
        self.assertEqual(self.audit.call_args.args[2]["dropped"]["reason"], "too_quiet")
        # no speech at all is reported as that, not as quiet
        with patch.object(voiceprint, "gate", return_value={"ok": False, "reason": "no speech", "loudness": 0.0, "minimum": 0.035,
                                                           "speech": []}):
            self.assertEqual(json.loads((await live.stt(request(quiet))).body)["dropped"]["reason"], "no_speech")
        # the whole-clip floor after the gate passed
        with patch.object(voiceprint, "gate", return_value={"ok": True, "speech": []}), \
                patch.object(voiceprint, "verify", return_value={"ok": True}):
            body = json.loads((await live.stt(request(quiet))).body)
        self.assertEqual(body["dropped"]["reason"], "too_quiet")
        self.assertEqual(body["dropped"]["needed"], round(speech.VERY_QUIET_RMS, 3))
        # the voice lock's refusal is never reported (it would tell another voice why it was turned away)
        loud = numpy.full(16000, 8192, dtype="<i2").tobytes()
        with patch.object(voiceprint, "gate", return_value={"ok": True, "speech": []}), \
                patch.object(voiceprint, "verify", return_value={"ok": False}):
            self.assertNotIn("dropped", json.loads((await live.stt(request(loud))).body))
        # a clip that is recognised carries no "dropped" field and the drop does not leak into the next request
        english = Mock()
        english.transcribe.side_effect = lambda *a, **kw: (iter([SimpleNamespace(text="hello there", avg_logprob=-0.3,
                                                                                   compression_ratio=1, no_speech_prob=0)]), None)
        with patch.object(voiceprint, "gate", return_value={"ok": True, "speech": []}), \
                patch.object(voiceprint, "verify", return_value={"ok": True}), \
                patch.object(speech, "recognizer", return_value=english):
            heard = json.loads((await live.stt(request(loud))).body)
        self.assertEqual(heard["text"], "hello there")
        self.assertNotIn("dropped", heard)
        self.assertNotIn("hello there", str(self.audit.call_args_list))

    async def test_pcm_resampling(self):
        wav = speech._wav_bytes(numpy.ones(160, dtype="float32") / 2, 16000)
        with patch.object(speech, "tamil_wav", return_value=wav) as tamil, patch.object(live.gpu, "touch") as touch:
            raw, = live._pcm("வணக்கம்", "ta", threading.Event())
        tamil.assert_called_once_with("வணக்கம்")
        self.assertEqual(len(raw), 480)
        self.assertTrue(numpy.all(numpy.frombuffer(raw, "<i2") == 16383))
        touch.assert_called_once_with("kokoro")

    async def test_stream_cancellation_is_scoped_and_stops_next_sentence(self):
        req = request(b'{"text":"First sentence. Second sentence."}')
        response = await live.tts(req)
        job = response.headers["x-jarvis-tts-id"]
        cancel_body = json.dumps({"id": job}).encode()
        sent = []

        async def send(event):
            if event["type"] == "http.response.body" and event.get("body"):
                sent.append(event["body"])
                other = await live.cancel(request(cancel_body, token=self.config.agent))
                self.assertFalse(json.loads(other.body)["stopped"])
                own = await live.cancel(request(cancel_body))
                self.assertTrue(json.loads(own.body)["stopped"])

        async def receive():
            import asyncio
            await asyncio.Future()

        stopped = live._streams[job][1]
        with patch.object(live, "_pcm", return_value=iter([bytes(4000)])) as synth, \
                patch.object(live.web, "check", new=AsyncMock(return_value=None)) as check:
            await response(req.scope, receive, send)
        synth.assert_called_once_with("First sentence.", "en", stopped)
        self.assertEqual(sent, [bytes(1920)])
        self.assertEqual(check.await_args.args[1], "request.stop")
        self.assertNotIn(job, live._streams)
        self.assertNotIn("First sentence", str(self.audit.call_args_list))

    async def test_session_permission_and_identity(self):
        with patch.object(live.web, "authorized", return_value=True), \
                patch.object(live.web, "caller", return_value=permissions.Caller("phone", "paired", False)), \
                patch.object(live.web, "check", new=AsyncMock()) as check, \
                patch.object(lk, "create_session", return_value={"url": "ws://100.64.1.2:7880", "token": "jwt"}) as mint:
            req = request(b'{"room":"other","identity":"desktop"}', token="", headers={"x-jarvis-device": "key"})
            check.return_value = live._error("Denied", 403)
            self.assertEqual((await live.session(req)).status_code, 403)
            mint.assert_not_called()
            check.return_value = None
            response = await live.session(req)
            self.assertEqual(response.status_code, 200)
            mint.assert_called_once_with(self.config, "phone:paired", True)
            self.assertEqual(check.await_args.args[1], "live.session")

    async def test_invalid_tts_and_unavailable_phone(self):
        for data in (b"[]", b"?", b'{"text":[]}', b'{"text":"Hi","lang":[]}', b"x" * 16385):
            self.assertIn((await live.tts(request(data))).status_code, (400, 413))
        with patch.object(live.web, "authorized", return_value=True), \
                patch.object(live.web, "caller", return_value=permissions.Caller("phone", "p", False)), \
                patch.object(live.web, "check", new=AsyncMock(return_value=None)), \
                patch.object(lk.supervisor, "snapshot", return_value=lk.Config("127.0.0.1", "k", "s", "a")), \
                patch.object(lk, "create_session") as mint:
            self.assertEqual((await live.session(request(token=""))).status_code, 503)
            mint.assert_not_called()

    async def test_pin_browser_cannot_mint(self):
        with patch.object(live.web, "authorized", return_value=True), \
                patch.object(live.web, "caller", return_value=permissions.Caller("web", "", True)), \
                patch.object(lk, "create_session") as mint:
            self.assertEqual((await live.session(request(token=""))).status_code, 403)
            mint.assert_not_called()


if __name__ == "__main__":
    unittest.main()
