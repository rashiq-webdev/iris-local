"""Room delegation through the real streaming handler, with LiveKit and the brain replaced."""
import asyncio
import json
import unittest
from unittest.mock import patch

from jarvis_core import app_devices, chat_sessions, livekit_server as lk, permissions
from jarvis_server import live_voice as live, voice
from tests.test_jarvis_live_server import request


class LiveCallers(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.config = lk.Config("100.64.1.2", "test-key", "test-secret", "test-agent")
        self.rooms = {}
        self.jobs = {}
        self.closed = []
        self.enterContext(patch.object(lk, "_rooms", {}))
        self.enterContext(patch.object(lk, "_confirmed", {}))
        self.enterContext(patch.object(lk, "_http", side_effect=self.livekit))
        self.enterContext(patch.object(lk.supervisor, "snapshot", return_value=self.config))
        self.enterContext(patch.object(lk, "enabled", return_value=True))
        self.enterContext(patch.object(live.state, "audit"))
        self.enterContext(patch.object(chat_sessions, "record"))  # these turns are not the owner's chats: never the real folder
        self.enterContext(patch.object(live.state, "paused", return_value=False))
        self.enterContext(patch.object(live.web.srv._sessions, "entry", return_value=None))
        self.allowed = self.enterContext(patch.object(app_devices, "allowed", return_value=True))
        self.enterContext(patch.object(voice.srv, "ensure_ollama"))
        self.turn = self.enterContext(patch.object(voice.srv, "run_turn", return_value=("okay", [], "", [])))

    def livekit(self, method, path, body, headers):
        data = json.loads(body)
        operation = path.rsplit("/", 1)[1]
        if operation == "CreateRoom":
            self.assertEqual(data["empty_timeout"], 60)
            name = data["name"]
            self.rooms[name] = {"sid": "RM_" + name, "name": name}
            return 200, json.dumps(self.rooms[name]).encode()
        if operation == "CreateDispatch":
            self.jobs[data["room"]] = data["metadata"]
            return 200, b"{}"
        if operation == "ListRooms":
            rooms = [self.rooms[n] for n in data["names"] if n in self.rooms]
            return 200, json.dumps({"rooms": rooms}).encode()
        if operation == "GetParticipant":
            present = self.rooms[data["room"]].get("participant") == data["identity"]
            return (200 if present else 404), b"{}"
        if operation == "DeleteRoom":
            self.closed.append(data["room"])
            self.rooms.pop(data["room"], None)
            return 200, b"{}"
        self.fail(operation)

    def admit(self, identity):
        result = lk.create_session(self.config, identity, identity.startswith("phone:"))
        name = next(reversed(self.jobs))
        self.rooms[name]["participant"] = identity
        self.assertNotIn(self.jobs[name], json.dumps(result))
        return name

    def agent_request(self, name, proof=None):
        headers = {"x-jarvis-live-room": name,
                   "x-jarvis-live-job": self.jobs.get(name, "") if proof is None else proof}
        return request(b'{"text":"hello","brain":"fast","channel":"desktop","device":"other"}',
                       token=self.config.agent, headers=headers)

    async def test_agent_needs_its_dispatched_room_on_every_endpoint(self):
        phone = self.admit("phone:first")
        desktop = self.admit("desktop:second")
        for handler in (live.chat, live.stt, live.tts, live.cancel):
            for name, proof in (("", ""), ("unknown", self.jobs[phone]), (desktop, self.jobs[phone])):
                with self.subTest(handler=handler.__name__, room=name):
                    response = await handler(self.agent_request(name, proof))
                    self.assertEqual(response.status_code, 403)
        self.turn.assert_not_called()

    async def test_fast_turn_runs_for_the_room_caller_with_its_grant(self):
        # The turn itself runs exactly like the phone's own /api/v1/chat/stream (one shared implementation); the
        # room caller decides admission: a phone room needs that phone's "assistant" grant on every turn.
        for identity in ("phone:pixel", "desktop:local"):
            with self.subTest(identity=identity):
                self.allowed.reset_mock()
                name = self.admit(identity)
                response = await live.chat(self.agent_request(name))
                self.assertEqual(response.status_code, 200)
                events = [json.loads(line) async for line in response.body_iterator]
                self.assertEqual(events[-1]["type"], "done", events)
                self.assertIs(self.turn.call_args.kwargs["local_only"], True)
                self.assertEqual(self.turn.call_args.args[2], "live:" + name)
                if identity.startswith("phone:"):
                    self.allowed.assert_any_call("pixel", "assistant")
                else:
                    self.allowed.assert_not_called()

    async def test_revocation_during_call(self):
        room = self.admit("phone:pixel")
        self.allowed.return_value = False
        self.assertEqual((await live.chat(self.agent_request(room))).status_code, 403)
        self.allowed.assert_called_with("pixel", "assistant")
        self.turn.assert_not_called()

    async def test_departed_participant_deleted_room_and_reused_name(self):
        for change in ("empty_timeout", "new_sid"):
            room = self.admit("desktop:local")
            if change == "empty_timeout":
                del self.rooms[room]
            else:
                self.rooms[room]["sid"] = "RM_replacement"
            self.assertEqual((await live.chat(self.agent_request(room))).status_code, 403)
            self.assertNotIn(room, lk._rooms)
        self.turn.assert_not_called()

    async def test_hard_expiry_even_with_participant_present(self):
        with patch.object(lk, "time") as clock:
            clock.monotonic.return_value = 100
            room = self.admit("phone:pixel")
            clock.monotonic.return_value += 2 * 60 * 60
            self.assertEqual((await live.chat(self.agent_request(room))).status_code, 403)
        self.assertNotIn(room, lk._rooms)
        self.turn.assert_not_called()

    async def test_a_confirmed_room_is_trusted_briefly_but_grants_are_checked_every_time(self):
        with patch.object(lk, "time") as clock:
            clock.monotonic.return_value = 1000.0
            room = self.admit("phone:pixel")
            self.assertNotEqual((await live.stt(self.agent_request(room))).status_code, 403)  # admitted
            asked = lk._http.call_count
            clock.monotonic.return_value += 1.0
            self.assertNotEqual((await live.stt(self.agent_request(room))).status_code, 403)
            self.assertEqual(lk._http.call_count, asked)  # within 3 s: no LiveKit lookups
            self.allowed.return_value = False  # the owner removes the phone's grant mid-call
            self.assertEqual((await live.chat(self.agent_request(room))).status_code, 403)
            self.allowed.return_value = True
            self.rooms[room].pop("participant")  # the caller hung up
            clock.monotonic.return_value += 3.0  # after 3 s LiveKit is asked again
            self.assertEqual((await live.stt(self.agent_request(room))).status_code, 403)
        self.assertIn(room, lk._rooms)  # refused while away, kept in case the caller reconnects
        self.turn.assert_not_called()

    async def test_a_new_turn_in_the_same_call_replaces_the_interrupted_one(self):
        import threading

        started, cancelled = threading.Event(), threading.Event()

        def slow_turn(text, language, session, speak, spoken=False, on_text=None, on_request=None, **options):
            token = voice.srv.state.start_request("phone")
            on_request(token)
            started.set()
            for _ in range(200):  # like the model streaming: stops when the caller's Stop cancels the request
                if token.cancelled:
                    cancelled.set()
                    return "Stopped.", [], "", ""
                threading.Event().wait(0.01)
            return "the long story", [], "", ""

        first_room = self.admit("phone:pixel")
        other_room = self.admit("desktop:local")
        self.turn.side_effect = slow_turn
        first = await live.chat(self.agent_request(first_room))
        self.assertEqual(first.status_code, 200)
        drain = asyncio.ensure_future(self.read_all(first))
        self.assertTrue(await asyncio.to_thread(started.wait, 5))
        # Another call can't take the turn away from this one.
        self.assertEqual((await live.chat(self.agent_request(other_room))).status_code, 409)
        self.assertFalse(cancelled.is_set())
        # The same call interrupting itself replaces its own unfinished turn.
        started.clear()
        self.turn.side_effect = None
        second = await live.chat(self.agent_request(first_room))
        self.assertEqual(second.status_code, 200)
        self.assertTrue(cancelled.is_set())
        events = await self.read_all(second)
        self.assertEqual(events[-1]["type"], "done", events)
        await drain

    @staticmethod
    async def read_all(response):
        return [json.loads(line) async for line in response.body_iterator]

    async def test_the_agent_stops_only_its_own_rooms_turn(self):
        mine, other = self.admit("phone:pixel"), self.admit("desktop:local")
        token, theirs = voice.srv.state.start_request("phone"), voice.srv.state.start_request("phone")
        for request in (token, theirs):
            self.addCleanup(voice.srv.state.finish_request, request)
        with patch.dict(voice._streams, {"live:" + mine: token, "live:" + other: theirs}):
            reply = await live.chat_stop(self.agent_request(mine))
            self.assertEqual(json.loads(reply.body), {"ok": True, "stopped": True})
            self.assertTrue(token.cancelled)
            self.assertFalse(theirs.cancelled)
            self.assertEqual((await live.chat_stop(self.agent_request(mine, proof="wrong"))).status_code, 403)
        self.assertFalse(theirs.cancelled)

    async def test_a_caller_briefly_away_keeps_the_room(self):
        room = self.admit("phone:pixel")
        self.rooms[room].pop("participant")  # the phone is reconnecting
        self.assertEqual((await live.chat(self.agent_request(room))).status_code, 403)
        self.assertIn(room, lk._rooms)
        self.rooms[room]["participant"] = "phone:pixel"  # back
        self.assertEqual((await live.chat(self.agent_request(room))).status_code, 200)

    async def test_one_open_room_per_caller(self):
        first = self.admit("phone:pixel")
        other_phone = self.admit("phone:tablet")
        second = self.admit("phone:pixel")
        self.assertEqual(self.closed, [first])  # the same phone's earlier room is closed in LiveKit
        self.assertNotIn(first, lk._rooms)
        self.assertIn(other_phone, lk._rooms)  # another device's call is untouched
        self.assertIn(second, lk._rooms)
        self.assertEqual((await live.chat(self.agent_request(first))).status_code, 403)

    async def test_a_late_stop_for_an_older_turn_leaves_the_new_turn_alone(self):
        room = self.admit("phone:pixel")
        headers = {"x-jarvis-live-room": room, "x-jarvis-live-job": self.jobs[room]}

        def body(**fields):
            return request(json.dumps({"text": "hello", "brain": "fast", **fields}).encode(), token=self.config.agent,
                           headers=headers)

        live._turns[room] = "turn-2"  # the agent has moved on to its next turn
        token = voice.srv.state.start_request("phone")
        self.addCleanup(voice.srv.state.finish_request, token)
        with patch.dict(voice._streams, {"live:" + room: token}):
            late = await live.chat_stop(body(turn="turn-1"))
            self.assertEqual(json.loads(late.body), {"ok": True, "stopped": False})
            self.assertFalse(token.cancelled)
            current = await live.chat_stop(body(turn="turn-2"))
            self.assertEqual(json.loads(current.body), {"ok": True, "stopped": True})
            self.assertTrue(token.cancelled)
        live._turns.pop(room, None)

    def waiting(self, room):
        import threading

        pending = {"id": "a1", "summary": "Open Chrome", "event": threading.Event(), "answer": False,
                   "live": "live:" + room}
        self.enterContext(patch.dict(voice.srv.LIVE, {"pending": pending, "last_reply": "earlier"}))
        return pending

    def said(self, text, room):
        return request(json.dumps({"text": text, "brain": "fast"}).encode(), token=self.config.agent,
                       headers={"x-jarvis-live-room": room, "x-jarvis-live-job": self.jobs[room]})

    async def test_a_spoken_yes_approves_this_calls_question_and_speaks_the_result(self):
        room = self.admit("phone:pixel")
        pending = self.waiting(room)
        voice.srv.LIVE["last_reply"] = "earlier"
        streams = self.enterContext(patch.dict(voice._streams, {"live:" + room: object()}))  # the request still runs

        async def finish():  # the approved request finishes in its own turn: reply kept, then the stream ends
            await asyncio.sleep(0.3)
            voice.srv.LIVE["last_reply"] = "Chrome is open."
            streams.pop("live:" + room, None)

        reply = await live.chat(self.said("maybe later", room))  # not a clear answer: asked again
        self.assertIn("say yes or no", (await self.read_all(reply))[0]["text"])
        self.assertFalse(pending["event"].is_set())
        reply = await live.chat(self.said("Yes.", room))
        asyncio.ensure_future(finish())
        events = await self.read_all(reply)
        self.assertTrue(pending["event"].is_set())
        self.assertIs(pending["answer"], True)
        self.assertEqual(events[-1]["type"], "done")
        self.assertIn("Chrome is open.", events[-1]["reply"])
        self.turn.assert_not_called()  # the answer isn't a new request

    async def test_a_spoken_yes_from_a_phone_that_only_knows_the_pin_is_refused(self):
        room = self.admit("phone:pixel")
        pending = self.waiting(room)
        with patch("jarvis_core.app_devices.by_pin", return_value=True):
            events = await self.read_all(await live.chat(self.said("yes", room)))
            self.assertIn("say no but not yes", events[-1]["reply"])
            self.assertFalse(pending["event"].is_set())  # still waiting
            await self.read_all(await live.chat(self.said("no", room)))
        self.assertIs(pending["answer"], False)

    async def test_a_spoken_no_declines(self):
        room = self.admit("phone:pixel")
        pending = self.waiting(room)
        events = await self.read_all(await live.chat(self.said("no", room)))
        self.assertIs(pending["answer"], False)
        self.assertTrue(pending["event"].is_set())
        self.assertIn("won't", events[-1]["reply"])

    def turn_request(self, room, turn, **fields):
        return request(json.dumps({"brain": "fast", "turn": turn, **fields}).encode(), token=self.config.agent,
                       headers={"x-jarvis-live-room": room, "x-jarvis-live-job": self.jobs[room]})

    async def test_stop_while_a_question_waits_stops_nothing_and_says_whose_it_is(self):
        asking, other = self.admit("phone:pixel"), self.admit("phone:tablet")
        self.addCleanup(live._turns.clear)
        pending = self.waiting(asking)
        token = voice.srv.state.start_request("phone")
        self.addCleanup(voice.srv.state.finish_request, token)
        with patch.dict(voice._streams, {"live:" + asking: token}):
            mine = await live.chat_stop(self.turn_request(asking, "turn-1"))
            theirs = await live.chat_stop(self.turn_request(other, "turn-9"))
        self.assertEqual(json.loads(mine.body), {"ok": True, "stopped": False, "approval": True})
        self.assertEqual(json.loads(theirs.body), {"ok": True, "stopped": False})
        self.assertFalse(token.cancelled)
        self.assertFalse(pending["event"].is_set())  # /chat/stop itself never answers the question

    async def test_stop_after_a_spoken_yes_reaches_the_approved_request(self):
        room = self.admit("phone:pixel")
        self.addCleanup(live._turns.clear)
        live._turns[room] = "turn-1"  # the request that asked
        pending = self.waiting(room)
        token = voice.srv.state.start_request("phone")
        self.addCleanup(voice.srv.state.finish_request, token)
        with patch.dict(voice._streams, {"live:" + room: token}):
            reply = await live.chat(self.turn_request(room, "turn-2", text="yes"))
            await reply.body_iterator.aclose()
            self.assertIs(pending["answer"], True)
            stop = await live.chat_stop(self.turn_request(room, "turn-2"))
        self.assertEqual(json.loads(stop.body), {"ok": True, "stopped": True})
        self.assertTrue(token.cancelled)

    async def test_another_call_cannot_answer(self):
        asking, other = self.admit("phone:pixel"), self.admit("phone:tablet")
        pending = self.waiting(asking)
        self.assertEqual((await live.chat(self.said("yes", other))).status_code, 423)
        self.assertFalse(pending["event"].is_set())

    def test_the_question_is_asked_aloud_in_the_call_that_asked(self):
        import threading

        heard = []
        token = voice.srv.state.start_request("phone")
        self.addCleanup(voice.srv.state.finish_request, token)
        token.on_text = lambda kind, piece="": heard.append(piece)
        token.live_call = "live:room-1"
        voice.srv.state.bind_request(token)
        self.addCleanup(voice.srv.state.bind_request, None)
        fake_push = type("P", (), {"send": staticmethod(lambda *a, **k: None)})
        with patch.dict(voice.srv.LIVE, {"pending": None}), patch.object(voice.srv, "APPROVAL_SECONDS", 0.2), \
                patch.dict("sys.modules", {"jarvis_push": fake_push}):
            self.assertFalse(voice.srv.phone_confirm("Open Chrome\nmore detail"))
        self.assertEqual(len(heard), 1)
        self.assertIn("I need your OK to: Open Chrome", heard[0])
        self.assertIn("Shall I go ahead?", heard[0])
