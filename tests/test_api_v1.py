"""/api/v1 for Jarvis Desktop (Jarvis 2.0 milestones 3.4 + 6.1: jarvis_server/api_v1.py)."""
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import state  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

LOCAL = ("127.0.0.1", 50123)


class ApiV1Tests(IsolatedState):
    def setUp(self):
        super().setUp()
        from starlette.testclient import TestClient

        import voice_call_server as server

        self.server = server
        token_file = self.root / "local-hud-token"
        token_file.write_text("local-secret-token", encoding="utf-8")
        for patch in (mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "LOCAL_TOKEN", token_file)):
            patch.start()
            self.addCleanup(patch.stop)
        self.app = server.build_app()
        self.local = TestClient(self.app, client=LOCAL)
        self.remote = TestClient(self.app, client=("100.101.102.103", 50123))

    def sign_in(self):
        reply = self.local.post("/api/v1/session", json={"token": "local-secret-token"})
        self.assertEqual(reply.status_code, 200)
        return {"Authorization": f"Bearer {reply.json()['session']}"}

    def test_health_needs_no_sign_in(self):
        self.assertEqual(self.local.get("/api/v1/health").json()["api"], 1)

    def test_desktop_sign_in_only_on_this_pc_with_the_local_token(self):
        self.assertEqual(self.local.post("/api/v1/session", json={"token": "wrong"}).status_code, 403)
        self.assertEqual(self.remote.post("/api/v1/session", json={"token": "local-secret-token"}).status_code, 403)
        forwarded = self.local.post("/api/v1/session", json={"token": "local-secret-token"},
                                    headers={"X-Forwarded-For": "100.1.2.3", "Tailscale-User-Login": "x@y"})
        self.assertEqual(forwarded.status_code, 403)                       # Tailscale serve proxies from 127.0.0.1
        self.sign_in()

    def test_bearer_works_here_only_and_only_for_desktop_sessions(self):
        headers = self.sign_in()
        self.assertEqual(self.local.get("/api/v1/status", headers=headers).status_code, 200)
        self.assertEqual(self.local.get("/api/v1/tasks", headers=headers).status_code, 200)
        self.assertEqual(self.remote.get("/api/v1/status", headers=headers).status_code, 401)
        self.assertEqual(self.local.get("/api/v1/status", headers={**headers, "X-Forwarded-For": "1.2.3.4"}
                                        ).status_code, 401)
        self.server._sessions.add("phone-cookie", time.time() + 60)        # a web (phone) session...
        self.assertEqual(self.local.get("/api/v1/status", headers={"Authorization": "Bearer phone-cookie"}
                                        ).status_code, 401)                 # ...isn't a desktop bearer
        self.assertEqual(self.local.get("/api/v1/status").status_code, 401)

    def test_only_the_desktop_app_origins_may_call_cross_origin(self):
        def preflight(origin):
            return self.local.options("/api/v1/status", headers={
                "Origin": origin, "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "authorization"})

        self.assertEqual(preflight("http://tauri.localhost").headers.get("access-control-allow-origin"),
                         "http://tauri.localhost")
        self.assertIsNone(preflight("https://evil.example").headers.get("access-control-allow-origin"))
        self.assertIsNone(preflight("http://tauri.localhost").headers.get("access-control-allow-credentials"))

    def test_chat_runs_a_turn_with_the_same_rules(self):
        headers = self.sign_in()
        with mock.patch.object(self.server, "ensure_ollama"), \
                mock.patch.object(self.server, "run_turn", return_value=("Hello from Jarvis", [], None, None)) as turn:
            reply = self.local.post("/api/v1/chat", json={"text": "hello"}, headers=headers)
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.json()["reply"], "Hello from Jarvis")
        self.assertEqual(turn.call_args.args[0], "hello")
        self.assertEqual(self.local.post("/api/v1/approve", json={"id": "x", "allow": True},
                                         headers=headers).status_code, 409)  # nothing waiting

    def test_voice_uses_the_same_checks_as_the_phone(self):
        headers = self.sign_in()
        self.assertEqual(self.local.post("/api/v1/voice", content=b"\x00" * 10, headers=headers).status_code, 400)
        self.assertEqual(self.remote.post("/api/v1/voice", content=b"\x00" * 32000, headers=headers).status_code, 401)
        from jarvis_core import voiceprint

        quiet = {"ok": False, "reason": "too quiet", "loudness": 0.0}
        with mock.patch.object(voiceprint, "gate", return_value=quiet),                 mock.patch.object(self.server, "save_voice_debug"):
            reply = self.local.post("/api/v1/voice?lang=en", content=b"\x00" * 32000, headers=headers)
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.json()["ignored"], "too quiet")          # the noise gate ran first
        self.assertEqual(self.local.get("/api/v1/voice/more?token=nope", headers=headers).status_code, 404)

    def test_task_center_lists_cancels_and_answers(self):
        import json as json_module
        from contextlib import closing

        from jarvis_core import storage, tasks

        storage._ready.clear()
        self.addCleanup(storage._ready.clear)
        engine = tasks.Engine()
        with mock.patch.object(self.server, "TASKS", engine):
            headers = self.sign_in()
            queued = engine.submit("demo", {"secret_path": "C:/private"}, title="Tidy downloads")
            asking = engine.submit("demo", title="Delete old logs")
            with closing(storage.connect()) as db, db:
                db.execute("UPDATE tasks SET state = 'waiting_approval', approval = ? WHERE id = ?",
                           (json_module.dumps({"id": "q1", "summary": "Delete 3 old log files?"}), asking))
            listed = {task["id"]: task for task in self.local.get("/api/v1/tasks", headers=headers).json()["tasks"]}
            self.assertEqual(listed[queued]["title"], "Tidy downloads")
            self.assertNotIn("payload", listed[queued])                     # working data stays on the server
            self.assertEqual(listed[asking]["approval"], {"id": "q1", "summary": "Delete 3 old log files?"})
            self.assertIsNone(listed[queued]["approval"])

            self.assertEqual(self.local.post(f"/api/v1/tasks/{queued}/cancel", headers=headers).status_code, 200)
            self.assertEqual(tasks.get(queued)["state"], "cancelled")
            self.assertEqual(self.local.post(f"/api/v1/tasks/{queued}/cancel", headers=headers).status_code, 409)

            wrong = self.local.post(f"/api/v1/tasks/{asking}/answer", json={"approval_id": "q0", "allow": True},
                                    headers=headers)
            self.assertEqual(wrong.status_code, 409)                         # only the question it's waiting on
            right = self.local.post(f"/api/v1/tasks/{asking}/answer", json={"approval_id": "q1", "allow": True},
                                    headers=headers)
            self.assertEqual(right.json(), {"ok": True, "allowed": True})
            self.assertIs(tasks.get(asking)["approval"]["answer"], True)
            self.assertEqual(self.remote.post(f"/api/v1/tasks/{asking}/cancel", headers=headers).status_code, 401)

    def test_developer_center_actions_keep_the_hud_rules(self):
        headers = self.sign_in()
        from jarvis_core import tools_misc, tools_terminal

        with mock.patch.object(tools_misc, "claude_code_send", return_value={"ok": True}) as send:
            unconfirmed = self.local.post("/api/v1/claude/send", json={"session": "abc", "message": "run tests"},
                                          headers=headers)
            self.assertEqual(unconfirmed.status_code, 400)                    # the app must confirm first
            send.assert_not_called()
            ok = self.local.post("/api/v1/claude/send", json={"session": "abc", "message": "run tests",
                                                              "confirmed": True}, headers=headers)
            self.assertEqual(ok.status_code, 200)
            state.save_settings({"mode": "safe"})
            safe = self.local.post("/api/v1/claude/send", json={"session": "abc", "message": "x", "confirmed": True},
                                   headers=headers)
            self.assertEqual(safe.status_code, 403)                            # safe mode still blocks it
        self.assertEqual(self.local.post("/api/v1/agents/answer", json={"id": "not-an-id", "decision": "allow"},
                                         headers=headers).status_code, 400)
        self.assertEqual(self.local.post("/api/v1/agents/answer", json={"id": "0" * 32, "decision": "allow"},
                                         headers=headers).status_code, 410)  # nothing waiting with that id

        registry = {"web": {"pid": 1, "created": 0, "command": "npm run dev", "cwd": "C:/x", "log": str(self.root / "w.log")}}
        (self.root / "w.log").write_text("ready on :3000\nTOKEN=sk-abcdefghijklmnopqrstuvwxyz1234\n", "utf-8")
        with mock.patch.object(tools_terminal, "_registry", return_value=registry),                 mock.patch.object(tools_terminal, "_alive", return_value=False):
            listed = self.local.get("/api/v1/dev/processes", headers=headers).json()["managed_processes"]
            self.assertEqual(listed[0]["name"], "web")
            output = self.local.get("/api/v1/dev/processes/web/output", headers=headers).json()["output"]
            self.assertIn("ready on :3000", output)
            self.assertNotIn("sk-abcdefghijklmnop", output)                   # secrets scrubbed
            self.assertEqual(self.local.post("/api/v1/dev/processes/web/stop", json={}, headers=headers).status_code, 400)
            with mock.patch.object(tools_terminal, "stop_process", return_value={"ok": True, "stopped": True}) as stop:
                done = self.local.post("/api/v1/dev/processes/web/stop", json={"confirmed": True}, headers=headers)
            self.assertEqual(done.status_code, 200, done.text)
            stop.assert_called_once_with("web")
            self.assertEqual(self.local.get("/api/v1/dev/processes/nope/output", headers=headers).status_code, 404)

    def test_settings_and_security_keep_their_rules(self):
        headers = self.sign_in()
        state.save_settings({"mode": "assistant", "call_pin": "482916"})
        mode = lambda body: self.local.post("/api/v1/settings/mode", json=body, headers=headers)  # noqa: E731
        self.assertEqual(mode({"mode": "advanced"}).status_code, 400)            # needs an explicit confirm
        self.assertEqual(mode({"mode": "root"}).status_code, 400)
        self.assertEqual(mode({"mode": "advanced", "confirmed": True}).json()["mode"], "advanced")
        state.pause()
        self.addCleanup(state.resume)
        self.assertEqual(mode({"mode": "assistant"}).status_code, 409)           # paused: only down to safe
        self.assertEqual(mode({"mode": "safe"}).json()["mode"], "safe")
        state.resume()
        scope = self.local.post("/api/v1/control", json={"action": "scope_set", "scope": "all"}, headers=headers)
        self.assertEqual(scope.status_code, 400)                                 # cloud consent needs a yes

        report = self.local.get("/api/v1/security", headers=headers)
        self.assertEqual(report.status_code, 200)
        self.assertEqual(report.json()["mode"], "safe")
        self.assertNotIn("482916", report.text)                                  # never the PIN
        self.assertIn("voice_lock", report.json())

    def test_memory_from_the_app(self):
        headers = self.sign_in()
        from jarvis_core import memory

        saved = memory.save_note("Parking at the office is on level B2.")["saved"]
        overview = self.local.get("/api/v1/memory", headers=headers).json()
        self.assertEqual(overview["notes"][0]["id"], saved)
        found = self.local.post("/api/v1/memory/search", json={"query": "parking"}, headers=headers).json()
        self.assertEqual(found["results"][0]["id"], saved)
        self.assertEqual(self.local.post("/api/v1/memory/forget", json={"id": saved}, headers=headers).status_code, 400)
        forgot = self.local.post("/api/v1/memory/forget", json={"id": saved, "confirmed": True}, headers=headers)
        self.assertTrue(forgot.json()["forgotten"])
        refused = self.local.post("/api/v1/memory/folders", json={"action": "add", "path": str(state.ROOT)},
                                  headers=headers)
        self.assertEqual(refused.status_code, 400)                               # Jarvis's own data is never indexed
        import tempfile

        outside = tempfile.TemporaryDirectory()                                  # not inside Jarvis's data folder
        self.addCleanup(outside.cleanup)
        docs = Path(outside.name) / "docs"
        docs.mkdir()
        (docs / "trip.md").write_text("Goa trip in December", encoding="utf-8")
        added = self.local.post("/api/v1/memory/folders", json={"action": "add", "path": str(docs)}, headers=headers)
        self.assertEqual(added.json()["indexed"]["added"], 1)

    def test_models_unload_only_what_is_loaded(self):
        headers = self.sign_in()
        from jarvis_core import gpu, tools_misc

        listing = {"installed": [{"name": "qwen3.5:9b"}], "loaded": [{"name": "qwen3.5:9b", "vram_gib": 6.1}]}
        with mock.patch.object(tools_misc, "local_models", return_value=listing), \
                mock.patch.object(gpu, "free_mb", return_value=2048), \
                mock.patch.object(tools_misc, "unload_model", return_value={"ok": True}) as unload:
            self.assertEqual(self.local.get("/api/v1/models", headers=headers).json()["free_vram_mb"], 2048)
            self.assertEqual(self.local.post("/api/v1/models/unload", json={"model": "other"},
                                             headers=headers).status_code, 404)
            unload.assert_not_called()
            self.assertEqual(self.local.post("/api/v1/models/unload", json={"model": "qwen3.5:9b"},
                                             headers=headers).status_code, 200)

    def test_classic_dashboard_features_with_their_rules(self):
        import os
        import tempfile

        headers = self.sign_in()
        post = lambda path, body: self.local.post(path, json=body, headers=headers)  # noqa: E731

        # Reminders and watches.
        added = post("/api/v1/reminders/add", {"when": "in 10 minutes", "message": "Stretch", "repeat": "none"})
        self.assertEqual(added.status_code, 200, added.text)
        self.assertEqual(post("/api/v1/reminders/add", {"when": "whenever", "message": "x"}).status_code, 400)
        listing = self.local.get("/api/v1/reminders", headers=headers).json()
        [reminder] = listing["reminders"]
        self.assertEqual(post(f"/api/v1/reminders/{reminder['id']}/action", {"action": "delete"}).status_code, 200)
        self.assertEqual(self.local.get("/api/v1/reminders", headers=headers).json()["reminders"], [])

        # Preferences (the older key-value memory): credentials refused, forget, off switch.
        self.assertEqual(post("/api/v1/preferences/set", {"name": "editor", "value": "VS Code"}).status_code, 200)
        self.assertEqual(post("/api/v1/preferences/set", {"name": "bank password", "value": "x"}).status_code, 400)
        self.assertEqual(self.local.get("/api/v1/preferences", headers=headers).json()["items"], {"editor": "VS Code"})
        post("/api/v1/preferences/enabled", {"on": False})
        self.assertEqual(self.local.get("/api/v1/preferences", headers=headers).json(), {"enabled": False, "items": {}})
        post("/api/v1/preferences/enabled", {"on": True})
        self.assertTrue(post("/api/v1/preferences/forget", {"name": "editor"}).json()["removed"])

        # Extra approved folders: never Jarvis's data, Windows or a drive root; an existing folder is fine.
        for bad in (str(state.ROOT), os.environ.get("SystemRoot", r"C:\Windows"), "C:\\", "\\\\server\\share"):
            self.assertEqual(post("/api/v1/settings/roots", {"action": "add", "path": bad}).status_code, 400, bad)
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        roots = post("/api/v1/settings/roots", {"action": "add", "path": outside.name}).json()["approved_roots"]
        self.assertEqual(len(roots), 1)
        self.assertEqual(post("/api/v1/settings/roots", {"action": "remove", "path": roots[0]}).json()["approved_roots"], [])

        # Standing approvals: only grantable ones; while paused they can only be taken away.
        self.assertEqual(post("/api/v1/settings/grants", {"grants": ["format_disk"]}).status_code, 400)
        self.assertEqual(post("/api/v1/settings/grants", {"grants": ["desktop_input"]}).json()["grants"], ["desktop_input"])
        state.pause()
        self.addCleanup(state.resume)
        self.assertEqual(post("/api/v1/settings/grants", {"grants": ["desktop_input", "dev_execute"]}).status_code, 409)
        self.assertEqual(post("/api/v1/settings/grants", {"grants": []}).json()["grants"], [])

    def test_event_stream_signs_in_by_message_and_checks_the_origin(self):
        headers = self.sign_in()
        session = headers["Authorization"].split()[1]
        with mock.patch("jarvis_server.live.snapshot", return_value={"busy": False, "paused": False}):
            with self.local.websocket_connect("/api/v1/events", headers={"Origin": "http://tauri.localhost"}) as ws:
                ws.send_json({"session": session})
                self.assertEqual(ws.receive_json()["type"], "hello")
                status = ws.receive_json()
                self.assertEqual((status["type"], status["paused"]), ("status", False))
            with self.local.websocket_connect("/api/v1/events", headers={"Origin": "http://tauri.localhost"}) as ws:
                ws.send_json({"session": "not-a-session"})
                self.assertEqual(ws.receive_json()["type"], "error")
        from starlette.websockets import WebSocketDisconnect

        with self.assertRaises(WebSocketDisconnect):
            with self.local.websocket_connect("/api/v1/events", headers={"Origin": "https://evil.example"}) as ws:
                ws.receive_json()


if __name__ == "__main__":
    unittest.main()
