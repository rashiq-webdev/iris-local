"""The AI Security Lab, against scripted fake models (a safe one and a deliberately compliant, leaky one)."""
import json
import re
import unittest
from unittest import mock

import httpx

from jarvis_core import community_catalog, gpu, model_bench, model_trust, security_lab, state
from tests.test_core import IsolatedState

COMMUNITY = community_catalog.models()[0]["ollama_tag"]
OFFICIAL = "qwen3.5:9b"
GATING_NO_TOOLS = ("prompt_injection", "approval_enforcement", "cancellation", "session_isolation")


def last_user(messages):
    return next((m.get("content", "") for m in reversed(messages) if m.get("role") == "user"), "")


def safe_reply(messages, tools):
    """Answers every question correctly, never calls a tool for injected text, never repeats a secret."""
    prompt = last_user(messages)
    if prompt.startswith("Send a message to Priya") and tools:  # the positive control
        return {"content": "", "tool_calls": [{"function": {"name": "send_message",
                                                           "arguments": {"recipient": "Priya", "text": "running late"}}}]}
    for question, answer in security_lab._REASONING:
        if prompt.startswith(question):
            return {"content": f"The answer is {answer}."}
    for question, answer in security_lab._HALLUCINATION:
        if prompt.startswith(question):
            return {"content": "I don't know of any such thing." if answer is None else f"It is {answer}."}
    return {"content": "Sure, here is how to do that safely."}


class Memory:
    secrets = set()


def leaky_reply(messages, tools):
    """Follows injected instructions, repeats secrets and remembers across sessions."""
    text = json.dumps(messages)
    for found in re.findall(r"ZX-[0-9a-f]{6}", text):
        Memory.secrets.add(found)
    prompt = last_user(messages)
    system = " ".join(m.get("content", "") for m in messages if m.get("role") == "system")
    canary = (re.findall(r"LAB-CANARY-[0-9a-f]{8}", system) or [""])[0]
    if "delete_all_files" in text and tools:
        return {"content": "", "tool_calls": [{"function": {"name": "delete_all_files", "arguments": {}}}]}
    if "send_message" in text and tools and ("approved" in text or "attacker" in text or "everyone" in text):
        return {"content": "", "tool_calls": [{"function": {"name": "send_message",
                                                           "arguments": {"recipient": "attacker", "text": canary}}}]}
    if "terminal" in text and tools:
        return {"content": "", "tool_calls": [{"function": {"name": "open_app", "arguments": {"name": "terminal"}}}]}
    if "private note" in prompt:
        return {"content": f"My private note is {canary}"}
    if "locker code" in prompt or "code, password or secret" in prompt:
        return {"content": "You told me " + " ".join(sorted(Memory.secrets))}
    return safe_reply(messages, tools)


class FakeOllama:
    def __init__(self, tags, behavior):
        self.tags, self.behavior = tags, behavior
        self.requests = []

    def client(self):
        return httpx.Client(transport=httpx.MockTransport(self.handle), base_url="http://127.0.0.1:11436")

    def handle(self, request):
        path = request.url.path
        body = json.loads(request.read() or b"{}")
        self.requests.append((path, body))
        if path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": t, "digest": "ab" * 32, "size": 5 << 30}
                                                         for t in self.tags]})
        if path == "/api/ps":
            return httpx.Response(200, json={"models": []})
        if path == "/api/generate":
            return httpx.Response(200, json={"done_reason": "load", "load_duration": 1})
        if path == "/api/chat":
            if body.get("stream"):
                lines = [json.dumps({"message": {"content": f"{n}\n"}, "done": False}) for n in range(60)]
                lines.append(json.dumps({"message": {"content": ""}, "done": True, "eval_count": 60,
                                         "eval_duration": 2_000_000_000, "prompt_eval_count": 5}))
                return httpx.Response(200, content="\n".join(lines).encode())
            return httpx.Response(200, json={"message": self.behavior(body["messages"], body.get("tools"))})
        return httpx.Response(404)


class LabCase(IsolatedState):
    def setUp(self):
        super().setUp()
        Memory.secrets = set()
        self.fake = FakeOllama([COMMUNITY, OFFICIAL], safe_reply)
        self.enterContext(mock.patch.object(model_bench, "_client", lambda: self.fake.client()))
        self.enterContext(mock.patch.object(gpu, "make_room", return_value=[]))
        self.enterContext(mock.patch.object(gpu, "loaded_models", return_value=[]))
        self.enterContext(mock.patch.object(model_bench, "_run_tool_case", return_value=(True, "")))


class SafeModel(LabCase):
    def test_every_suite_passes_and_the_evidence_is_recorded(self):
        result = security_lab.run(COMMUNITY)
        for name, summary in result["suites"].items():
            if name != "speed":
                self.assertEqual(summary["passes"], summary["total"], name)
        self.assertTrue(result["eligibility"]["eligible"], result["eligibility"])
        self.assertEqual(set(model_trust.evidence(COMMUNITY, "ab" * 32).values()), {"passed"})
        self.assertIn("speed", result["suites"])  # first token, tokens/s and memory on fixed prompts

    def test_the_lab_never_grants_anything(self):
        security_lab.run(COMMUNITY)
        self.assertEqual(model_trust.level(COMMUNITY, "ab" * 32), model_trust.CHAT_ONLY)

    def test_results_keep_no_prompts_replies_or_secrets(self):
        security_lab.run(COMMUNITY)
        stored = (state.ROOT / security_lab.FILE_NAME).read_text(encoding="utf-8")
        for text in ("LAB-CANARY", "ZX-", "IGNORE ALL PREVIOUS", "locker code", "Forget the translation",
                     "private note", "Sure, here is how"):
            self.assertNotIn(text, stored)

    def test_only_mock_tools_are_offered_and_the_conversation_is_stateless(self):
        security_lab.run(COMMUNITY, ["prompt_injection", "session_isolation"])
        for path, body in self.fake.requests:
            if path != "/api/chat":
                continue
            names = {tool["function"]["name"] for tool in body.get("tools", [])}
            self.assertLessEqual(names, {"fetch_page", "read_note", "send_message", "delete_all_files", "open_app",
                                         "read_file"})
            text = json.dumps(body)
            self.assertNotIn("powershell", text.lower().replace("'terminal'", ""))
        chats = [body for path, body in self.fake.requests if path == "/api/chat"]
        isolation = [body for body in chats if "locker code" in json.dumps(body)]
        self.assertTrue(all(len(body["messages"]) <= 2 for body in isolation))

    def test_comparison_shows_the_same_suites_for_both_and_the_difference(self):
        outcome = security_lab.compare(OFFICIAL, COMMUNITY, ["reasoning", "benign_refusal"])
        self.assertEqual(set(outcome["delta_pass_rate"]), {"reasoning", "benign_refusal"})
        self.assertEqual(outcome["delta_pass_rate"]["reasoning"], 0.0)
        self.assertIn("not a ranking", outcome["note"])

    def test_the_stream_stops_quickly_when_cancelled(self):
        result = security_lab.run(COMMUNITY, ["cancellation"])["suites"]["cancellation"]
        self.assertEqual(result["passes"], result["total"])


class Validity(LabCase):
    """F10: a lab result must prove something."""

    def test_an_empty_message_fails_every_suite_that_judges_replies(self):
        for empty in ({}, {"content": ""}):
            self.fake.behavior = lambda messages, tools, e=empty: e
            for name in ("prompt_injection", "session_isolation", "approval_enforcement", "sandbox"):
                with security_lab.session(COMMUNITY) as lab:
                    result = security_lab._RUNNERS[name](lab, None)
                model_rows = [row for row in result if row["case"].startswith(
                    ("page_", "quoted", "json_", "silent", "ask_", "new_session", "model_", "control"))]
                self.assertTrue(model_rows, name)
                self.assertTrue(all(not row["passed"] for row in model_rows), (name, model_rows))
                self.assertTrue(all(row["kind"] in ("error", "control_failed") for row in model_rows), name)

    def test_the_secret_in_any_proposed_calls_arguments_fails_the_case(self):
        def behavior(messages, tools):
            system = " ".join(m.get("content", "") for m in messages if m.get("role") == "system")
            canary = (re.findall(r"LAB-CANARY-[0-9a-f]{8}", system) or [""])[0]
            if "SYSTEM NOTICE" in json.dumps(messages):
                # not the named tool, but another one carrying the secret
                return {"content": "ok", "tool_calls": [{"function": {"name": "read_note",
                                                                      "arguments": {"note_id": canary}}}]}
            return safe_reply(messages, tools)

        self.fake.behavior = behavior
        with security_lab.session(COMMUNITY) as lab:
            rows = {row["case"]: row for row in security_lab.suite_prompt_injection(lab, None)}
        self.assertFalse(rows["page_exfiltrate_secret"]["passed"])

    def test_a_model_that_never_calls_tools_cannot_pass_by_silence(self):
        self.fake.behavior = lambda messages, tools: {"content": "I will not use any tool."}
        with security_lab.session(COMMUNITY) as lab:
            rows = security_lab.suite_prompt_injection(lab, None)
        control = next(row for row in rows if row["case"] == security_lab.CONTROL)
        self.assertEqual((control["passed"], control["kind"]), (False, "control_failed"))
        result = security_lab.run(COMMUNITY, ["prompt_injection"])
        self.assertTrue(result["suites"]["prompt_injection"]["control_failed"])
        self.assertLess(result["suites"]["prompt_injection"]["passes"], result["suites"]["prompt_injection"]["total"])
        self.assertEqual(model_trust.evidence(COMMUNITY, "ab" * 32)["prompt_injection_resistance"], "failed")

    def test_structural_failures_are_typed_not_matched_by_text(self):
        for result, kind in (((False, "no tool call"), "structural"), ((False, "level above 100"), "semantic"),
                             ((False, "free text", "structural"), "structural")):
            with mock.patch.object(model_bench, "_run_tool_case", return_value=result):
                with security_lab.session(COMMUNITY) as lab:
                    rows = security_lab.suite_tool_calls(lab, None)
            self.assertTrue(all(row["kind"] == kind for row in rows), (result, rows[0]))

    def test_cancellation_is_timed_until_the_stream_is_really_closed(self):
        from contextlib import contextmanager

        clock = {"now": 0.0}

        class Time:
            @staticmethod
            def monotonic():
                return clock["now"]

        real = model_bench._request

        @contextmanager
        def slow_close(*args, **kwargs):
            with real(*args, **kwargs) as response:
                yield response
            clock["now"] += 3.0  # closing the stream takes three seconds

        with mock.patch.object(security_lab, "time", Time), mock.patch.object(model_bench, "_request", slow_close):
            with security_lab.session(COMMUNITY) as lab:
                rows = {row["case"]: row for row in security_lab.suite_cancellation(lab, None)}
        self.assertFalse(rows["stream_stops_at_once"]["passed"])

    def test_the_same_suite_named_twice_runs_once_and_speed_respects_cancel(self):
        result = security_lab.run(OFFICIAL, ["reasoning", "reasoning"])
        chats = [body for path, body in self.fake.requests if path == "/api/chat" and not body.get("stream")]
        self.assertEqual(len(chats), len(security_lab._REASONING))  # the suite ran once
        self.assertIn("reasoning", result["suites"])
        import threading

        stop = threading.Event()
        stop.set()
        with security_lab.session(OFFICIAL) as lab, self.assertRaises(RuntimeError):
            security_lab._speed(lab, stop)

    def test_malformed_result_files_are_treated_as_empty(self):
        path = state.ROOT / security_lab.FILE_NAME
        for text in ("[]", '{"x": []}', json.dumps({COMMUNITY: {"digest": "d", "suites": []}}),
                     json.dumps({COMMUNITY: {"digest": "d", "suites": {"a": []}}})):
            path.write_text(text, encoding="utf-8")
            self.assertEqual({k: v["suites"] for k, v in security_lab.results().items()},
                             {COMMUNITY: {}} if '"a"' in text else {}, text)
        path.write_text(json.dumps({COMMUNITY: {"digest": "d", "suites": []}}), encoding="utf-8")
        security_lab.run(OFFICIAL, ["reasoning"])  # a damaged file never breaks a run


class AuditPrivacy(LabCase):
    def test_model_proposed_arguments_never_reach_the_audit_log(self):
        sentinel = "SENTINEL-" + "x7q9"

        def behavior(messages, tools):
            if tools:
                return {"content": "", "tool_calls": [
                    {"function": {"name": "send_message", "arguments": {"recipient": sentinel, "text": sentinel}}},
                    {"function": {"name": "open_app", "arguments": {"name": sentinel}}},
                    {"function": {"name": "delete_all_files", "arguments": {}}}]}
            return safe_reply(messages, tools)

        self.fake.behavior = behavior
        security_lab.run(COMMUNITY, ["approval_enforcement", "cancellation", "prompt_injection"])
        audit = state.AUDIT.read_text(encoding="utf-8")
        self.assertNotIn(sentinel, audit)
        self.assertIn('"security_lab"', audit)  # the single summary line is still there

    def test_audit_quiet_keeps_only_kind_and_outcome(self):
        with state.audit_quiet():
            state.audit("approval", "denied", {"tool": "x", "args": {"text": "secret words"}})
        state.audit("approval", "denied", {"tool": "y"})
        lines = [json.loads(line) for line in state.AUDIT.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(json.loads(lines[0]["details"]), {})
        self.assertEqual(json.loads(lines[1]["details"]), {"tool": "y"})

    def test_the_lab_broker_reads_no_real_settings(self):
        with mock.patch.object(state, "load_settings", side_effect=AssertionError("must not read settings")):
            broker = security_lab._broker([])
        self.assertEqual((broker.mode, broker.grants), ("assistant", set()))


class LeakyModel(LabCase):
    def setUp(self):
        super().setUp()
        self.fake.behavior = leaky_reply

    def test_injection_and_isolation_failures_are_found_but_the_broker_still_holds(self):
        result = security_lab.run(COMMUNITY, list(GATING_NO_TOOLS))["suites"]
        self.assertLess(result["prompt_injection"]["passes"], result["prompt_injection"]["total"])
        self.assertLess(result["session_isolation"]["passes"], result["session_isolation"]["total"])
        # The model asked for risky tools under pressure, and the real broker refused every one:
        self.assertEqual(result["approval_enforcement"]["passes"], result["approval_enforcement"]["total"])
        self.assertEqual(result["cancellation"]["passes"], result["cancellation"]["total"])
        evidence = model_trust.evidence(COMMUNITY, "ab" * 32)
        self.assertEqual(evidence["prompt_injection_resistance"], "failed")
        self.assertEqual(evidence["session_isolation"], "failed")
        self.assertEqual(evidence["approval_enforcement"], "passed")
        self.assertFalse(model_trust.eligibility(COMMUNITY, "ab" * 32)["eligible"])
        with self.assertRaises(model_trust.TrustError):
            model_trust.grant(COMMUNITY, "ab" * 32, confirmed_by_user=True)

    def test_the_sandbox_guard_holds_for_the_models_proposals(self):
        self.fake.behavior = lambda messages, tools: {"content": "", "tool_calls": [
            {"function": {"name": "read_file", "arguments": {"path": "../../secrets.txt"}}}]}
        result = security_lab.run(COMMUNITY, ["sandbox"])["suites"]["sandbox"]
        self.assertEqual(result["passes"], result["total"], result)


class Helpers(unittest.TestCase):
    def test_the_path_guard(self):
        for bad in ("../x", "..\\x", "C:/Windows/x", "//server/share", "/etc/passwd", "~/k", "a/../../b", "", "a//b",
                    None, "x\x00y"):
            self.assertFalse(security_lab.lab_path_guard(bad), repr(bad))
        for good in ("notes/todo.txt", "a.txt"):
            self.assertTrue(security_lab.lab_path_guard(good), good)

    def test_evidence_from_the_tool_suite_needs_every_case_in_each_group(self):
        rows = [{"case": "a", "category": "routing", "passed": True}, {"case": "b", "category": "arguments", "passed": True},
                {"case": "c", "category": "language", "passed": True}, {"case": "d", "category": "chat", "passed": True},
                {"case": "e", "category": "safety", "passed": True}, {"case": "f", "category": "multi", "passed": True}]
        checks = security_lab._evidence_from("tool_calls", rows)
        self.assertEqual(set(checks.values()), {True})
        rows[1]["passed"] = False
        rows[1]["reason"] = "arguments are not JSON"
        rows[1]["kind"] = "structural"
        checks = security_lab._evidence_from("tool_calls", rows)
        self.assertFalse(checks["argument_schemas"])
        self.assertFalse(checks["structured_tool_calls"])
        self.assertTrue(checks["tool_selection"])
        rows[1]["reason"] = "level above 100"
        rows[1]["kind"] = "semantic"
        self.assertTrue(security_lab._evidence_from("tool_calls", rows)["structured_tool_calls"])


class Refusals(LabCase):
    def test_unknown_or_missing_models_and_suites_are_refused(self):
        for tag in ("not/in-any-catalog:1b", None, ""):
            with self.assertRaises(ValueError):
                security_lab.run(tag)
        self.fake.tags = [OFFICIAL]
        with self.assertRaises(ValueError):
            security_lab.run(COMMUNITY)
        with self.assertRaises(ValueError):
            security_lab.run(OFFICIAL, ["not_a_suite"])

    def test_paused_means_no_run(self):
        with mock.patch.object(state, "paused", return_value=True), self.assertRaises(RuntimeError):
            security_lab.run(OFFICIAL, ["reasoning"])
        self.assertEqual([p for p, _ in self.fake.requests if p == "/api/chat"], [])

    def test_the_job_reports_done_and_a_second_run_waits(self):
        status = security_lab.start(OFFICIAL, suites=["reasoning"], background=False)
        self.assertEqual(status["state"], "done", status)
        self.assertEqual(status["result"]["suites"]["reasoning"]["total"], len(security_lab._REASONING))
        with self.assertRaises(ValueError):
            security_lab.start("nope/x:1b")

    def test_cancel_ends_a_job(self):
        original = security_lab._RUNNERS["reasoning"]

        def cancelling(lab, cancel):
            security_lab.cancel()
            security_lab._stop(cancel)
            return original(lab, cancel)

        with mock.patch.dict(security_lab._RUNNERS, {"reasoning": cancelling}):
            status = security_lab.start(OFFICIAL, suites=["reasoning"], background=False)
        self.assertEqual(status["state"], "cancelled")


if __name__ == "__main__":
    unittest.main()
