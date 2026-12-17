"""Runner logic of scripts/verify_live.py with scripted input and a fake server. No real server, desktop or network."""
import datetime
import importlib.util
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("verify_live", ROOT / "scripts" / "verify_live.py")
vl = importlib.util.module_from_spec(_spec)
sys.modules["verify_live"] = vl
_spec.loader.exec_module(vl)

SECRET = "tok-" + "s3cr3t" * 8


class FakeReply:
    def __init__(self, body, status=200):
        self._raw = json.dumps(body).encode()
        self.status = status

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeServer:
    """Stands in for urlopen. Records requests; never opens a socket."""

    def __init__(self, healthy=True, accept_token=SECRET, reply="Dry run, nothing was done: would open Notepad"):
        self.healthy, self.accept_token, self.reply = healthy, accept_token, reply
        self.requests = []

    def __call__(self, req, timeout):
        path = req.full_url.split("127.0.0.1:8765")[1]
        body = json.loads(req.data) if req.data else None
        self.requests.append((req.get_method(), path, body, req.headers.get("Authorization")))
        if not self.healthy:
            raise urllib.error.URLError("refused")
        if path == "/api/v1/health":
            return FakeReply({"ok": True, "api": 1})
        if path == "/api/v1/session":
            if body.get("token") == self.accept_token:
                return FakeReply({"session": "sess-abc", "expires": 1})
            return FakeReply({"error": "Invalid local token."}, 403)
        if req.headers.get("Authorization") != "Bearer sess-abc":
            return FakeReply({"error": "no"}, 401)
        if path == "/api/v1/chat":
            return FakeReply({"reply": self.reply, "seconds": 0.4})
        if path == "/api/v1/security":
            return FakeReply({"audit": [{"channel": "mcp"}]})
        return FakeReply({}, 404)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.token = self.dir / "local-hud-token"
        self.token.write_text(SECRET, encoding="utf-8")

    def client(self, server=None):
        self.server = server or FakeServer()
        return vl.ServerClient(token_path=self.token, opener=self.server)

    def runner(self, steps, answers, client=None):
        queue = list(answers)
        self.out = io.StringIO()
        self.prompts = []
        self.sleeps = []

        def fake_input(prompt=""):
            self.prompts.append(prompt)
            if not queue:
                raise EOFError
            return queue.pop(0)

        ticks = iter(range(10 ** 6))
        clock = lambda: datetime.datetime(2026, 12, 16, 9, 0, next(ticks) % 60, tzinfo=datetime.timezone.utc)  # noqa: E731
        return vl.Runner(steps, client or self.client(), input_fn=fake_input, print_fn=lambda *a: self.out.write(" ".join(map(str, a)) + "\n"),
                         clock=clock, sleep_fn=self.sleeps.append, replay_fn=lambda: (True, "id stage ms\nabc received 0"),
                         page_dir=self.dir)

    def step(self, sid):
        return vl.steps_for([sid])[0]


class TestRunnerVerdicts(Base):
    def test_nothing_is_prefilled(self):
        r = self.runner(vl.steps_for(["IG"]), [])
        results = r.run()  # input ends immediately
        self.assertEqual(results, {})
        text = vl.render_report(r.steps, r.results, datetime.datetime(2026, 12, 16), {})
        self.assertNotIn("| PASS |", text)
        self.assertIn(f"NOT RUN {len(r.steps)}", text)

    def test_pass_fail_skip_recorded_with_note_and_time(self):
        r = self.runner(vl.steps_for(["IG"]), ["p", "stopped quickly", "f", "kept typing", "s", "no phone"])
        results = r.run()
        self.assertEqual([results[i].status for i in ("IG1", "IG2", "IG3")], [vl.PASS, vl.FAIL, vl.SKIPPED])
        self.assertEqual(results["IG2"].note, "kept typing")
        self.assertTrue(results["IG1"].when.startswith("2026-12-16T09:00:"))

    def test_fail_and_skip_need_a_note(self):
        r = self.runner([self.step("IG1")], ["f", "", "  ", "it did not stop"])
        self.assertEqual(r.run()["IG1"].note, "it did not stop")

    def test_invalid_answers_reprompt_and_never_default_to_pass(self):
        r = self.runner([self.step("IG1")], ["", "maybe", "x", "p", ""])
        self.assertEqual(r.run()["IG1"].status, vl.PASS)

    def test_quit_saves_earlier_and_leaves_rest_not_run(self):
        r = self.runner(vl.steps_for(["IG"]), ["p", "", "q"])
        results = r.run()
        self.assertEqual(set(results), {"IG1"})
        self.assertIn("NOT RUN", vl.render_report(r.steps, results, datetime.datetime(2026, 12, 16), {}))

    def test_on_result_called_after_each_step(self):
        seen = []
        r = self.runner(vl.steps_for(["IG"]), ["p", "", "p", "", "p", ""])
        r.on_result = lambda run: seen.append(len(run.results))
        r.run()
        self.assertEqual(seen, [1, 2, 3])


class TestServer(Base):
    def test_missing_server_skips_with_reason(self):
        r = self.runner([self.step("IC1")], [], client=self.client(FakeServer(healthy=False)))
        res = r.run()["IC1"]
        self.assertEqual(res.status, vl.SKIPPED)
        self.assertTrue(res.automatic)
        self.assertIn("could not reach", res.note)

    def test_missing_token_skips(self):
        self.token.unlink()
        r = self.runner([self.step("IC1")], [])
        res = r.run()["IC1"]
        self.assertEqual(res.status, vl.SKIPPED)
        self.assertIn("token file", res.note)

    def test_rejected_token_skips(self):
        self.token.write_text("wrong", encoding="utf-8")
        res = self.runner([self.step("IC1")], []).run()["IC1"]
        self.assertEqual(res.status, vl.SKIPPED)

    def test_token_never_printed_or_reported(self):
        r = self.runner([self.step("DR1")], ["y", "p", "saw nothing open"])
        r.run()
        report = vl.render_report(r.steps, r.results, datetime.datetime(2026, 12, 16), {})
        self.assertNotIn(SECRET, self.out.getvalue() + report + "".join(self.prompts))
        sent_session = [x for x in self.server.requests if x[1] == "/api/v1/session"]
        self.assertEqual(len(sent_session), 1)
        self.assertIsNone(sent_session[0][3])  # no bearer when signing in
        chat = [x for x in self.server.requests if x[1] == "/api/v1/chat"][0]
        self.assertEqual(chat[3], "Bearer sess-abc")
        self.assertEqual(chat[2]["text"], "dry run: open Notepad and type hello")
        self.assertIs(chat[2]["speak"], False)

    def test_scrub_removes_token_like_runs(self):
        self.assertNotIn("A" * 40, vl.scrub("x " + "A" * 40))
        self.assertLessEqual(len(vl.scrub("word " * 200)), vl.EXCERPT + 3)

    def test_chat_asks_first_and_decline_sends_nothing(self):
        r = self.runner([self.step("DR1")], ["n", "p", "did by hand"])
        res = r.run()["DR1"]
        self.assertEqual([x for x in self.server.requests if x[1] == "/api/v1/chat"], [])
        self.assertIn("by hand", res.evidence[0])

    def test_countdown_and_waits_use_sleep_fn(self):
        r = self.runner([self.step("IC6")], ["y", "p", "ok"])
        r.run()
        self.assertEqual(self.sleeps, [8, 20])  # no real waiting in tests

    def test_hint_is_not_a_verdict(self):
        r = self.runner([self.step("DR1")], ["y", "f", "a window opened"], client=self.client(FakeServer(reply="Opened Notepad")))
        res = r.run()["DR1"]
        self.assertEqual(res.status, vl.FAIL)
        self.assertTrue(any("does not mention" in e for e in res.evidence))

    def test_placeholder_number_filled_from_owner(self):
        r = self.runner([self.step("SA2")], ["y", "", "7", "y", "p", ""])
        r.run()
        texts = [x[2]["text"] for x in self.server.requests if x[1] == "/api/v1/chat"]
        self.assertEqual(texts, ["list the numbered controls on this window", "click number 7"])

    def test_security_hint(self):
        r = self.runner([self.step("MCP4")], ["y", "p", ""])
        res = r.run()["MCP4"]
        self.assertTrue(any("mentions 'mcp'" in e for e in res.evidence))


class TestNeeds(Base):
    def test_mcp_skipped_when_setting_off_and_question_asked_once(self):
        steps = vl.steps_for(["MCP2", "MCP3"])
        r = self.runner(steps, ["n"])
        results = r.run()
        self.assertEqual({k: v.status for k, v in results.items()}, {"MCP2": vl.SKIPPED, "MCP3": vl.SKIPPED})
        self.assertEqual(sum("mcp_server ON" in p for p in self.prompts), 1)
        self.assertIn("mcp_server", results["MCP2"].note)

    def test_mcp_prints_exact_config_when_on(self):
        r = self.runner([self.step("MCP1")], ["y", "", "p", "connected"])
        r.run()
        out = self.out.getvalue()
        self.assertIn("claude mcp add iris --", out)
        self.assertIn("-m jarvis_core.mcp_server", out)
        self.assertIn("[mcp_servers.iris]", out)
        self.assertIn('args = ["-m", "jarvis_core.mcp_server"]', out)

    def test_single_monitor_skips_multimonitor_step(self):
        r = self.runner([self.step("GM4")], ["y", "y", "n"])
        res = r.run()["GM4"]
        self.assertEqual(res.status, vl.SKIPPED)
        self.assertIn("two or more monitors", res.note)

    def test_guide_steps_skip_when_guide_mode_off(self):
        res = self.runner([self.step("GM1")], ["n"]).run()["GM1"]
        self.assertEqual(res.status, vl.SKIPPED)


class TestSpecialActions(Base):
    def test_password_page_is_local_and_has_password_input(self):
        path = vl.write_test_page(self.dir)
        html = path.read_text(encoding="utf-8")
        self.assertIn('type="password"', html)
        self.assertIn("Alpha Submit", html)
        self.assertNotIn("http://", html.replace("<!doctype", ""))
        self.assertNotIn("<form", html)  # nothing can be submitted anywhere

    def test_pw1_writes_page_and_prints_path(self):
        r = self.runner([self.step("PW1")], ["y", "p", ""])
        r.run()
        self.assertTrue((self.dir / vl.PAGE_NAME).exists())
        self.assertIn(vl.PAGE_NAME, self.out.getvalue())

    def test_replay_step_runs_injected_replay_only(self):
        r = self.runner([self.step("TL1")], ["p", ""])
        res = r.run()["TL1"]
        self.assertIn("abc received", self.out.getvalue())
        self.assertEqual(res.status, vl.PASS)

    def test_timeline_grep_hint(self):
        import os
        old = os.environ.get("IRIS_DATA_DIR")
        os.environ["IRIS_DATA_DIR"] = str(self.dir)
        self.addCleanup(lambda: os.environ.pop("IRIS_DATA_DIR") if old is None else os.environ.__setitem__("IRIS_DATA_DIR", old))
        (self.dir / "timeline.jsonl").write_text('{"id":"a","stages":[]}\n', encoding="utf-8")
        r = self.runner([self.step("TL2")], ["p", ""])
        r.sent.append("dry run: open notepad and type hello")
        r.run()
        self.assertIn("0 of 1", r.results["TL2"].evidence[0])


class TestReport(Base):
    def test_parity_requires_every_step_pass(self):
        steps = vl.steps_for(["IC"])
        res = {s.id: vl.Result(s.id, vl.PASS, "", "t") for s in steps}
        self.assertIn("may upgrade", vl.parity_summary(steps, res)[11][0])
        res["IC6"] = vl.Result("IC6", vl.SKIPPED, "n", "t")
        self.assertIn("incomplete", vl.parity_summary(steps, res)[11][0])
        res["IC6"] = vl.Result("IC6", vl.FAIL, "n", "t")
        self.assertIn("FAIL", vl.parity_summary(steps, res)[11][0])

    def test_report_labelled_and_escapes_pipes(self):
        res = {"IG1": vl.Result("IG1", vl.PASS, "a | b\nc", "2026-12-16T09:00:00+00:00")}
        text = vl.render_report(vl.steps_for(["IG1"]), res, datetime.datetime(2026, 12, 16), {"version": "2.0.0"})
        self.assertIn("Evidence class: live-human", text)
        self.assertIn("a \\| b c", text)
        self.assertIn("PASS 1", text)

    def test_every_step_maps_to_a_parity_row_and_ids_unique(self):
        steps = vl.steps_for()
        self.assertEqual(len({s.id for s in steps}), len(steps))
        self.assertTrue(all(s.rows for s in steps))
        sections = {s.section for s in steps}
        for needed in ("Input guard", "Instant commands", "Dry run", "Password box", "screen_act", "Guide mode", "MCP",
                       "Timeline", "App notes", "Linux (WSL)"):
            self.assertIn(needed, sections)

    def test_evidence_path_never_overwrites(self):
        when = datetime.datetime(2026, 12, 16, 9, 5)
        first = vl.evidence_path(when, self.dir)
        self.assertEqual(first.name, "LIVE_VERIFICATION_2026-12-16.md")
        first.write_text("x")
        self.assertEqual(vl.evidence_path(when, self.dir).name, "LIVE_VERIFICATION_2026-12-16_0905.md")

    def test_committed_template_is_current_and_blank(self):
        committed = vl.TEMPLATE_PATH.read_text(encoding="utf-8")
        self.assertEqual(committed.strip(), vl.template_text().strip())
        self.assertNotIn("| PASS |", committed)
        self.assertNotIn("| FAIL |", committed)

    def test_main_writes_evidence_file_and_quits_cleanly(self):
        old_input = __builtins__["input"] if isinstance(__builtins__, dict) else __builtins__.input

        def no_input(prompt=""):
            raise EOFError

        import builtins
        builtins.input = no_input
        self.addCleanup(lambda: setattr(builtins, "input", old_input))
        orig_client = vl.ServerClient
        vl.ServerClient = lambda: orig_client(token_path=self.token, opener=FakeServer(healthy=False))
        self.addCleanup(lambda: setattr(vl, "ServerClient", orig_client))
        buf = io.StringIO()
        old_out, sys.stdout = sys.stdout, buf
        try:
            code = vl.main(["--only", "IG", "--out", str(self.dir)])
        finally:
            sys.stdout = old_out
        self.assertEqual(code, 0)
        files = list(self.dir.glob("LIVE_VERIFICATION_*.md"))
        self.assertEqual(len(files), 1)
        self.assertNotIn("| PASS |", files[0].read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
