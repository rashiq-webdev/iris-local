import asyncio
import unittest
from contextlib import aclosing
from types import SimpleNamespace
from unittest.mock import patch

from jarvis_live import agent
from jarvis_live.agent import ReplyDraft, chat_body, detect_command, parse_event, split_sentences


class BufferedFramesTests(unittest.IsolatedAsyncioTestCase):
    async def test_next_sentence_starts_with_previous_frames_still_to_play(self):
        second_started = asyncio.Event()
        closed = asyncio.Event()

        async def frames():
            try:
                yield "first sentence, frame one"
                yield "first sentence, frame two"
                second_started.set()
                yield "second sentence, frame one"
                await asyncio.Future()
            finally:
                closed.set()

        async with aclosing(agent.buffered_frames(frames())) as playback:
            self.assertEqual(await anext(playback), "first sentence, frame one")
            await asyncio.wait_for(second_started.wait(), timeout=1)
            self.assertEqual(await anext(playback), "first sentence, frame two")
        self.assertTrue(closed.is_set())

    async def test_synthesis_error_reaches_consumer_after_queued_frames(self):
        async def frames():
            yield "first frame"
            raise RuntimeError("synthesis failed")

        async with aclosing(agent.buffered_frames(frames())) as playback:
            self.assertEqual(await anext(playback), "first frame")
            with self.assertRaisesRegex(RuntimeError, "synthesis failed"):
                await anext(playback)


class LiveHelpersTest(unittest.TestCase):
    def test_sentences_across_token_and_decimal_boundaries(self):
        tail = ""
        result = []
        for token in ("It is 3.", "14.", " Hello", "?!", " வணக்கம்", "!", " Last"):
            ready, tail = split_sentences(tail + token)
            result.extend(ready)
        self.assertEqual(result, ["It is 3.14.", "Hello?!", "வணக்கம்!"])
        self.assertEqual(split_sentences(tail, final=True), (["Last"], ""))

    def test_opening_clause_across_deltas(self):
        for punctuation in (",", ";", ":"):
            opening = "Yes, that will cost about 1,200" + punctuation
            reply = opening + " at 12:30, after lunch. Call me, please."
            for deltas in ([reply], list(reply)):
                with self.subTest(punctuation=punctuation, chunks=len(deltas)):
                    ready = []
                    tail = ""
                    for delta in deltas:
                        parts, tail = split_sentences(tail + delta, first_clause=not ready)
                        ready.extend(parts)
                    self.assertEqual(ready, [opening, "at 12:30, after lunch."])
                    self.assertEqual(split_sentences(tail, final=True), (["Call me, please."], ""))

    def test_short_sentence_wins_and_short_clause_waits(self):
        self.assertEqual(split_sentences("Yes. One two three four five six, seven. ", first_clause=True),
                         (["Yes.", "One two three four five six, seven."], " "))
        self.assertEqual(split_sentences("In short, ", first_clause=True), ([], "In short, "))
        for punctuation in (",", ";", ":"):
            text = "One two three four five" + punctuation + " "
            self.assertEqual(split_sentences(text, first_clause=True), ([], text))
        self.assertEqual(split_sentences("As you said,", first_clause=True), ([], "As you said,"))
        self.assertEqual(split_sentences("As you said, it costs 1,200, including tax. ", first_clause=True),
                         (["As you said, it costs 1,200,", "including tax."], " "))
        self.assertEqual(split_sentences("One two three four five six,", first_clause=True),
                         ([], "One two three four five six,"))
        self.assertEqual(split_sentences("One two three four five six, ", first_clause=True),
                         (["One two three four five six,"], " "))

    def test_newlines_quotes_and_empty_final(self):
        self.assertEqual(split_sentences('Say "yes!"\nNext\n'), (['Say "yes!"', "Next"], ""))
        self.assertEqual(split_sentences("   ", final=True), ([], ""))

    def test_whole_utterance_commands(self):
        for words, action in ((" STOP! ", "stop"), ("Wait.", "stop"), ("end the call", "leave"),
                              ("Speak in Tamil.", "ta"), ("switch  to ENGLISH!", "en")):
            with self.subTest(words=words):
                self.assertEqual(detect_command(words), action)
        for words in ("wait for me", "don't end the call", "how do I speak in Tamil?", ""):
            self.assertIsNone(detect_command(words))

    def test_stop_in_the_ways_people_say_it(self):
        for words in ("Iris, stop.", "Hey Iris, stop please!", "Okay stop", "Stop, stop, stop!", "Please stop that.",
                      "stop it", "நிறுத்து", "ஐரிஸ், நிறுத்துங்க.", "நிறுத்துங்கள்!"):
            with self.subTest(words=words):
                self.assertEqual(detect_command(words), "stop")
        self.assertEqual(detect_command("Please stop talking."), "quiet")
        # A request that merely contains the word is a request.
        for words in ("stop the music", "stop the dev server", "don't stop", "Iris", "please", "Iris, please", "...",
                      "stop and wait", "பாட்டை நிறுத்து"):
            with self.subTest(words=words):
                self.assertIsNone(detect_command(words))

    def test_deep_is_explicit_and_per_request(self):
        self.assertEqual(chat_body("Ask Deep, explain gravity", "en"), {
            "text": "explain gravity", "lang": "en", "brain": "deep", "spoken": True, "speak": False,
        })
        self.assertEqual(chat_body("USE CLOUD: explain gravity", "en"), {
            "text": "explain gravity", "lang": "en", "brain": "cloud", "spoken": True, "speak": False,
        })
        for words in ("How deep is the lake?", "What is a cloud?", "Tell me a short joke."):
            self.assertEqual(chat_body(words, "en")["brain"], "live")
        self.assertEqual(chat_body("Next question", "ta")["brain"], "live")

    def test_ndjson_reset_and_authoritative_done(self):
        draft = ReplyDraft()
        text = ""
        lines = ('{"type":"text","text":"old"}\r\n', '{"type":"reset"}\n', '\n',
                 '{"type":"text","text":"புது"}\n', '{"type":"done","reply":"புது!"}')
        for line in lines:
            event = parse_event(line.encode("utf-8"))
            if event is not None:
                clear, delta = draft.apply(event)
                text = ("" if clear else text) + delta
        self.assertEqual(text, "புது!")
        self.assertEqual(draft.apply(("done", "புது!")), (False, ""))
        self.assertEqual(draft.apply(("done", "Corrected")), (True, "Corrected"))
        self.assertEqual(ReplyDraft().apply(("done", "Only final")), (False, "Only final"))

    def test_invalid_events_and_redacted_errors(self):
        for raw in (b"\xff", b"[]", b"{}", b"{", b'{"type":"text","text":1}', b'{"type":"done"}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_event(raw)
        event = parse_event('{"type":"error","error":"private content"}')
        with self.assertRaisesRegex(RuntimeError, "^Iris could not complete the turn$"):
            ReplyDraft().apply(event)



class PrewarmTests(unittest.TestCase):
    def test_prewarm_loads_silero_once_into_the_executor(self):
        loaded = object()
        fake = SimpleNamespace(VAD=SimpleNamespace(load=lambda **options: (options, loaded)))
        proc = SimpleNamespace(userdata={})
        with patch.object(agent, "silero", fake):
            agent.prewarm(proc)
        self.assertEqual(proc.userdata["vad"], ({"min_silence_duration": agent.VAD_MIN_SILENCE}, loaded))

    def test_one_executor_is_kept_ready_with_room_to_start(self):
        self.assertGreaterEqual(agent.IDLE_EXECUTORS, 1)
        self.assertGreater(agent.EXECUTOR_START_TIMEOUT, 10)


class LanguageTests(unittest.TestCase):
    def test_jarvis_answers_in_the_language_just_spoken(self):
        self.assertEqual(agent.next_language("en", "ta"), "ta")
        self.assertEqual(agent.next_language("ta", "en"), "en")
        for unknown in (None, "", "fr", 3):
            self.assertEqual(agent.next_language("ta", unknown), "ta")

if __name__ == "__main__":
    unittest.main()
