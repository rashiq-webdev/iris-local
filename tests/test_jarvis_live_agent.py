import unittest

from jarvis_live.agent import ReplyDraft, chat_body, detect_command, parse_event, split_sentences


class LiveHelpersTest(unittest.TestCase):
    def test_sentences_across_token_and_decimal_boundaries(self):
        tail = ""
        result = []
        for token in ("It is 3.", "14.", " Hello", "?!", " வணக்கம்", "!", " Last"):
            ready, tail = split_sentences(tail + token)
            result.extend(ready)
        self.assertEqual(result, ["It is 3.14.", "Hello?!", "வணக்கம்!"])
        self.assertEqual(split_sentences(tail, final=True), (["Last"], ""))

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

    def test_deep_is_explicit_and_per_request(self):
        self.assertEqual(chat_body("Ask Deep, explain gravity", "en"), {
            "text": "explain gravity", "lang": "en", "brain": "deep", "spoken": True, "speak": False,
        })
        self.assertNotIn("brain", chat_body("How deep is the lake?", "en"))
        self.assertNotIn("brain", chat_body("Next question", "ta"))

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
        with self.assertRaisesRegex(RuntimeError, "^Jarvis could not complete the turn$"):
            ReplyDraft().apply(event)


if __name__ == "__main__":
    unittest.main()
