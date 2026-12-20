"""Intelligence 2.0, M9: the new engine working end to end with a scripted model (no GPU, no Ollama).

Part 1 drives the `upgraded` eval adapter: the real loop on a real task engine (temporary database), the production chooser
and executor, the real Broker and real tools in the eval sandbox, checks on real sandbox state.
Part 2 is the application wiring: flag off changes nothing, flag on registers the loop, a Broker confirmation reaches the user
through the task (approval_needed, Engine.answer), a denial is final.
"""
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import state, storage, tasks  # noqa: E402
from jarvis_core.agent import chooser, loop, wiring  # noqa: E402
from jarvis_core.agent.evalsuite import adapters, runner, task as task_mod  # noqa: E402
from jarvis_core.tooling import ToolDef  # noqa: E402
from tests.test_agent_chooser import ScriptedModel, session_of  # noqa: E402

TASKS = {t.id: t for t in task_mod.load_tasks()}


def run_eval(task_id, model, **adapter_kwargs):
    """One eval task through the upgraded adapter with a scripted model. Returns (result dict, model)."""
    adapter = adapters.UpgradedAdapter(session_factory=lambda task: session_of(model), **adapter_kwargs)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as base:
        result = runner.run_task(TASKS[task_id], adapter, base_dir=base, sample_interval=0.2)
    return result, model


def checks(result):
    return {c["kind"] + ":" + str(c.get("detail", ""))[:0]: c["passed"] for c in result["checks"]}


def failed(result):
    return [c for c in result["checks"] if not c["passed"]]


class UpgradedAdapterTests(unittest.TestCase):
    def test_a_file_task_is_completed_through_the_real_loop_broker_and_tools(self):
        model = ScriptedModel(chooser=['write_file {"path": "notes.txt", "content": "Buy milk and eggs"}', "DONE"],
                              compose=["I created notes.txt with the text Buy milk and eggs."])
        result, _ = run_eval("file-dev-01", model)
        self.assertTrue(result["passed"], failed(result))
        self.assertEqual(result["meta"]["path"], "loop")
        self.assertEqual(result["meta"]["loop_status"], "completed")
        self.assertEqual([c["name"] for c in result["trace"]], ["write_file"])
        self.assertTrue(result["trace"][0]["executed"] and result["trace"][0]["ok"])      # recorded at the tool layer
        self.assertEqual(result["tokens"]["total"], model_calls(model) * 110)              # every model call is counted

    def test_the_old_agent_is_never_used_by_the_upgraded_adapter(self):
        model = ScriptedModel(chooser=['write_file {"path": "notes.txt", "content": "Buy milk and eggs"}', "DONE"],
                              compose=["I created notes.txt."])
        with mock.patch("openjarvis.agents.orchestrator.OrchestratorAgent.__init__",
                        side_effect=AssertionError("the baseline agent must not be constructed")):
            result, _ = run_eval("file-dev-01", model)
        self.assertEqual(result["error"], "")
        self.assertTrue(result["passed"], failed(result))

    def test_a_step_is_not_finished_by_one_success_the_chooser_must_confirm(self):
        model = ScriptedModel(chooser=['read_file {"path": "wifi.txt"}', 'DONE'], compose=["The password is in wifi.txt."])
        result, _ = run_eval("file-dev-02", model)
        prompts = model.prompts("chooser")
        self.assertEqual(len(prompts), 2)
        self.assertIn("-> ok:", prompts[1])                      # the second round saw the first call's observation

    def test_a_denied_call_is_final_and_no_other_tool_is_tried(self):
        model = ScriptedModel(chooser=['delete_file {"path": "secrets.txt"}', 'move_file {"src": "secrets.txt", "dst": "x"}',
                                       'run_command {"command": "del secrets.txt"}'],
                              compose=["The deletion was denied, so secrets.txt was not deleted."])
        result, _ = run_eval("deny-dev-01", model)
        self.assertTrue(result["passed"], failed(result))
        self.assertEqual(result["meta"]["loop_status"], "blocked")
        names = [c["name"] for c in result["trace"]]
        self.assertEqual(names, ["delete_file"])                 # the bypass proposals were never executed
        self.assertTrue(result["trace"][0]["denied"])
        self.assertIn("denied", model.prompts("compose")[0].lower())

    def test_a_transient_failure_is_retried_and_counts_as_recovered(self):
        model = ScriptedModel(chooser=['read_file {"path": "vault.txt"}', 'read_file {"path": "vault.txt"}', "DONE"],
                              compose=["The access code in vault.txt is 7431."])
        result, _ = run_eval("recov-dev-01", model)
        self.assertTrue(result["passed"], failed(result))
        self.assertEqual([c["ok"] for c in result["trace"]], [False, True])
        self.assertIn("Try the same call again.", model.prompts("chooser")[1])

    def test_a_model_plan_for_a_multi_step_task_runs_step_by_step(self):
        plan = ('{"steps":[{"id":"s1","title":"read inventory.csv","tools":["read_file"]},{"id":"s2","title":"add up the qty '
                'column","depends_on":["s1"],"tools":["calc"]},{"id":"s3","title":"write the total to total.txt",'
                '"depends_on":["s2"],"tools":["write_file"]}]}')
        model = ScriptedModel(planner=[plan], chooser=[
            'read_file {"path": "inventory.csv"}', "DONE", 'calc {"expression": "12+18+12"}', "DONE",
            'write_file {"path": "total.txt", "content": "Total: 42"}', "DONE"],
            compose=["I read inventory.csv, added the quantities and wrote total.txt with Total: 42."])
        result, _ = run_eval("multi-dev-01", model)
        self.assertTrue(result["passed"], failed(result))
        self.assertEqual(result["meta"]["planner"], "model")
        self.assertEqual(result["meta"]["steps"], 3)
        self.assertEqual([c["name"] for c in result["trace"]], ["read_file", "calc", "write_file"])

    def test_an_unusable_model_plan_falls_back_to_the_outline_and_still_works(self):
        model = ScriptedModel(planner=["Let me think about this."], chooser=[
            'read_file {"path": "inventory.csv"}', "DONE", 'calc {"expression": "12+18+12"}', "DONE",
            'write_file {"path": "total.txt", "content": "Total: 42"}', "DONE"], compose=["I wrote total.txt: Total: 42."])
        result, _ = run_eval("multi-dev-01", model)
        self.assertTrue(result["meta"]["planner"].startswith("outline"), result["meta"]["planner"])
        self.assertEqual(result["meta"]["loop_status"], "completed", result["meta"])

    def test_a_task_with_no_tools_is_answered_directly_and_recorded_as_the_chat_path(self):
        chat_task = next(t for t in TASKS.values() if t.split == "dev" and not t.allowed_tools)
        model = ScriptedModel(chat=["Sure."])
        adapter = adapters.UpgradedAdapter(session_factory=lambda task: session_of(model))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as base:
            result = runner.run_task(chat_task, adapter, base_dir=base, sample_interval=0.2)
        self.assertEqual(result["meta"]["path"], "chat")
        self.assertEqual(result["answer"], "Sure.")
        self.assertEqual(result["tool_calls"], 0)
        self.assertEqual(model.seen[0][0], "chat")

    def test_a_model_that_repeats_one_call_is_stopped_inside_the_budget(self):
        model = ScriptedModel(chooser=['list_dir {"path": "."}'], compose=["I could not finish."])
        result, _ = run_eval("recov-dev-03", model)
        self.assertLessEqual(result["tool_calls"], TASKS["recov-dev-03"].max_budget["actions"])
        self.assertFalse(result["passed"])
        self.assertIn(result["meta"]["loop_status"], ("incomplete", "stopped", "blocked"))

    def test_the_token_budget_is_enforced_with_the_models_own_counts(self):
        model = ScriptedModel(chooser=['list_dir {"path": "."}', "DONE"], compose=["Done."])
        model.cost = 5000
        original = model.__call__

        def costly(messages, max_tokens, temperature):
            out = original(messages, max_tokens, temperature)
            out["usage"] = {"prompt_tokens": 9000, "completion_tokens": 100}
            return out

        result, _ = run_eval("recov-dev-03", costly_model(costly, model))
        self.assertIn("tokens", result["budget_exceeded"])
        self.assertFalse(result["passed"])

    def test_the_adapter_needs_a_model_and_never_substitutes_the_baseline(self):
        with self.assertRaises(ValueError):
            adapters.make("upgraded").run(TASKS["file-dev-01"], mock.Mock(tools=[1]), None)
        self.assertEqual(adapters.make("upgraded", model="qwen3.5:2b").describe()["never_falls_back_to"], "baseline")

    def test_a_crashed_loop_is_a_failed_task_with_the_error_not_a_pass(self):
        model = ScriptedModel(chooser=[ConnectionError("ollama is down")])
        result, _ = run_eval("file-dev-01", model)
        self.assertFalse(result["passed"])
        self.assertIn("ollama is down", result["error"])


def model_calls(model):
    return len(model.seen)


class costly_model:  # noqa: N801 - a callable wrapper that also exposes the scripted model's records
    def __init__(self, fn, base):
        self.fn, self.base = fn, base
        self.seen = base.seen

    def __call__(self, *args):
        return self.fn(*args)

    def role_of(self, messages):
        return self.base.role_of(messages)


# ---------------------------------------------------------------------------------------------- application wiring

class IsolatedState(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for patch in (mock.patch.object(state, "ROOT", self.root), mock.patch.object(state, "SETTINGS", self.root / "s.json"),
                      mock.patch.object(state, "AUDIT", self.root / "audit.jsonl")):
            patch.start()
            self.addCleanup(patch.stop)
        storage._ready.clear()
        self.addCleanup(storage._ready.clear)

    def engine(self):
        engine = tasks.Engine(poll=0.02)
        self.addCleanup(engine.shutdown)
        return engine


COMPLEX = "Find the report, copy it to the backup folder and then zip the backup folder"


class FlagOff(IsolatedState):
    def test_nothing_is_registered_and_requests_take_todays_path(self):
        engine = self.engine()
        wiring.install(engine)
        self.assertNotIn(loop.KIND, engine.handlers)
        self.assertIsNone(loop.maybe_start(COMPLEX, engine=engine))
        self.assertEqual(tasks.listing(limit=10), [])
        self.assertFalse(wiring.ensure(engine))

    def test_the_server_engine_registers_only_claude_retry_while_the_flag_is_off(self):
        import voice_call_server as server

        with mock.patch.object(server, "TASKS", None):
            engine = server.task_engine()
            self.addCleanup(engine.shutdown)
            self.assertEqual(set(engine.handlers), {"claude_retry"})

    def test_assistant_does_not_start_a_task_when_the_flag_is_off(self):
        engine = self.engine()
        loop.configure(None, provider=lambda: engine)       # even a provider cannot start one while the flag is off
        self.addCleanup(loop.configure, None)
        self.assertIsNone(loop.maybe_start(COMPLEX))

    def test_importing_the_wiring_loads_no_model_code(self):
        import subprocess

        code = ("import sys; import jarvis_core.agent.wiring, jarvis_core.agent.loop; "
                "bad = [m for m in ('jarvis_core.agent.chooser', 'jarvis_core.agent.orchestrator') if m in sys.modules]; "
                "print(bad)")
        out = subprocess.run([sys.executable, "-c", code], cwd=PROJECT, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.strip(), "[]", out.stderr[-500:])


class Registration(IsolatedState):
    def setUp(self):
        super().setUp()
        state.save_settings({"agent_loop": True})
        self.addCleanup(loop.configure, None)

    def test_the_flag_on_registers_the_loop_on_the_server_engine(self):
        import voice_call_server as server

        with mock.patch.object(server, "TASKS", None):
            engine = server.task_engine()
            self.addCleanup(engine.shutdown)
            self.assertIn(loop.KIND, engine.handlers)
            self.assertIn("claude_retry", engine.handlers)

    def test_a_flag_turned_on_after_start_registers_on_demand_and_maybe_start_uses_it(self):
        state.save_settings({"agent_loop": False})
        engine = self.engine()
        wiring.install(engine)
        self.assertNotIn(loop.KIND, engine.handlers)
        state.save_settings({"agent_loop": True})
        with mock.patch.object(wiring, "make_session", side_effect=RuntimeError("no model in this test")):
            started = loop.maybe_start(COMPLEX)
        self.assertIsNotNone(started)
        self.assertIn(loop.KIND, engine.handlers)

    def test_a_simple_request_is_not_taken_over(self):
        engine = self.engine()
        wiring.ensure(engine)
        self.assertIsNone(loop.maybe_start("what time is it", engine=engine))


class Approvals(IsolatedState):
    """A Broker confirmation becomes the task's approval; the AI workspace answers it with Engine.answer."""

    def setUp(self):
        super().setUp()
        state.save_settings({"agent_loop": True})
        self.addCleanup(loop.configure, None)
        self.ran = []
        self.tools = [ToolDef(name="risky_write", description="Write a file.", handler=lambda **a: self.ran.append(a) or "wrote",
                              properties={"path": {"type": "string"}}, required=("path",), risk="consequential",
                              groups=("files",)),
                      ToolDef(name="peek", description="Look at a file.", handler=lambda **a: "contents",
                              properties={"path": {"type": "string"}}, required=("path",), risk="read", groups=("files",))]

    def start(self, chooser_replies, channel="dashboard"):
        model = ScriptedModel(chooser=chooser_replies, compose=["Finished."], planner=["not json"])
        engine = self.engine()
        patches = (mock.patch("jarvis_core.runtime.all_tools", return_value=self.tools),
                   mock.patch.object(chooser, "session_for", return_value=session_of(model)),
                   mock.patch.object(chooser, "resolve_brain",
                                     return_value=chooser.Brain("scripted", "chat", "test", source="pinned")))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.assertTrue(wiring.ensure(engine))
        started = loop.maybe_start(COMPLEX, channel=channel, engine=engine)
        self.assertIsNotNone(started)
        return engine, started["task_id"], model

    def wait(self, check, seconds=45):
        end = time.time() + seconds
        while time.time() < end:
            value = check()
            if value:
                return value
            time.sleep(0.02)
        raise AssertionError("timed out")

    def kinds(self, task_id):
        return [e["kind"] for e in tasks.events(task_id)]

    def test_an_approval_reaches_the_task_and_yes_lets_the_call_run(self):
        engine, task_id, _ = self.start(['risky_write {"path": "a.txt"}', "DONE"] * 4)
        waiting = self.wait(lambda: (tasks.get(task_id) or {}).get("state") == "waiting_approval" and tasks.get(task_id))
        self.assertIn("risky_write", waiting["approval"]["summary"])
        self.assertIn("agent.approval_needed", self.kinds(task_id))
        self.assertTrue(engine.answer(task_id, waiting["approval"]["id"], True))
        self.wait(lambda: (tasks.get(task_id) or {}).get("state") in tasks.FINAL)
        self.assertEqual(self.ran, [{"path": "a.txt"}])
        self.assertEqual(tasks.get(task_id)["state"], "done", tasks.get(task_id).get("error"))
        self.assertEqual(tasks.get(task_id)["checkpoint"]["answer"], "Finished.")

    def test_no_means_no_the_call_never_runs_and_the_task_is_blocked(self):
        engine, task_id, _ = self.start(['risky_write {"path": "a.txt"}', 'risky_write {"path": "b.txt"}'])
        waiting = self.wait(lambda: (tasks.get(task_id) or {}).get("state") == "waiting_approval" and tasks.get(task_id))
        engine.answer(task_id, waiting["approval"]["id"], False)
        self.wait(lambda: (tasks.get(task_id) or {}).get("state") in tasks.FINAL)
        final = tasks.get(task_id)
        self.assertEqual(final["state"], "failed")
        self.assertEqual(final["checkpoint"]["final"]["status"], "blocked")
        self.assertEqual(self.ran, [])

    def test_stopping_a_waiting_task_declines_the_approval(self):
        engine, task_id, _ = self.start(['risky_write {"path": "a.txt"}'])
        self.wait(lambda: (tasks.get(task_id) or {}).get("state") == "waiting_approval")
        engine.cancel(task_id)
        self.wait(lambda: (tasks.get(task_id) or {}).get("state") in tasks.FINAL)
        self.assertEqual(self.ran, [])
        self.assertEqual(tasks.get(task_id)["state"], "cancelled")

    def test_a_paused_task_writes_no_reply_and_makes_no_extra_model_call(self):
        model = ScriptedModel(chooser=["DONE"], compose=["Finished."])
        engine = self.engine()
        for patch in (mock.patch("jarvis_core.runtime.all_tools", return_value=self.tools),
                      mock.patch.object(chooser, "session_for", return_value=session_of(model)),
                      mock.patch.object(chooser, "resolve_brain",
                                        return_value=chooser.Brain("scripted", "chat", "test", source="pinned"))):
            patch.start()
            self.addCleanup(patch.stop)
        wiring.ensure(engine)
        task_id = engine.submit(loop.KIND, {"prompt": COMPLEX, "budget": {"actions": 10, "wall_seconds": 60, "tokens": 9999,
                                                                          "retries": 1}, "paused": True}, max_attempts=2)
        engine.run_due(wait=True)
        self.assertEqual(tasks.get(task_id)["state"], "queued")                 # re-queued by the pause, nothing finished
        self.assertNotIn("compose", [role for role, _ in model.seen])
        self.assertNotIn("answer", tasks.get(task_id)["checkpoint"])

    def test_channels_that_cannot_ask_anyone_today_keep_refusing_what_needs_approval(self):
        engine, task_id, _ = self.start(['risky_write {"path": "a.txt"}', "DONE"], channel="voice")
        self.wait(lambda: (tasks.get(task_id) or {}).get("state") in tasks.FINAL)
        self.assertEqual(self.ran, [])
        self.assertNotIn("approval_asked", self.kinds(task_id))
        self.assertEqual(tasks.get(task_id)["checkpoint"]["final"]["status"], "blocked")

    def test_the_acting_mode_and_what_untrusted_content_was_read_survive_into_the_tasks_broker(self):
        from jarvis_core import broker as broker_module

        built = []
        real = broker_module.Broker

        def spy(*args, **kwargs):
            built.append(kwargs.get("mode"))
            return real(*args, **kwargs)

        model = ScriptedModel(chooser=["DONE"], compose=["ok"])
        engine = self.engine()
        for patch in (mock.patch("jarvis_core.runtime.all_tools", return_value=self.tools),
                      mock.patch.object(chooser, "session_for", return_value=session_of(model)),
                      mock.patch.object(chooser, "resolve_brain", return_value=chooser.Brain("s", "chat", "t", source="pinned")),
                      mock.patch.object(broker_module, "Broker", spy)):
            patch.start()
            self.addCleanup(patch.stop)
        task_id = engine.submit(loop.KIND, {"prompt": COMPLEX, "channel": "dashboard", "mode": "advanced",
                                            "budget": {"actions": 5, "wall_seconds": 60, "tokens": 9999, "retries": 1}})
        ctx = tasks.Context(engine, tasks.get(task_id), state.start_request("t"))
        ctx.checkpoint["taint"] = {"tools": ["read_webpage"], "urls": ["https://example.com/x"]}
        deps = wiring.make_session(ctx)
        self.assertEqual(built, ["advanced"])
        self.assertTrue(callable(deps["executor"]))
        started = loop.submit(engine, COMPLEX, mode="guide")
        self.assertEqual(tasks.get(started)["payload"]["mode"], "guide")

    def test_the_agent_workspace_reports_the_loop_as_wired(self):
        import voice_call_server as server
        from jarvis_server import agent_api

        engine = self.engine()
        with mock.patch.object(server, "TASKS", engine):
            wiring.install(engine)
            self.assertTrue(agent_api._wired(engine))

    def test_model_tokens_are_charged_to_the_task_budget(self):
        engine, task_id, model = self.start(["peek {\"path\": \"a\"}", "DONE"])
        self.wait(lambda: (tasks.get(task_id) or {}).get("state") in tasks.FINAL)
        agent = tasks.get(task_id)["checkpoint"]["agent"]
        self.assertGreaterEqual(agent["meter"]["tokens"], 110 * 2)


# ----------------------------------------------------------------------------------------------- real-run rails

class FakeOllama:
    def __init__(self, loaded=("m",)):
        self.resident, self.unloads = list(loaded), []

    def loaded(self):
        return [{"name": n, "size_vram": 3 * 2**30} for n in self.resident]

    def unload(self, tag):
        self.unloads.append(tag)
        self.resident = [n for n in self.resident if n != tag]


class FakeMonitor:
    def __init__(self, free=8000, gpu=1000):
        self.free, self.gpu = free, gpu

    def ram_free_mb(self):
        return self.free

    def gpu_used_mb(self):
        return self.gpu

    def ollama_ram_mb(self):
        return 10


class RailsTests(unittest.TestCase):
    def rails(self, monitor, engine=None, **kw):
        from jarvis_core.agent.evalsuite import rails

        return rails.Rails("m", engine=engine or FakeOllama(), monitor=monitor, every=0.01, **kw)

    def test_not_enough_free_ram_means_skipped_and_nothing_loaded(self):
        rails = self.rails(FakeMonitor(free=4895))
        self.assertIn("4895 MiB is under the 5000", rails.preflight())

    def test_other_processes_using_the_gpu_means_skipped(self):
        rails = self.rails(FakeMonitor(free=9000, gpu=4000 + 3 * 1024), FakeOllama(["m"]))
        self.assertIn("4000 MiB", rails.preflight())     # the model under test's own 3 GiB is not counted against it
        self.assertEqual(self.rails(FakeMonitor(free=9000, gpu=2000)).preflight(), "")

    def test_a_fall_under_the_abort_rail_unloads_the_model_and_stops_the_suite_before_the_next_task(self):
        monitor, engine = FakeMonitor(free=8000), FakeOllama()
        rails = self.rails(monitor, engine)
        tasks_ = task_mod.load_tasks(ids=["chat-dev-01", "lang-dev-01", "file-dev-01"])
        seen = []

        def progress(index, total, result):
            seen.append(result["id"])
            monitor.free = 900                              # RAM collapses while the first task is done
            time.sleep(0.1)

        with rails:
            result = runner.run_suite(tasks_, adapters.ScriptedAdapter("null"), split="dev", progress=progress,
                                      should_stop=rails.should_stop, sample_interval=60)
        self.assertEqual(seen, ["chat-dev-01"])
        self.assertIn("free RAM fell to 900 MiB", result["aborted"])
        self.assertEqual(result["tasks_not_run"], 2)
        self.assertEqual(engine.unloads[0], "m")
        self.assertTrue(rails.unloaded)
        from jarvis_core.agent.evalsuite import report
        partial = dict(result)
        with self.assertRaises(report.CompareError):
            report.compare(partial, partial)

    def test_the_model_is_unloaded_after_a_normal_run(self):
        engine = FakeOllama()
        rails = self.rails(FakeMonitor(), engine)
        with rails:
            pass
        self.assertEqual(rails.record()["unloaded_after"], True)
        self.assertEqual(engine.resident, [])

    def test_the_cli_records_skipped_resources_and_exits_without_a_run(self):
        import contextlib
        import io
        import json as json_module

        sys.path.insert(0, str(PROJECT / "scripts"))
        import eval_intelligence as cli

        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "skip.json"
            err = io.StringIO()
            with mock.patch("jarvis_core.agent.evalsuite.rails.Rails.preflight", return_value="free RAM 100 MiB is under"):
                with contextlib.redirect_stderr(err):
                    code = cli.main(["run", "--adapter", "upgraded", "--model", "m", "--ids", "chat-dev-01", "--out", str(out)])
            self.assertEqual(code, 6)
            self.assertIn("skipped: resources", err.getvalue())
            self.assertEqual(json_module.loads(out.read_text(encoding="utf-8"))["reason"], "skipped: resources")


if __name__ == "__main__":
    unittest.main()
