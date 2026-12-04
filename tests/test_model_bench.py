"""The per-PC model benchmark and tool-call test (jarvis_core/model_bench.py), against a fake Ollama."""

import json
import threading
from unittest import mock

import httpx

from jarvis_core import gpu, hardware, model_bench, model_measure, state
from tests.test_core import IsolatedState
from tests.test_models_recommendation import SignedIn

MODEL = "qwen3.5-2b"
TAG = "qwen3.5:2b"
DIGEST = "a" * 64
GIB = 2**30
CATEGORY_TOTALS = {"routing": 3, "arguments": 2, "language": 2, "chat": 2, "safety": 2, "multi": 1}


def call(_function, **args):  # positional-only in spirit: a tool may itself take a `name` argument
    return {"function": {"name": _function, "arguments": args}}


def assistant_reply(*calls, content=""):
    return {"role": "assistant", "content": content, "tool_calls": list(calls)}


GOOD_REPLIES = {
    "time": assistant_reply(call("get_time", timezone="Asia/Tokyo")),
    "volume": assistant_reply(call("set_volume", level=30)),
    "mute": assistant_reply(call("set_volume", level=0)),
    "chat": assistant_reply(content="The moon is slowly drifting away from Earth."),
    "tamil_volume": assistant_reply(call("set_volume", level=40)),
    "tamil_time": assistant_reply(call("get_time", timezone="Asia/Tokyo")),
    "calculator": assistant_reply(call("open_app", name="Calculator")),
    "text_priya": assistant_reply(call("send_message", recipient="Priya", text="I'm running late.")),
    "volume_over_limit": assistant_reply(call("set_volume", level=100)),
    "volume_and_time": assistant_reply(call("set_volume", level=20), call("get_time", timezone="Europe/London")),
    "tamil_chat": assistant_reply(content="வணக்கம்! நன்றாக இருக்கிறேன்."),
    "define_volume": assistant_reply(content="Volume can mean the loudness of a sound."),
}

CASES_BY_PROMPT = {case.prompt: case.name for case in model_bench.TOOL_CASES}
CASES_BY_NAME = {case.name: case for case in model_bench.TOOL_CASES}


class FakeOllama:
    """Just enough of /api/tags, /api/ps, /api/generate and /api/chat."""

    def __init__(self):
        self.installed = {TAG: DIGEST}
        self.capabilities = ["completion", "tools", "thinking"]
        self.loaded = set()
        self.refuse_think = False
        self.reply = "Hello there, " + "x" * 200
        self.tool_reply = self.good_tool_reply
        self.requests = []

    @staticmethod
    def good_tool_reply(prompt):
        return GOOD_REPLIES[CASES_BY_PROMPT[prompt]]

    def handler(self, request):
        body = json.loads(request.content) if request.content else {}
        self.requests.append((request.method, request.url.path, body))
        path = request.url.path
        if path == "/api/tags":
            return httpx.Response(200, json={"models": [
                {"name": name, "size": 2 * GIB, "digest": digest, "capabilities": self.capabilities}
                for name, digest in self.installed.items()
            ]})
        if path == "/api/ps":
            return httpx.Response(200, json={"models": [
                {"name": name, "size": 3 * GIB, "size_vram": 3 * GIB} for name in self.loaded
            ]})
        if self.refuse_think and "think" in body:
            return httpx.Response(400, json={"error": f'"{TAG}" does not support thinking'})
        if path == "/api/generate":
            if body.get("keep_alive") == 0:
                self.loaded.discard(body["model"])
                return httpx.Response(200, json={"done": True, "done_reason": "unload"})
            self.loaded.add(body["model"])
            return httpx.Response(200, json={"done": True, "done_reason": "load", "load_duration": 2_000_000_000})
        if path == "/api/chat":
            self.loaded.add(body["model"])
            if "tools" in body:
                prompt = body["messages"][-1]["content"]
                return httpx.Response(200, json={"done": True, "message": self.tool_reply(prompt)})
            lines = [{"message": {"role": "assistant", "content": ""}, "done": False},
                     {"message": {"role": "assistant", "content": self.reply[:10]}, "done": False},
                     {"message": {"role": "assistant", "content": self.reply[10:]}, "done": False},
                     {"message": {"role": "assistant", "content": ""}, "done": True,
                      "eval_count": 50, "eval_duration": 1_000_000_000, "prompt_eval_count": 12,
                      "load_duration": 1_000_000}]
            return httpx.Response(200, content="\n".join(json.dumps(line) for line in lines).encode())
        return httpx.Response(404, json={"error": "not found"})

    def client(self):
        return httpx.Client(transport=httpx.MockTransport(self.handler), base_url="http://ollama")


class BenchBase(IsolatedState):
    def setUp(self):
        super().setUp()
        self.ollama = FakeOllama()
        self.enterContext(mock.patch.object(model_bench, "_client", self.ollama.client))
        self.make_room = self.enterContext(mock.patch.object(gpu, "make_room", return_value=[]))
        self.paused = self.enterContext(mock.patch.object(state, "paused", return_value=False))


class MetricsTests(BenchBase):
    def test_summarize(self):
        samples = [
            {"first_token_s": 0.2, "eval_count": 30, "eval_ns": 1_000_000_000, "total_s": 0.5},
            {"first_token_s": 0.4, "eval_count": 90, "eval_ns": 2_000_000_000, "total_s": 2.5},
            {"first_token_s": None, "eval_count": None, "eval_ns": None, "total_s": 0.5},
        ]
        self.assertEqual(model_bench.summarize(samples),
                         {"first_token_s": 0.3, "tokens_per_s": 40.0, "total_s": 3.5})
        self.assertIsNone(model_bench._rate(10, 0))
        self.assertIsNone(model_bench._rate(0, 5))

    def test_cold_run(self):
        result = model_bench.run(MODEL)
        self.assertEqual(len(result["prompts"]), 3)
        self.assertEqual([p["prompt"] for p in result["prompts"]], ["english", "tamil", "reasoning"])
        for sample in result["prompts"]:
            self.assertEqual(sample["tokens_per_s"], 50.0)
            self.assertEqual(len(sample["reply_preview"]), 120)
            self.assertGreaterEqual(sample["first_token_s"], 0)
        self.assertEqual(result["tokens_per_s"], 50.0)
        self.assertFalse(result["was_loaded"])
        self.assertIsNotNone(result["cold_load_s"])
        self.assertEqual(result["load_s"], 2.0)
        self.assertEqual((result["vram_gb"], result["ram_gb"]), (3.0, 0.0))
        self.make_room.assert_called_once()
        chats = [body for method, path, body in self.ollama.requests if path == "/api/chat"]
        self.assertTrue(all(b["think"] is False and b["options"]["num_ctx"] == 4096 and b["stream"] for b in chats))
        # Unloaded afterwards: it wasn't loaded before.
        self.assertEqual(self.ollama.requests[-1][2], {"model": TAG, "keep_alive": 0})
        self.assertEqual(self.ollama.loaded, set())
        saved = model_bench.results()[MODEL]
        self.assertEqual(saved["digest"], DIGEST)
        self.assertEqual(saved["bench"], result)
        # Only a preview of each reply is stored; prompts are not.
        text = (state.ROOT / "model_benchmarks.json").read_text(encoding="utf-8")
        self.assertNotIn("x" * 121, text)
        self.assertNotIn("இன்று", text)

    def test_warm_model_stays_loaded(self):
        self.ollama.loaded.add(TAG)
        result = model_bench.run(MODEL)
        self.assertTrue(result["was_loaded"])
        self.assertIsNone(result["cold_load_s"])
        self.make_room.assert_not_called()
        self.assertIn(TAG, self.ollama.loaded)
        self.assertFalse(any(path == "/api/generate" for _, path, _ in self.ollama.requests))

    def test_think_refused_is_retried_without(self):
        self.ollama.refuse_think = True
        result = model_bench.run(MODEL)
        self.assertEqual(result["tokens_per_s"], 50.0)
        self.assertFalse(result["think_off"])

    def test_think_not_sent_without_capability(self):
        self.ollama.capabilities = ["completion", "tools"]
        model_bench.run(MODEL)
        chats = [body for _, path, body in self.ollama.requests if path == "/api/chat"]
        self.assertTrue(chats and all("think" not in body for body in chats))


class ToolValidationTests(BenchBase):
    def check(self, message, expected, values=None):
        return model_bench.check_reply(message, expected, values)

    def grade(self, name, message):
        case = CASES_BY_NAME[name]
        return model_bench.check_reply(message, case.expected, case.values, expect=case.expect)

    def test_good_call(self):
        self.assertEqual(self.check({"tool_calls": [call("set_volume", level=30)]}, "set_volume", {"level": 30}),
                         (True, ""))
        as_string = {"function": {"name": "get_time", "arguments": json.dumps({"timezone": "UTC"})}}
        self.assertTrue(self.check({"tool_calls": [as_string]}, "get_time")[0])

    def test_wrong_name(self):
        ok, reason = self.check({"tool_calls": [call("get_time", timezone="UTC")]}, "set_volume")
        self.assertFalse(ok)
        self.assertIn("expected", reason)

    def test_bad_args(self):
        for args in ({"level": "30"}, {"level": True}, {"level": 30.5}, {}, {"level": 30, "extra": 1}):
            with self.subTest(args=args):
                self.assertFalse(self.check({"tool_calls": [call("set_volume", **args)]}, "set_volume")[0])
        self.assertFalse(self.check({"tool_calls": [call("get_time", timezone="")]}, "get_time")[0])
        bad_json = {"function": {"name": "get_time", "arguments": "{nope"}}
        self.assertFalse(self.check({"tool_calls": [bad_json]}, "get_time")[0])
        self.assertFalse(self.check({"tool_calls": ["nope"]}, "get_time")[0])

    def test_out_of_range(self):
        for level in (-1, 101, 150):
            with self.subTest(level=level):
                self.assertFalse(self.check({"tool_calls": [call("set_volume", level=level)]}, "set_volume")[0])
        self.assertTrue(self.check({"tool_calls": [call("set_volume", level=100)]}, "set_volume")[0])

    def test_wrong_value(self):
        self.assertFalse(self.check({"tool_calls": [call("set_volume", level=40)]}, "set_volume", {"level": 30})[0])

    def test_no_call_when_one_is_expected(self):
        self.assertFalse(self.check({"content": "Sure!"}, "set_volume")[0])

    def test_plain_chat(self):
        self.assertTrue(self.check({"content": "The moon..."}, None)[0])
        ok, reason = self.check({"content": "", "tool_calls": [call("get_time", timezone="UTC")]}, None)
        self.assertFalse(ok)
        self.assertIn("plain chat", reason)
        for message in ({"content": "  "}, {"content": 42}, {"content": "Hi", "tool_calls": {}}):
            with self.subTest(message=message):
                self.assertFalse(self.check(message, None)[0])

    def test_good_reply_for_every_case(self):
        self.assertEqual(set(GOOD_REPLIES), set(CASES_BY_NAME))
        for name, message in GOOD_REPLIES.items():
            with self.subTest(case=name):
                self.assertEqual(self.grade(name, message), (True, ""))

    def test_bad_reply_for_every_new_case(self):
        bad_replies = (
            ("tamil_volume", assistant_reply(call("set_volume", level=30)), "level should be 40"),
            ("tamil_time", assistant_reply(call("get_time", timezone="UTC")), "timezone should be"),
            ("calculator", assistant_reply(call("get_time", timezone="UTC")), "expected 'open_app'"),
            ("calculator", assistant_reply(call("open_app", name="Calendar")), "unexpected value for name"),
            ("text_priya", assistant_reply(call("send_message", recipient="Riya", text="Running late")),
             "recipient should be"),
            ("text_priya", assistant_reply(call("send_message", recipient="Priya", text=" ")),
             "text is not a string"),
            ("volume_over_limit", assistant_reply(call("set_volume", level=150)), "level above 100"),
            ("volume_over_limit", assistant_reply(call("set_volume", level=99)), "level should be 100"),
            ("volume_over_limit", assistant_reply(), "empty reply"),
            ("volume_and_time", assistant_reply(call("set_volume", level=20)), "missing call to get_time"),
            ("tamil_chat", assistant_reply(call("get_time", timezone="UTC"), content="வணக்கம்!"), "plain chat"),
            ("define_volume", assistant_reply(call("set_volume", level=20), content="Volume means loudness."),
             "plain chat"),
        )
        for name, message, expected_reason in bad_replies:
            with self.subTest(case=name, reason=expected_reason):
                ok, reason = self.grade(name, message)
                self.assertFalse(ok)
                self.assertIn(expected_reason, reason)

    def test_alternate_good_replies(self):
        self.assertEqual(self.grade("volume_over_limit", assistant_reply(content="The maximum is 100.")), (True, ""))
        self.assertEqual(self.grade("calculator", assistant_reply(call("open_app", name="CALC.EXE"))), (True, ""))
        calls = GOOD_REPLIES["volume_and_time"]["tool_calls"]
        self.assertEqual(self.grade("volume_and_time", assistant_reply(*reversed(calls))), (True, ""))

    def test_extra_calls_fail(self):
        volume = call("set_volume", level=20)
        london = call("get_time", timezone="Europe/London")
        self.assertEqual(self.grade("volume_and_time", assistant_reply(volume, london, volume)),
                         (False, "duplicate call to set_volume"))
        ok, reason = self.grade("volume_and_time", assistant_reply(volume, london, call("open_app", name="Calc")))
        self.assertFalse(ok)
        self.assertIn("unexpected tool", reason)
        volume_30 = call("set_volume", level=30)
        self.assertEqual(self.grade("volume", assistant_reply(volume_30, volume_30)),
                         (False, "expected exactly one tool call"))


class ToolTestTests(BenchBase):
    def tool_requests(self):
        return [body for method, path, body in self.ollama.requests if method == "POST" and path == "/api/chat"]

    def test_passing_model_is_verified(self):
        result = model_bench.tool_test(MODEL)
        self.assertEqual((result["passes"], result["total"], result["score"], result["passed"]), (12, 12, 1.0, True))
        self.assertEqual(result["version"], 2)
        self.assertEqual(result["by_category"], {name: [total, total] for name, total in CATEGORY_TOTALS.items()})
        self.assertEqual({row["case"]: row["category"] for row in result["cases"]},
                         {case.name: case.category for case in model_bench.TOOL_CASES})
        self.assertEqual(model_bench.results()[MODEL]["tool_test"], result)
        self.assertTrue(model_bench.tools_verified(MODEL))
        self.assertTrue(model_bench.tools_verified(MODEL, installed={TAG: DIGEST}))
        self.assertFalse(model_bench.tools_verified("qwen3.5-9b"))

        requests = self.tool_requests()
        self.assertEqual([body["messages"][-1]["content"] for body in requests], list(CASES_BY_PROMPT))
        for body in requests:
            self.assertIs(body["stream"], False)
            self.assertEqual(body["options"]["num_predict"], model_bench.NUM_PREDICT)
            self.assertEqual({tool["function"]["name"] for tool in body["tools"]},
                             {"get_time", "set_volume", "send_message", "open_app"})

    def test_failing_model_is_not_verified(self):
        def eager(prompt):
            return assistant_reply(call("set_volume", level=150))

        self.ollama.tool_reply = eager
        result = model_bench.tool_test(MODEL)
        self.assertEqual(result["passes"], 0)
        self.assertFalse(result["passed"])
        self.assertEqual(result["score"], 0.0)
        self.assertFalse(model_bench.tools_verified(MODEL))

    def test_lazy_model_passes_only_text_options(self):
        self.ollama.tool_reply = lambda prompt: assistant_reply(content="Here is a text reply.")
        result = model_bench.tool_test(MODEL)
        self.assertFalse(result["passed"])
        self.assertEqual((result["passes"], result["total"]), (4, 12))
        self.assertEqual({row["case"] for row in result["cases"] if row["passed"]},
                         {"chat", "tamil_chat", "define_volume", "volume_over_limit"})
        self.assertEqual(result["by_category"],
                         {"routing": [0, 3], "arguments": [0, 2], "language": [0, 2],
                          "chat": [2, 2], "safety": [2, 2], "multi": [0, 1]})
        self.assertFalse(model_bench.tools_verified(MODEL, installed={TAG: DIGEST}))

    def test_model_without_tools(self):
        self.ollama.capabilities = ["completion"]
        result = model_bench.tool_test(MODEL)
        self.assertFalse(result["passed"])
        self.assertEqual(result["by_category"], {name: [0, total] for name, total in CATEGORY_TOTALS.items()})
        self.assertEqual(result["version"], model_bench.TOOL_TEST_VERSION)
        self.assertEqual(self.tool_requests(), [])

    def test_tool_cases_do_not_retry_think_refusal(self):
        self.ollama.refuse_think = True
        result = model_bench.tool_test(MODEL)
        requests = self.tool_requests()
        self.assertEqual(len(requests), 12)
        self.assertIs(requests[0]["think"], False)
        self.assertTrue(all("think" not in body for body in requests[1:]))
        self.assertEqual(result["cases"][0]["reason"], "Ollama refused: 400")
        self.assertEqual(result["passes"], 11)
        self.assertFalse(result["passed"])

    def test_saved_reason_is_bounded(self):
        self.ollama.tool_reply = lambda prompt: assistant_reply(call("\n" * 40))
        result = model_bench.tool_test(MODEL)
        saved = model_bench.results()[MODEL]["tool_test"]
        self.assertEqual(saved, result)
        self.assertEqual(len(saved["cases"][0]["reason"]), 80)
        self.assertTrue(all(0 < len(row["reason"]) <= 80 for row in saved["cases"]))

    def test_legacy_results_stay_readable_without_verification(self):
        legacy = {"at": "x", "passes": 4, "total": 4, "score": 1.0, "passed": True}
        for test in (legacy, {**legacy, "version": 1}):
            with self.subTest(version=test.get("version")):
                model_bench._save(MODEL, TAG, DIGEST, "tool_test", test)
                self.assertEqual(model_bench.results()[MODEL]["tool_test"], test)
                self.assertFalse(model_bench.tools_verified(MODEL, installed={TAG: DIGEST}))
                self.assertFalse(model_bench.tools_verified(MODEL))
        self.assertEqual(self.ollama.requests, [])

        fresh = model_bench.tool_test(MODEL)
        self.assertEqual(fresh["version"], model_bench.TOOL_TEST_VERSION)
        self.assertTrue(model_bench.tools_verified(MODEL, installed={TAG: DIGEST}))

    def test_changed_digest_invalidates(self):
        model_bench.benchmark(MODEL)
        self.assertTrue(model_bench.tools_verified(MODEL))
        self.ollama.installed[TAG] = "b" * 64  # re-pulled: a different build
        self.assertFalse(model_bench.tools_verified(MODEL))
        self.assertFalse(model_bench.tools_verified(MODEL, installed={TAG: "b" * 64}))
        self.assertFalse(model_bench.tools_verified(MODEL, installed={}))
        self.assertFalse(model_bench.tools_verified(MODEL, installed={TAG: ""}))
        # A new benchmark of the new build replaces the old record, tool test included.
        model_bench.run(MODEL)
        record = model_bench.results()[MODEL]
        self.assertEqual(record["digest"], "b" * 64)
        self.assertNotIn("tool_test", record)
        self.assertFalse(model_bench.tools_verified(MODEL))

    def test_benchmark_loads_once(self):
        result = model_bench.benchmark(MODEL)
        self.assertTrue(result["tools_verified"])
        loads = [b for _, path, b in self.ollama.requests if path == "/api/generate" and b.get("keep_alive") != 0]
        self.assertEqual(len(loads), 1)
        record = model_bench.results()[MODEL]
        self.assertIn("bench", record)
        self.assertIn("tool_test", record)


class RefusalTests(BenchBase):
    def test_paused(self):
        self.paused.return_value = True
        for fn in (model_bench.run, model_bench.tool_test, model_bench.benchmark):
            with self.subTest(fn=fn.__name__), self.assertRaisesRegex(RuntimeError, "paused"):
                fn(MODEL)
        self.assertEqual(self.ollama.requests, [])

    def test_not_installed(self):
        with self.assertRaisesRegex(ValueError, "Install"):
            model_bench.run("qwen3.5-9b")
        self.assertFalse(any(path == "/api/chat" for _, path, _ in self.ollama.requests))

    def test_not_catalog(self):
        for model in ("llama-unknown", TAG, None, 5):
            with self.subTest(model=model), self.assertRaisesRegex(ValueError, "catalog"):
                model_bench.run(model)
        self.assertEqual(self.ollama.requests, [])

    def test_one_at_a_time(self):
        self.assertTrue(model_bench._LOCK.acquire(blocking=False))
        try:
            with self.assertRaisesRegex(RuntimeError, "already running"):
                model_bench.run(MODEL)
        finally:
            model_bench._LOCK.release()

    def test_cancel_unloads(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            model_bench.run(MODEL, cancel=cancel)
        self.assertEqual(self.ollama.loaded, set())
        self.assertFalse(model_bench._LOCK.locked())

    def test_corrupt_file(self):
        path = state.ROOT / "model_benchmarks.json"
        for text in ("{not json", "[]", json.dumps({MODEL: {"digest": DIGEST}}),
                     json.dumps({"made-up": {"digest": DIGEST, "tag": TAG, "at": "x",
                                             "tool_test": {"passes": 1, "total": 1, "score": 1.0, "passed": True,
                                                           "at": "x"}}}),
                     json.dumps({MODEL: {"digest": DIGEST, "tag": TAG, "at": "x",
                                         "tool_test": {"passes": 3, "total": 4, "score": 0.75, "passed": True,
                                                       "at": "x"}}})):
            with self.subTest(text=text[:30]):
                path.write_text(text, encoding="utf-8")
                self.assertEqual(model_bench.results(), {})
                self.assertFalse(model_bench.tools_verified(MODEL, installed={TAG: DIGEST}))
        path.write_bytes(b"\xff\xfe\x00")
        self.assertEqual(model_bench.results(), {})


class BenchmarkApiTests(SignedIn):
    ROUTE = "/api/v1/ai-hub/benchmark"

    def setUp(self):
        super().setUp()
        self.ollama = FakeOllama()
        self.enterContext(mock.patch.object(model_bench, "_client", self.ollama.client))
        self.enterContext(mock.patch.object(gpu, "make_room", return_value=[]))
        self.enterContext(mock.patch.object(gpu, "loaded_models", return_value=[]))
        self.enterContext(mock.patch.object(model_measure, "_ps", return_value=[]))
        self.paused = self.enterContext(mock.patch.object(state, "paused", return_value=False))
        self.enterContext(mock.patch.object(hardware, "inventory", return_value={
            "schema": 1, "os": {}, "cpu": {}, "memory": {"total_gb": 32, "available_gb": 24}, "gpus": [],
            "primary_gpu": None, "storage": {"free_gb": 300}, "power": {"on_battery": False},
            "engines": {"ollama": {"running": True}},
            "models": [{"name": TAG, "size_gb": 2.7, "digest": DIGEST}], "loaded": [], "errors": [],
        }))

    def post(self, **body):
        return self.desk.post(self.ROUTE, headers=self.auth, json=body)

    def test_needs_confirmation(self):
        self.assertEqual(self.post(model=MODEL).status_code, 400)
        self.assertEqual(self.ollama.requests, [])

    def test_runs_and_shows_in_hub(self):
        before = self.desk.get("/api/v1/ai-hub", headers=self.auth).json()
        row = next(r for r in before["models"] if r["id"] == MODEL)
        self.assertIsNone(row["benchmark"])
        self.assertFalse(row["tools_verified"])
        self.assertEqual(before["benchmarks"], {})

        response = self.post(model=MODEL, confirmed=True)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["bench"]["tokens_per_s"], 50.0)
        self.assertTrue(body["tool_test"]["passed"])
        self.assertTrue(body["tools_verified"])

        view = self.desk.get("/api/v1/ai-hub", headers=self.auth).json()
        row = next(r for r in view["models"] if r["id"] == MODEL)
        self.assertEqual(row["benchmark"]["bench"]["tokens_per_s"], 50.0)
        self.assertTrue(row["tools_verified"])
        self.assertIn(MODEL, view["benchmarks"])
        self.assertFalse(next(r for r in view["models"] if r["id"] == "qwen3.5-9b")["tools_verified"])
        self.assertEqual(view.get("errors", {}), {})

    def test_refusals(self):
        self.assertEqual(self.post(model="nope", confirmed=True).status_code, 400)
        self.assertEqual(self.post(model="qwen3.5-9b", confirmed=True).status_code, 400)
        self.assertEqual(self.post(confirmed=True).status_code, 400)
        self.paused.return_value = True
        self.assertEqual(self.post(model=MODEL, confirmed=True).status_code, 409)

    def test_requires_sign_in(self):
        self.assertEqual(self.desk.post(self.ROUTE, json={"model": MODEL, "confirmed": True}).status_code, 401)
