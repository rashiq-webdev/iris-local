"""Photos and video stills in a chat message (jarvis_core/chat_pictures.py, POST /api/v1/chat/pictures)."""
import base64
import io
from unittest import mock

from PIL import Image

from jarvis_core import chat_pictures, models
from tests.test_chat_sessions import RouteTests


def photo(size=(64, 48), kind="JPEG", **options):
    out = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(out, kind, **options)
    return base64.b64encode(out.getvalue()).decode()


def opened(item):
    return Image.open(io.BytesIO(base64.b64decode(item["image"])))


class Reading(RouteTests):
    def test_pictures_are_made_small_and_lose_the_photo_details(self):
        details = Image.Exif()
        details[0x010F] = "PhoneMaker"
        got = chat_pictures.read([{"data": photo((3000, 1500), exif=details)}])
        self.assertEqual(opened(got[0]).size, (1280, 640))
        self.assertFalse(dict(opened(got[0]).getexif()))
        many = chat_pictures.read([{"data": photo((3000, 1500)), "at": n} for n in range(8)])
        self.assertEqual({opened(p).size for p in many}, {(640, 320)})

    def test_what_is_not_a_usable_picture_is_refused_in_plain_words(self):
        for items in (None, [], "x", [{}], [{"data": "not base64!"}], [{"data": base64.b64encode(b"GIF89a....").decode()}], [{"data": photo()}] * 9,
                      [{"data": "A" * (chat_pictures.MAX_BYTES * 2)}], [None]):
            with self.assertRaises(chat_pictures.BadPicture):
                chat_pictures.read(items)
        with mock.patch.object(chat_pictures, "MAX_PIXELS", 100), self.assertRaises(chat_pictures.BadPicture):
            chat_pictures.read([{"data": photo()}])

    def test_what_was_sent_is_named(self):
        a, v = {"at": None}, {"at": 3.0}
        self.assertEqual([chat_pictures.described(x) for x in ([a], [a, a], [v, v], [a, a, v])], ["a photo", "2 photos", "a video", "2 photos and a video"])


class Asking(RouteTests):
    def ask(self, pictures, text="What is this?", reply="A red square.", sees=True, **more):
        self.engine = mock.Mock()
        self.engine.generate.return_value = {"content": reply}
        with mock.patch.object(self.server, "ensure_ollama"), mock.patch.object(models, "make_engine", return_value=self.engine), \
                mock.patch.object(models, "release_engine"), mock.patch.object(chat_pictures, "sees", return_value=sees):
            return self.desk.post("/api/v1/chat/pictures", json={"text": text, "chat_id": "pic12345", "pictures": pictures, **more}, headers=self.auth)

    def test_a_photo_is_answered_by_the_local_model_and_kept_as_text_only(self):
        with mock.patch("assistant.run_request") as other:
            reply = self.ask([{"data": photo()}], brain="cloud")
        self.assertEqual((reply.status_code, reply.json()["reply"]), (200, "A red square."), reply.text)
        other.assert_not_called()                                   # no tools, no cloud, whatever the request says
        sent = self.engine.generate.call_args.args[0]
        self.assertEqual(len(sent[1].images), 1)
        self.assertIn("What is this?", sent[1].content)
        kept = self.desk.get("/api/v1/chat/sessions/pic12345", headers=self.auth).json()["messages"]
        self.assertEqual([m["text"] for m in kept], ["What is this?", "A red square."])   # the phone finds a slow answer by these words
        self.assertEqual(kept[0]["attached"], "a photo")
        self.assertFalse(self.server.LIVE["busy"])

    def test_video_stills_carry_their_time(self):
        self.ask([{"data": photo(), "at": 0}, {"data": photo(), "at": 75.4}], text="What happens?")
        asked = self.engine.generate.call_args.args[0][1].content
        self.assertIn("video at 1:15", asked)
        self.assertIn("sound is not included", asked)

    def test_refusals(self):
        self.assertEqual(self.ask([]).status_code, 400)
        self.assertEqual(self.ask([{"data": photo()}], text=" ").status_code, 400)
        blind = self.ask([{"data": photo()}], sees=False)
        self.assertEqual((blind.status_code, blind.json()["error"]), (500, chat_pictures.NO_EYES))
        self.assertEqual(self.desk.post("/api/v1/chat/pictures", json={"text": "x", "pictures": [{"data": photo()}]}).status_code, 401)
        big = {"text": "x", "pictures": [{"data": "A" * (chat_pictures.MAX_BODY)}]}
        self.assertEqual(self.desk.post("/api/v1/chat/pictures", json=big, headers=self.auth).status_code, 413)


del RouteTests
