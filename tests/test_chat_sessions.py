"""Chat history kept on this PC: stored per session, listed, read, resumed into the model's memory, deleted."""
import json
import threading
from datetime import timedelta
from unittest import mock

from starlette.testclient import TestClient

from jarvis_core import app_devices, chat_sessions, conversation, state
from tests.test_core import IsolatedState


class StoreTests(IsolatedState):
    def test_an_exchange_is_kept_in_one_file_with_a_title(self):
        sid = chat_sessions.record(None, "desktop", "What is the weather?", "Sunny.", tools=["weather ok"], brain="Local", seconds=1.2)
        data = chat_sessions.get(sid)
        self.assertEqual(data["title"], "What is the weather?")
        self.assertEqual([m["from"] for m in data["messages"]], ["you", "jarvis"])
        self.assertEqual(data["messages"][1]["tools"], ["weather ok"])
        self.assertEqual(len(list(chat_sessions.folder().glob("*.json"))), 1)

    def test_a_chat_id_groups_exchanges_and_an_unsent_one_uses_the_channel_within_30_minutes(self):
        a = chat_sessions.record("abcd1234", "desktop", "one", "1")
        b = chat_sessions.record("abcd1234", "desktop", "two", "2")
        self.assertEqual((a, b), ("abcd1234", "abcd1234"))
        self.assertEqual(len(chat_sessions.get("abcd1234")["messages"]), 4)
        x = chat_sessions.record(None, "web", "hi", "hello")
        y = chat_sessions.record(None, "web", "again", "yes")
        z = chat_sessions.record(None, "phone", "other channel", "ok")
        self.assertEqual(x, y)
        self.assertNotEqual(x, z)
        # Thirty quiet minutes start a new session.
        session = chat_sessions.get(x)
        session["updated"] = (chat_sessions._now() - timedelta(minutes=31)).isoformat(timespec="seconds")
        chat_sessions._write(session)
        self.assertNotEqual(chat_sessions.record(None, "web", "later", "ok"), x)

    def test_a_bad_chat_id_is_ignored_not_used_as_a_file_name(self):
        sid = chat_sessions.record("../../evil", "web", "hi", "hello")
        self.assertRegex(sid, r"^[a-z0-9]{16}$")
        self.assertIsNone(chat_sessions.get("../../evil"))
        self.assertFalse(chat_sessions.delete("../x"))

    def test_caps_and_the_off_switch(self):
        with mock.patch.object(chat_sessions, "MAX_MESSAGES", 4), mock.patch.object(chat_sessions, "MAX_SESSIONS", 2):
            for index in range(6):
                chat_sessions.record("aaaaaaa%d" % index, "web", "q", "a")
            self.assertEqual(len(chat_sessions.listing()), 2)
            for _ in range(5):
                chat_sessions.record("bbbbbbbb", "web", "q", "a")
            self.assertLessEqual(len(chat_sessions.get("bbbbbbbb")["messages"]), 4)
        long = chat_sessions.record("cccccccc", "web", "x" * 30000, "y")
        self.assertEqual(len(chat_sessions.get(long)["messages"][0]["text"]), chat_sessions.MAX_TEXT)
        state.save_settings({"chat_history": False})
        self.assertIsNone(chat_sessions.record("dddddddd", "web", "q", "a"))
        self.assertIsNone(chat_sessions.get("dddddddd"))

    def test_a_damaged_file_is_skipped(self):
        chat_sessions.record("eeeeeeee", "web", "q", "a")
        (chat_sessions.folder() / "ffffffff.json").write_text("{nope", encoding="utf-8")
        self.assertEqual([item["id"] for item in chat_sessions.listing()], ["eeeeeeee"])

    def test_resume_gives_the_last_four_exchanges_to_the_model_as_local_memory(self):
        for index in range(6):
            chat_sessions.record("gggggggg", "desktop", f"question {index}", f"answer {index}", tools=["t ok"])
        self.assertEqual(chat_sessions.resume("gggggggg"), 4)
        recent = conversation.recent()
        self.assertEqual([item["user"] for item in recent][-4:], [f"question {i}" for i in range(2, 6)])
        self.assertTrue(all(item["brain"] == "local" for item in recent))
        self.assertEqual(conversation.context(cloud=True), "")  # never given to a cloud brain as history
        self.assertIn("question 5", conversation.context())
        self.assertIsNone(chat_sessions.resume("hhhhhhhh"))

    def test_delete_one_and_all(self):
        chat_sessions.record("iiiiiiii", "web", "q", "a")
        chat_sessions.record("jjjjjjjj", "web", "q", "a")
        self.assertTrue(chat_sessions.delete("iiiiiiii"))
        self.assertFalse(chat_sessions.delete("iiiiiiii"))
        self.assertEqual(chat_sessions.delete_all(), 1)
        self.assertEqual(chat_sessions.listing(), [])


class RouteTests(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server

        self.server = server
        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        for patch in (
            mock.patch.object(server, "LOCAL_TOKEN", token_file),
            mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
            mock.patch.object(server, "pc_locked", return_value=False),
            mock.patch.object(server, "ensure_ollama", return_value=None),
            mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.desk = TestClient(server.build_app(), client=("127.0.0.1", 50123))
        self.addCleanup(self.desk.close)
        session = self.desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]
        self.auth = {"Authorization": f"Bearer {session}"}

    def chat(self, text, chat_id=None, stream=True):
        def run_turn(command, language, session, speak, on_text=None, on_request=None, spoken=False):
            if on_request:
                on_request(state.CancelToken("phone"))
            return f"echo {command}", ["tool ok"], "", ""

        body = {"text": text, **({"chat_id": chat_id} if chat_id else {})}
        with mock.patch.object(self.server, "run_turn", side_effect=run_turn):
            return self.desk.post("/api/v1/chat/stream" if stream else "/api/v1/chat", json=body, headers=self.auth)

    def test_streamed_and_plain_chat_are_both_kept_under_the_clients_chat_id(self):
        self.chat("first", "aaaabbbb")
        self.chat("second", "aaaabbbb", stream=False)
        data = self.desk.get("/api/v1/chat/sessions/aaaabbbb", headers=self.auth).json()
        self.assertEqual([m["text"] for m in data["messages"]], ["first", "echo first", "second", "echo second"])
        listed = self.desk.get("/api/v1/chat/sessions", headers=self.auth).json()
        self.assertEqual((listed["enabled"], listed["sessions"][0]["id"], listed["sessions"][0]["count"]), (True, "aaaabbbb", 4))

    def test_reads_need_a_sign_in_and_unknown_chats_are_404(self):
        self.assertEqual(self.desk.get("/api/v1/chat/sessions").status_code, 401)
        self.assertEqual(self.desk.get("/api/v1/chat/sessions/aaaabbbb").status_code, 401)
        self.assertEqual(self.desk.get("/api/v1/chat/sessions/aaaabbbb", headers=self.auth).status_code, 404)

    def test_resume_seeds_memory_and_is_refused_while_busy(self):
        self.chat("remember the number 42", "ccccdddd")
        self.assertEqual(self.desk.post("/api/v1/chat/sessions/ccccdddd/resume", headers=self.auth).json(), {"ok": True, "remembered": 1})
        self.assertIn("remember the number 42", conversation.context())
        self.server._turn_lock.acquire()
        try:
            self.assertEqual(self.desk.post("/api/v1/chat/sessions/ccccdddd/resume", headers=self.auth).status_code, 409)
        finally:
            self.server._turn_lock.release()
        self.assertEqual(self.desk.post("/api/v1/chat/sessions/zzzzzzzz/resume", headers=self.auth).status_code, 404)
        self.assertEqual(self.desk.post("/api/v1/chat/sessions/ccccdddd/resume").status_code, 401)

    def test_delete_one_and_delete_all_need_this_pc_and_all_needs_confirmation(self):
        self.chat("one", "eeeeffff")
        self.chat("two", "gggghhhh")
        self.assertEqual(self.desk.post("/api/v1/chat/sessions/delete-all", json={}, headers=self.auth).status_code, 400)
        self.assertEqual(len(chat_sessions.listing()), 2)
        self.assertEqual(self.desk.post("/api/v1/chat/sessions/eeeeffff/delete", headers=self.auth).json()["deleted"], 1)
        done = self.desk.post("/api/v1/chat/sessions/delete-all", json={"confirmed": True}, headers=self.auth)
        self.assertEqual((done.status_code, done.json()["deleted"]), (200, 1))
        self.assertEqual(chat_sessions.listing(), [])

    def test_a_paired_phone_cannot_delete_history(self):
        from jarvis_core import permissions

        self.chat("keep me", "iiiijjjj")
        phone = permissions.Caller("phone", "791956b6a7bb", False)
        from jarvis_server import web

        with mock.patch.object(web, "caller", return_value=phone):
            self.assertEqual(self.desk.post("/api/v1/chat/sessions/iiiijjjj/delete", headers=self.auth).status_code, 403)
        self.assertEqual(len(chat_sessions.listing()), 1)

    def test_history_off_keeps_nothing_and_says_so(self):
        state.save_settings({"chat_history": False})
        self.chat("secret", "kkkkllll")
        listed = self.desk.get("/api/v1/chat/sessions", headers=self.auth).json()
        self.assertEqual((listed["enabled"], listed["sessions"]), (False, []))

    def test_a_failure_to_keep_never_breaks_the_reply(self):
        with mock.patch.object(chat_sessions, "record", side_effect=OSError("disk full")):
            response = self.chat("hello", "mmmmnnnn")
        self.assertEqual(json.loads(response.text.splitlines()[-1])["reply"], "echo hello")


class FolderIsNotFixedAtImport(IsolatedState):
    def test_the_folder_follows_the_data_folder_so_tests_never_touch_the_real_one(self):
        from pathlib import Path

        self.assertEqual(chat_sessions.folder(), state.ROOT / "chat_sessions")
        self.assertFalse(str(chat_sessions.folder()).lower().startswith(str(Path(self.REAL_ROOT)).lower()))
