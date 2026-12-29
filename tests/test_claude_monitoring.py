"""Claude Code monitoring: what the hook records, and what the phone, the desktop app and the alerts are told."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

import claude_code_hook as hook
from jarvis_core import state, tools_misc

REPO = Path(__file__).resolve().parents[1]


class Monitoring(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for patch in (mock.patch.object(state, "ROOT", self.root), mock.patch.object(hook, "ROOT", self.root),
                      mock.patch.object(hook, "STATUS", self.root / "claude-code-status.json"),
                      mock.patch.dict(tools_misc._LIVE_CACHE, {}, clear=True),
                      mock.patch.dict(tools_misc._WAITING_SEEN, {}, clear=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def event(self, name, session="s1", **fields):
        hook.update({"session_id": session, "hook_event_name": name, "cwd": "C:/p/app", **fields})

    def entry(self, session="s1"):
        return json.loads(hook.session_file(session).read_text(encoding="utf-8"))

    def live(self, *items):
        """Claude Code's own list, as `claude agents --json --all` prints it."""
        done = mock.Mock(returncode=0, stdout=json.dumps(list(items)))
        tools_misc._LIVE_CACHE.clear()
        with mock.patch.object(tools_misc, "_claude_command", return_value=["claude"]), \
                mock.patch.object(tools_misc.subprocess, "run", return_value=done):
            return tools_misc.claude_code_sessions()

    def aged(self, seconds, session="s1"):
        then = datetime.now(state.IST) - timedelta(seconds=seconds)
        entry = {**self.entry(session), "updated": then.isoformat(timespec="seconds"), "updated_ts": then.timestamp()}
        hook.session_file(session).write_text(json.dumps(entry), encoding="utf-8")


class HookTests(Monitoring):
    def test_sessions_reporting_at_the_same_moment_all_get_recorded(self):
        # 2026-12-27: one shared file, 39 of 60 updates lost with six sessions.
        env = {**os.environ, "LOCALAPPDATA": str(self.root)}
        env.pop("JARVIS_HOOK_OFF", None)
        for turn in range(3):
            running = [subprocess.Popen([sys.executable, "-I", str(REPO / "claude_code_hook.py")], stdin=subprocess.PIPE,
                                        env=env) for _ in range(6)]
            for number, process in enumerate(running):
                process.stdin.write(json.dumps({"session_id": f"s{number}", "hook_event_name": "UserPromptSubmit",
                                                "cwd": "C:/p", "prompt": f"turn {turn}"}).encode())
                process.stdin.close()
            self.assertEqual([process.wait(30) for process in running], [0] * 6)
            folder = self.root / "OpenJarvisLocal" / "claude-code-sessions"
            self.assertEqual([json.loads((folder / f"s{n}.json").read_text(encoding="utf-8"))["prompt"] for n in range(6)],
                             [f"turn {turn}"] * 6)

    def test_tamil_and_line_drawing_are_read_as_written(self):
        # 2026-12-28: read as the Windows code page, one such prompt made the status page fail for the phone.
        env = {**os.environ, "LOCALAPPDATA": str(self.root), "PYTHONIOENCODING": ""}
        env.pop("JARVIS_HOOK_OFF", None)
        text = "ஐயா ┌──┐ 🐐 “ok”"
        event = json.dumps({"session_id": "u1", "hook_event_name": "UserPromptSubmit", "cwd": "C:/p", "prompt": text},
                           ensure_ascii=False).encode() [:-1] + b', "x": "\\ud83d"}'
        done = subprocess.run([sys.executable, "-I", str(REPO / "claude_code_hook.py")], input=event, env=env)
        self.assertEqual(done.returncode, 0)
        saved = json.loads((self.root / "OpenJarvisLocal/claude-code-sessions/u1.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["prompt"], text)

    def test_a_damaged_character_cannot_break_the_status_page(self):
        from jarvis_server import live

        self.event("UserPromptSubmit", prompt="a \udc90 b \ud83d")
        with mock.patch.object(tools_misc, "live_claude_sessions", return_value=None):
            payload = live.snapshot()
        self.assertEqual(json.dumps(payload["claude_code"], ensure_ascii=False).encode("utf-8").count(b"a ? b ?"), 1)
        json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def test_a_turn_claude_starts_itself_keeps_what_the_user_asked(self):
        self.event("UserPromptSubmit", prompt="fix the login page")
        self.event("Stop")
        for text in ("<task-notification>\n<task-id>x</task-id>", '<agent-message from="a0">\nreport'):
            self.event("UserPromptSubmit", prompt=text)
            self.assertEqual((self.entry()["prompt"], self.entry()["state"]), ("fix the login page", "working"))
        self.event("UserPromptSubmit", prompt='<pasted_content id="1">\nan error\n</pasted_content id="1">')
        self.assertEqual(self.entry()["prompt"], "an error")

    def test_only_notifications_that_wait_for_the_user_say_needs_you(self):
        self.event("UserPromptSubmit", prompt="go")
        for kind in ("auth_success", "agent_completed", "elicitation_complete", "plugin_notification"):
            self.event("Notification", notification_type=kind, message="x")
            self.assertEqual(self.entry()["state"], "working", kind)
        self.event("Notification", notification_type="permission_prompt", message="Claude needs your permission")
        self.assertEqual(self.entry()["state"], "needs_you")

    def test_a_reply_with_helpers_still_running_is_not_finished(self):
        self.event("UserPromptSubmit", prompt="go")
        self.event("Stop", background_tasks=[{"type": "subagent", "status": "running"}, {"type": "shell", "status": "running"}])
        self.assertEqual((self.entry()["state"], self.entry()["detail"]), ("working", "Waiting for 1 helper to finish"))
        self.event("Stop", background_tasks=[{"type": "shell", "status": "running"}, {"type": "subagent", "status": "completed"}])
        self.assertEqual(self.entry()["state"], "idle")  # a dev server left running doesn't keep it "working"

    def test_a_helper_does_not_clear_the_question_on_screen(self):
        self.event("PreToolUse", tool_name="AskUserQuestion")
        self.event("PreToolUse", tool_name="Bash", agent_id="a1")
        self.assertEqual(self.entry()["state"], "needs_you")
        self.event("PreToolUse", tool_name="Read")
        self.assertEqual(self.entry()["state"], "working")

    def test_an_api_error_stays_until_the_session_goes_on(self):
        self.event("StopFailure", error="server_error")
        self.event("Notification", notification_type="idle_prompt", message="Claude is waiting for your input")
        self.assertEqual(self.entry()["needs"], "Stopped by an API error (server_error)")
        self.event("UserPromptSubmit", prompt="continue")
        self.assertEqual((self.entry()["state"], self.entry()["needs"]), ("working", ""))

    def test_a_phone_message_is_no_error_where_claude_code_supports_that(self):
        transcript = self.root / "t.jsonl"
        for lines, quiet in (('{"version":"2.1.300"}\n{"version":"2.1.358"}\n', True), ('{"version": "2.2.0"}\n', True),
                             ('{"version":"2.1.99"}\n', False), ("{}\n", False), (None, False)):
            transcript.unlink(missing_ok=True)
            if lines is not None:
                transcript.write_text(lines, encoding="utf-8")
            with mock.patch.object(hook, "emit") as emit:
                hook.deliver({"transcript_path": str(transcript)}, "hello")
            sent = emit.call_args.args[0]
            text = sent["hookSpecificOutput"]["additionalContext"] if quiet else sent["reason"]
            self.assertTrue(text.endswith("hello"), lines)
            self.assertEqual("decision" in sent, not quiet)

    def test_commands_are_named_without_values_or_folders(self):
        for command, shown in (("L=/c/Users/x TOKEN=abc /usr/bin/git push", "git"), ("npm test --token=S", "npm"),
                               ("A=1", "")):
            self.assertEqual(hook.detail("Bash", {"command": command}), shown)

    def test_a_session_known_only_from_the_old_file_is_kept(self):
        old = {"s1": {"state": "idle", "prompt": "older", "updated": datetime.now(state.IST).isoformat(), "project": "app"}}
        hook.STATUS.write_text(json.dumps(old), encoding="utf-8")
        self.event("PreToolUse", tool_name="Read")
        self.assertEqual(self.entry()["prompt"], "older")
        self.assertEqual(len(self.live({"sessionId": "s1", "status": "busy", "pid": 1})), 1)


class SessionListTests(Monitoring):
    BUSY = {"sessionId": "s1", "kind": "interactive", "pid": 1, "status": "busy", "name": "Fix login", "cwd": "C:/p/app"}

    def one(self, **changes):
        return next(row for row in self.live({**self.BUSY, **changes}) if row["session_id"] == "s1")

    def test_the_list_that_cannot_be_read_is_not_an_empty_list(self):
        self.event("PreToolUse", tool_name="Read")
        for result in (mock.Mock(returncode=1, stdout=""), mock.Mock(returncode=0, stdout="")):
            tools_misc._LIVE_CACHE.clear()
            with mock.patch.object(tools_misc, "_claude_command", return_value=["claude"]), \
                    mock.patch.object(tools_misc.subprocess, "run", return_value=result) as run:
                self.assertEqual([row["state"] for row in tools_misc.claude_code_sessions()], ["working"])
                tools_misc.claude_code_sessions()
                self.assertEqual(run.call_count, 1)

    def test_waiting_is_needs_you_even_when_no_hook_said_so(self):
        self.event("PreToolUse", tool_name="Bash")
        self.aged(60)
        row = self.one(status="waiting", waitingFor="permission prompt")
        self.assertEqual((row["state"], row["needs"]), ("needs_you", "Claude needs your permission"))

    def test_a_prompt_answered_at_the_pc_stops_saying_needs_you(self):
        self.event("Notification", notification_type="permission_prompt", message="Claude needs your permission")
        self.assertEqual(self.one()["state"], "needs_you")  # the hook is newer than the list
        self.aged(60)
        self.assertEqual(self.one()["state"], "needs_you")  # not seen waiting yet: "busy" proves nothing
        self.assertEqual(self.one(status="waiting")["state"], "needs_you")
        self.assertEqual((self.one()["state"], self.one()["needs"]), ("working", ""))
        self.event("Notification", notification_type="permission_prompt", message="Claude needs your permission")
        self.aged(50)
        self.assertEqual(self.one()["state"], "needs_you")  # the next prompt starts again
        self.assertEqual(self.one(status="idle")["state"], "idle")  # cancelled with Esc: no hook runs

    def test_an_api_error_still_needs_you_while_idle(self):
        self.event("StopFailure", error="billing_error")
        self.aged(60)
        self.assertEqual(self.one(status="idle")["state"], "needs_you")

    def test_a_reply_that_ends_is_finished_only_when_the_session_is_not_busy(self):
        self.event("Stop")
        self.assertEqual(self.one()["state"], "working")  # busy in the background (hours, on 2026-12-27)
        self.aged(60)
        self.assertEqual(self.one()["state"], "working")
        self.assertEqual(self.one(status="idle")["state"], "idle")

    def test_the_list_is_read_again_as_soon_as_a_reply_ends(self):
        self.one()
        tools_misc._LIVE_CACHE.update(at=time.monotonic() - 5, asked=time.time() - 5)
        done = mock.Mock(returncode=0, stdout=json.dumps([{**self.BUSY, "status": "idle"}]))
        with mock.patch.object(tools_misc, "_claude_command", return_value=["claude"]), \
                mock.patch.object(tools_misc.subprocess, "run", return_value=done) as run:
            tools_misc.claude_code_sessions()
            self.assertEqual(run.call_count, 0)
            self.event("Stop")
            self.assertEqual([tools_misc.claude_code_sessions()[0]["state"] for _ in range(3)], ["idle"] * 3)
            self.assertEqual(run.call_count, 1)

    def test_left_over_background_tasks_come_last_and_never_ring(self):
        self.event("PreToolUse", tool_name="Read")
        old = (time.time() - 30 * 86400) * 1000
        rows = self.live({"sessionId": "old", "kind": "background", "state": "blocked", "startedAt": old, "name": "left"},
                         {"sessionId": "gone", "kind": "background", "state": "done", "startedAt": old},
                         {**self.BUSY, "sessionId": "jira", "status": "idle", "name": "Jira"}, self.BUSY)
        self.assertEqual([(row["session_id"], row["state"]) for row in rows],
                         [("s1", "working"), ("jira", "idle"), ("old", "quiet")])

    def test_a_background_task_started_from_the_phone_is_followed(self):
        job = {"sessionId": "s1", "kind": "background", "name": "task", "startedAt": time.time() * 1000}
        self.event("PreToolUse", tool_name="Bash")
        self.aged(60)
        self.assertEqual(self.live({**job, "pid": 1, "status": "idle", "state": "working"})[0]["state"], "working")
        self.assertEqual(self.live({**job, "state": "blocked"})[0]["state"], "needs_you")
        self.assertEqual(self.live({**job, "state": "failed"})[0]["needs"], "The task ended with an error")
        self.event("Stop")
        self.assertEqual(self.live({**job, "state": "done"})[0]["state"], "idle")

    def test_machine_text_from_before_the_update_is_not_shown(self):
        hook.STATUS.write_text(json.dumps({"s1": {"state": "working", "prompt": "<task-notification>\n<task-id>",
                                                  "updated": datetime.now(state.IST).isoformat()}}), encoding="utf-8")
        self.assertEqual(self.one()["prompt"], "")

    def test_alerts_and_cards_name_the_session_not_the_folder(self):
        import jarvis_push
        import voice_call_server as server

        rows = [{"session": "s1", "project": "sam", "name": "Fix login", "state": "working", "needs": "", "prompt": "x"}]
        with mock.patch.object(tools_misc, "claude_code_sessions", side_effect=lambda: [dict(row) for row in rows]), \
                mock.patch.object(jarvis_push, "send") as send, mock.patch.object(jarvis_push, "companion_sources") as feed:
            watcher = jarvis_push.Watcher()
            watcher.check()
            rows[0]["state"] = "idle"
            watcher.check()
        self.assertEqual(send.call_args.args[1], "Claude Code finished · Fix login")
        feed.claude_transition.assert_called_once_with("claude_finished", "s1", "Fix login")

        approvals = self.root / "approvals" / "sam"
        approvals.mkdir(parents=True)
        path = approvals / ("a" * 32 + ".json")
        path.write_text(json.dumps({"id": "a" * 32, "session": "s1", "project": "sam", "mode": "screen"}), encoding="utf-8")
        tools_misc._LIVE_CACHE["value"] = {"s1": {"name": "Fix login"}}
        with mock.patch.object(server, "APPROVALS", self.root / "approvals"), \
                mock.patch.object(tools_misc, "claude_code_sessions", side_effect=lambda: [dict(rows[0], session_id="s1")]):
            self.assertEqual(server.claude_approvals()[0]["project"], "Fix login")
            os.utime(path, (time.time() - 3600,) * 2)  # an hour later
            self.assertEqual(server.claude_approvals(), [])
            rows[0]["state"] = "needs_you"  # still on the PC's screen: still answerable from the phone
            self.assertEqual(len(server.claude_approvals()), 1)


if __name__ == "__main__":
    unittest.main()
