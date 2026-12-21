"""The AI workspace routes (jarvis_server/agent_api.py, /api/v1/agent/) on the real app, with a real task engine and a
scripted agent loop (no model, no real tool)."""
import json
from pathlib import Path
import sys
import threading
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import brain_profiles, state, storage, tasks  # noqa: E402
from jarvis_core.agent import budget as budget_mod, loop, planner, view  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

LOCAL = ("127.0.0.1", 50123)
BASE = "/api/v1/agent"


def plan_of(*rows):
    steps = [planner.Step(id=i, title=f"step {i}", depends_on=list(d)) for i, d in rows]
    return lambda prompt: planner.Plan(goal=prompt, steps=steps)


class Tools:
    def __init__(self, script=None):
        self.calls, self.script = [], script or {}

    def __call__(self, tool, args):
        self.calls.append(tool)
        queue = self.script.get(tool)
        if queue:
            return queue.pop(0)
        return {"ok": True, "result": f"{tool} wrote C:/Users/me/out/{tool}.txt"}


def by_step(table):
    return lambda step, plan, observations: list(table.get(step.id, []))


def call(tool, **extra):
    return {"tool": tool, "args": {}, **extra}


def wait_for(check, seconds=10.0):
    end = time.time() + seconds
    while time.time() < end:
        value = check()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError("timed out")


class Base(IsolatedState):
    def setUp(self):
        super().setUp()
        from starlette.testclient import TestClient

        import voice_call_server as server

        storage._ready.clear()
        self.addCleanup(storage._ready.clear)
        token_file = self.root / "local-hud-token"
        token_file.write_text("local-secret-token", encoding="utf-8")
        self.engine = tasks.Engine(poll=0.02)
        self.addCleanup(self.engine.shutdown)
        for patch in (mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "LOCAL_TOKEN", token_file),
                      mock.patch.object(server, "TASKS", self.engine),
                      mock.patch.object(brain_profiles, "installed_tags",
                                        return_value=frozenset({"qwen3.5:9b", "qwen3.5:4b", "qwen3.5:2b"}))):
            patch.start()
            self.addCleanup(patch.stop)
        self.server = server
        self.app = server.build_app()
        self.local = TestClient(self.app, client=LOCAL)
        self.remote = TestClient(self.app, client=("100.101.102.103", 50123))
        reply = self.local.post("/api/v1/session", json={"token": "local-secret-token"})
        self.headers = {"Authorization": f"Bearer {reply.json()['session']}"}
        self.tools = Tools()
        self.addCleanup(self.drain)      # runs before the engine and the temp folder go: no task may still hold the database

    def drain(self):
        for task in tasks.listing(limit=200):
            if task["state"] not in tasks.FINAL:
                self.engine.cancel(task["id"])
        wait_for(lambda: all(t["state"] in tasks.FINAL for t in tasks.listing(limit=200)) and
                 not self.engine._tokens, 10)

    def turn_on(self, on=True):
        state.save_settings({"agent_loop": on})

    def wire(self, table, plan, tools=None):
        self.tools = tools or self.tools
        loop.register(self.engine, chooser=by_step(table), executor=self.tools, planner_fn=plan, pause_poll=1.0)

    def submit(self, prompt="tidy the downloads and report"):
        payload = {"prompt": prompt, "budget": vars(budget_mod.TABLE["complex"])}
        return self.engine.submit(loop.KIND, payload, title=prompt[:80], max_attempts=1)

    def get(self, path, **kw):
        return self.local.get(BASE + path, headers=self.headers, **kw)

    def post(self, path, body=None):
        return self.local.post(BASE + path, headers=self.headers, json=body if body is not None else {})

    def finish(self, task_id, wanted=("done", "failed", "cancelled")):
        return wait_for(lambda: (tasks.get(task_id) or {}).get("state") in wanted and tasks.get(task_id))


class FlagOff(Base):
    def test_status_works_and_everything_else_says_not_enabled(self):
        self.wire({"s1": [call("t1")]}, plan_of(("s1", [])))
        task_id = self.submit()
        status = self.get("/status").json()
        self.assertEqual((status["enabled"], status["wired"]), (False, True))
        for path in ("/tasks", "/history", f"/tasks/{task_id}", f"/tasks/{task_id}/events", "/brain"):
            reply = self.get(path)
            self.assertEqual(reply.status_code, 200, path)
            self.assertIs(reply.json()["enabled"], False, path)
            self.assertIn("Autonomous mode is off. Turn it on in Settings.", reply.json()["message"])
        for action in ("pause", "resume", "stop", "retry", "answer"):
            reply = self.post(f"/tasks/{task_id}/{action}", {"approval_id": "x", "allow": True})
            self.assertEqual(reply.status_code, 409, action)
            self.assertIn("Turn it on in Settings", reply.json()["error"])
        self.assertEqual(self.post("/brain", {"profile": "balanced"}).status_code, 409)
        self.assertEqual(tasks.get(task_id)["state"], "queued")             # nothing was touched

    def test_the_switch_needs_this_pc_to_turn_on_and_signs_every_change(self):
        self.assertEqual(self.post("/enabled", {"on": "yes"}).status_code, 400)
        self.assertEqual(self.post("/enabled", {"on": True}).json()["enabled"], True)
        self.assertIs(state.load_settings()["agent_loop"], True)
        self.assertEqual(self.post("/enabled", {"on": False}).json()["enabled"], False)
        self.assertIs(state.load_settings()["agent_loop"], False)
        self.assertEqual(self.remote.post(BASE + "/enabled", headers=self.headers, json={"on": True}).status_code, 401)
        self.assertIn("agent_loop", state.AUDIT.read_text(encoding="utf-8"))

    def test_status_says_not_wired_when_the_loop_is_not_connected(self):
        self.turn_on()
        self.assertEqual(self.get("/status").json(), {"enabled": True, "wired": False, "message": ""})


class Reads(Base):
    def setUp(self):
        super().setUp()
        self.turn_on()

    def test_the_detail_carries_the_composed_answer_as_plain_text(self):
        from jarvis_core.agent import view

        task = {"id": "x", "kind": "agent_loop", "state": "done", "title": "t", "payload": {"prompt": "p"},
                "checkpoint": {"answer": "It has 3 lines."}, "updated": 0, "created": 0}
        self.assertEqual(view.detail(task, [])["answer"], "It has 3 lines.")
        task["checkpoint"] = {}
        self.assertEqual(view.detail(task, [])["answer"], "")

    def test_list_detail_events_and_cursor(self):
        self.wire({"s1": [call("write_a")], "s2": [call("write_b")]}, plan_of(("s1", []), ("s2", ["s1"])))
        task_id = self.submit()
        other = self.engine.submit("demo", {"secret": "C:/private"}, title="not an agent task")
        self.engine.run_due(wait=True)
        listed = self.get("/tasks").json()["tasks"]
        self.assertEqual([t["id"] for t in listed], [task_id])               # the demo task is not an agent task
        row = listed[0]
        self.assertEqual((row["status"], row["progress"], row["steps_done"], row["steps_total"]), ("done", 1.0, 2, 2))
        self.assertIn("[x] step s1", row["plan_summary"])
        for path in (f"/tasks/{other}", f"/tasks/{other}/events"):
            self.assertEqual(self.get(path).status_code, 404)
        self.assertEqual(self.post(f"/tasks/{other}/stop").status_code, 404)
        detail = self.get(f"/tasks/{task_id}").json()["task"]
        self.assertEqual([(s["id"], s["status"], s["depends_on"]) for s in detail["plan"]["steps"]],
                         [("s1", "done", []), ("s2", "done", ["s1"])])
        self.assertEqual(detail["budget"]["actions"], 2)
        self.assertEqual(detail["budget"]["limits"]["actions"], 60)
        self.assertEqual(detail["final"]["status"], "completed")
        self.assertEqual(detail["final"]["completed"], ["step s1", "step s2"])
        self.assertEqual([a["path"] for a in detail["artifacts"]], ["C:/Users/me/out/write_a.txt", "C:/Users/me/out/write_b.txt"])
        kinds = [e["kind"] for e in detail["events"]]
        self.assertIn("agent.plan", kinds)
        self.assertIn("agent.final", kinds)
        self.assertNotIn("step_started", kinds)                               # the engine's c<n>:tool:hash bookkeeping
        for forbidden in ("payload", "observations", "guard", "checkpoint"):
            self.assertNotIn(forbidden, json.dumps(detail))
        # polling after a cursor: only what is new, and the cursor never goes back
        first = self.get(f"/tasks/{task_id}/events?after=0").json()
        again = self.get(f"/tasks/{task_id}/events?after={first['cursor']}").json()
        self.assertEqual(again["events"], [])
        self.assertEqual(again["cursor"], first["cursor"])
        mid = self.get(f"/tasks/{task_id}/events?after={detail['events'][2]['id']}").json()
        self.assertTrue(all(e["id"] > detail["events"][2]["id"] for e in mid["events"]))
        self.assertEqual(self.get(f"/tasks/{task_id}/events?after=junk").status_code, 200)   # bad cursor = from the start

    def test_history_filters(self):
        self.wire({"s1": [call("t1")]}, plan_of(("s1", [])))
        ok = self.submit("tidy downloads")
        self.tools.script["t1"] = [{"ok": False, "error": "disk full", "recoverable": False}]
        self.engine.run_due(wait=True)
        self.tools.script = {}
        bad = self.submit("clean the temp folder")
        self.engine.run_due(wait=True)
        self.submit("still waiting")                                         # queued: not history
        states = {t["id"]: t["state"] for t in self.get("/history").json()["tasks"]}
        self.assertEqual(states, {ok: "failed", bad: "done"})
        self.assertEqual([t["id"] for t in self.get("/history?state=done").json()["tasks"]], [bad])
        self.assertEqual([t["id"] for t in self.get("/history?q=downloads").json()["tasks"]], [ok])
        self.assertEqual(self.get("/history?q=%25").json()["tasks"], [])      # LIKE wildcards are plain text
        self.assertEqual(len(self.get("/history?limit=1").json()["tasks"]), 1)
        self.assertEqual(self.get("/history?since=" + str(time.time() + 100)).json()["tasks"], [])
        self.assertEqual(len(self.get("/tasks?state=queued").json()["tasks"]), 1)
        self.assertEqual(self.get("/tasks?state=queued;DROP").json()["tasks"][0]["status"], "queued")  # unknown state ignored

    def test_a_paired_phone_needs_the_assistant_grant_to_read(self):
        self.assertEqual(self.remote.get(BASE + "/tasks", headers=self.headers).status_code, 401)


class Controls(Base):
    def setUp(self):
        super().setUp()
        self.turn_on()

    def test_pause_then_resume_keeps_finished_work(self):
        self.wire({"s1": [call("t1")], "s2": [call("t2")]}, plan_of(("s1", []), ("s2", ["s1"])))
        task_id = self.submit()
        self.assertEqual(self.post(f"/tasks/{task_id}/pause").json(), {"ok": True, "paused": True})
        self.engine.run_due(wait=True)
        row = self.get(f"/tasks/{task_id}").json()["task"]
        self.assertEqual((row["status"], row["paused"], self.tools.calls), ("paused", True, []))
        self.assertEqual(self.post(f"/tasks/{task_id}/resume").json()["paused"], False)
        done = self.finish(task_id, ("done",))
        self.assertEqual(done["state"], "done")
        self.assertEqual(self.tools.calls, ["t1", "t2"])
        self.assertEqual(self.post(f"/tasks/{task_id}/resume").status_code, 409)   # not paused any more
        self.assertEqual(self.post(f"/tasks/{task_id}/pause").status_code, 409)    # already finished

    def test_stop_ends_a_task_and_a_second_stop_is_refused(self):
        self.wire({"s1": [call("t1")]}, plan_of(("s1", [])))
        task_id = self.submit()
        self.assertEqual(self.post(f"/tasks/{task_id}/stop").json(), {"ok": True})
        self.assertEqual(self.get(f"/tasks/{task_id}").json()["task"]["status"], "cancelled")
        self.assertEqual(self.post(f"/tasks/{task_id}/stop").status_code, 409)
        self.assertEqual(self.tools.calls, [])

    def test_an_approval_shows_the_exact_action_and_is_answered_through_the_route(self):
        self.wire({"s1": [call("send_email", approve=True)]}, plan_of(("s1", [])))
        task_id = self.submit()
        self.engine.run_due()
        asking = wait_for(lambda: (tasks.get(task_id) or {}).get("state") == "waiting_approval")
        self.assertTrue(asking)
        row = self.get(f"/tasks/{task_id}").json()["task"]
        self.assertEqual(row["status"], "waiting_approval")
        self.assertEqual(row["approval"]["summary"], "send_email {}")
        wrong = self.post(f"/tasks/{task_id}/answer", {"approval_id": "nope", "allow": True})
        self.assertEqual(wrong.status_code, 409)
        self.assertEqual(self.post(f"/tasks/{task_id}/answer", {"approval_id": row["approval"]["id"], "allow": True}).json(),
                         {"ok": True, "allowed": True})
        self.finish(task_id, ("done",))
        self.assertEqual(self.tools.calls, ["send_email"])

    def test_declining_an_approval_blocks_the_step_and_nothing_runs(self):
        self.wire({"s1": [call("send_email", approve=True)]}, plan_of(("s1", [])))
        task_id = self.submit()
        self.engine.run_due()
        wait_for(lambda: (tasks.get(task_id) or {}).get("state") == "waiting_approval")
        approval = self.get(f"/tasks/{task_id}").json()["task"]["approval"]
        self.post(f"/tasks/{task_id}/answer", {"approval_id": approval["id"], "allow": False})
        self.finish(task_id, ("failed",))
        task = self.get(f"/tasks/{task_id}").json()["task"]
        self.assertEqual(task["status"], "blocked")
        self.assertEqual(task["final"]["unresolved"][0]["status"], "blocked")
        self.assertEqual(self.tools.calls, [])

    def test_retry_never_runs_a_completed_side_effect_again_and_only_once(self):
        tools = Tools({"t2b": [{"ok": False, "error": "disk full", "recoverable": False}]})
        self.wire({"s1": [call("t1")], "s2": [call("t2a"), call("t2b")], "s3": [call("t3")]},
                  plan_of(("s1", []), ("s2", ["s1"]), ("s3", ["s2"])), tools)
        task_id = self.submit()
        self.engine.run_due(wait=True)
        self.assertEqual(tasks.get(task_id)["state"], "failed")
        self.assertEqual(tools.calls, ["t1", "t2a", "t2b"])
        made = self.post(f"/tasks/{task_id}/retry").json()                       # a failed task can be retried
        self.assertEqual((made["ok"], made["existing"], made["seeded"]), (True, False, True))
        first = self.post(f"/tasks/{task_id}/retry").json()                      # a second click: the same task
        self.assertTrue(first["existing"])
        new_id = first["task_id"]
        self.assertEqual(new_id, made["task_id"])
        self.assertNotEqual(new_id, task_id)
        self.finish(new_id, ("done", "failed"))
        retried = tasks.get(new_id)
        self.assertEqual(retried["state"], "done", retried.get("error"))
        self.assertEqual(tools.calls, ["t1", "t2a", "t2b", "t2b", "t3"])
        self.assertEqual(tools.calls.count("t1"), 1)                          # its step was kept as done
        self.assertEqual(tools.calls.count("t2a"), 1)                         # same call in a redone step: stored result
        dup = [e for e in tasks.events(new_id) if e["kind"] == "agent.tool_result" and e["data"].get("duplicate")]
        self.assertEqual([e["data"]["tool"] for e in dup], ["t2a"])
        self.assertEqual(self.get(f"/tasks/{new_id}").json()["task"]["final"]["status"], "completed")

    def test_retry_is_refused_for_a_task_that_is_not_over_and_when_the_loop_is_not_connected(self):
        self.wire({"s1": [call("t1")]}, plan_of(("s1", [])))
        queued = self.submit()
        self.assertEqual(self.post(f"/tasks/{queued}/retry").status_code, 409)
        self.engine.handlers.pop(loop.KIND)
        self.engine.cancel(queued)
        refused = self.post(f"/tasks/{queued}/retry")
        self.assertEqual(refused.status_code, 409)
        self.assertIn("not connected", refused.json()["error"])


class NoReasoning(Base):
    SECRET = "PRIVATE-MODEL-REASONING"

    def test_no_route_ever_returns_reasoning_or_thinking_fields(self):
        self.turn_on()
        task_id = self.submit()
        secret = self.SECRET
        hidden = {"reasoning": secret, "thinking": {"deep": secret}, "chain_of_thought": secret, "thoughts": [secret],
                  "Scratchpad": secret, "inner_monologue": secret}

        def plant(connection):
            for kind, data in (("agent.plan", {"summary": "[ ] a", "steps": 1, "revision": 0, **hidden}),
                               ("agent.tool_result", {"step": "s1", "tool": "t", "ok": True,
                                                      "text": "fine", "meta": hidden, **hidden}),
                               ("agent.step_done", {"step": "s1", "title": "a", "reason": "short and public",
                                                    "evidence": [{"x": 1, **hidden}]}),
                               ("agent.final", {"status": "completed", "completed": ["a"], "unresolved": [], **hidden}),
                               ("agent.secret_kind", {"reasoning": secret})):
                tasks._event(connection, task_id, kind, data)
            row = connection.execute("SELECT checkpoint FROM tasks WHERE id = ?", (task_id,)).fetchone()
            checkpoint = json.loads(row["checkpoint"] or "{}")
            checkpoint["final"] = {"status": "completed", "completed": ["a"], "unresolved": [], "reason": "ok", **hidden}
            checkpoint["agent"] = {"plan": {"goal": "g", "complexity": "complex", "revision": 0,
                                            "steps": [{"id": "s1", "title": "a", "status": "done"}]},
                                   "observations": [], "meter": {"actions": 1, "tokens": 5, "retries": 0, "elapsed": 1.0},
                                   "reasoning": secret}
            connection.execute("UPDATE tasks SET checkpoint = ? WHERE id = ?", (json.dumps(checkpoint), task_id))

        tasks._write(plant)
        seen = []
        for path in (f"/tasks/{task_id}", f"/tasks/{task_id}/events", "/tasks", "/history?state=queued,failed,done"):
            reply = self.get(path)
            self.assertEqual(reply.status_code, 200, path)
            seen.append(reply.text)
            self.assertNotIn(secret, reply.text, path)
            self.assertNotRegex(reply.text.lower(), r'"(reasoning|thinking|chain_of_thought|thoughts|scratchpad|inner_monologue)"', path)
        self.assertIn("short and public", seen[0])                           # "reason" (a plain sentence) is kept
        self.assertIn("fine", seen[0])
        self.assertNotIn("agent.secret_kind", seen[1])                       # unknown event kinds are not passed on

    def test_clean_strips_at_every_depth(self):
        cleaned = view.clean({"a": [{"thinking": "x", "ok": 1, "deep": {"Reasoning": "y", "keep": "z"}}], "reason": "r"})
        self.assertEqual(cleaned, {"a": [{"ok": 1, "deep": {"keep": "z"}}], "reason": "r"})


class Brain(Base):
    def setUp(self):
        super().setUp()
        self.turn_on()

    def test_only_real_profiles_are_listed_and_no_secret_leaves(self):
        state.save_settings({"keys": {"openai": "sk-SECRET-KEY"}, "cloud_api_key": "sk-SECRET-KEY"})
        reply = self.get("/brain")
        self.assertEqual(reply.status_code, 200)
        self.assertNotIn("SECRET", reply.text)
        body = reply.json()
        names = [p["name"] for p in body["profiles"]]
        self.assertEqual(names, ["auto", *brain_profiles.PROFILE_NAMES])
        self.assertEqual(body["active"], "auto")
        self.assertEqual(set(body["profiles"][1]), {"name", "purpose", "model", "valid", "problem", "experimental"})

    def test_choosing_validates_and_changes_nothing_else(self):
        before = dict(state.load_settings())
        self.assertEqual(self.post("/brain", {"profile": "nonsense"}).status_code, 400)
        self.assertEqual(self.post("/brain", {"profile": 7}).status_code, 400)
        self.assertEqual(self.post("/brain", {"profile": "community"}).status_code, 400)     # not usable: refused with the reason
        self.assertEqual(state.load_settings().get("active_brain_profile"), before.get("active_brain_profile"))
        reply = self.post("/brain", {"profile": "balanced"})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(reply.json()["active"], "balanced")
        after = state.load_settings()
        self.assertEqual({k: v for k, v in after.items() if k != "active_brain_profile"},
                         {k: v for k, v in before.items() if k != "active_brain_profile"})
        self.assertEqual(self.get("/brain").json()["active"], "balanced")
        self.assertEqual(self.post("/brain", {"profile": "auto"}).json()["active"], "auto")


class Concurrency(Base):
    def test_a_double_click_on_retry_from_two_threads_makes_one_task(self):
        self.turn_on()
        tools = Tools({"t1": [{"ok": False, "error": "no", "recoverable": False}]})
        self.wire({"s1": [call("t1")]}, plan_of(("s1", [])), tools)
        task_id = self.submit()
        self.engine.run_due(wait=True)
        ids = []
        threads = [threading.Thread(target=lambda: ids.append(self.post(f"/tasks/{task_id}/retry").json()["task_id"]))
                   for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(set(ids)), 1)


if __name__ == "__main__":
    unittest.main()
