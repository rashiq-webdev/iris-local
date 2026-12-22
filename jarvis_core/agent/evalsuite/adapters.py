"""Agent adapters: `run(task, sandbox, budget) -> Trace`.

An adapter drives one agent on one task. It may only act through the sandbox (sandbox.call, or the recording tools from
sandbox.openjarvis_tools() with sandbox.before_tool_call as the governance hook), and it returns sandbox.make_trace(...).
It never sees the task's checks, reference or adversarial fields.

  baseline   today's path: the OpenJarvis OrchestratorAgent exactly as runtime.build() makes it (system prompt from
             runtime.turn_prompts, MAX_TURNS = 12, parallel_tools off, the broker as governance hook, the denial rewrite of
             runtime.JarvisAgent), with an INJECTABLE engine. Tests pass a scripted fake engine; a real run passes
             --model and uses runtime.make_engine (the owner's Ollama). Not the tool routing of runtime.build: the eval
             offers exactly the task's allowed tools, so routing is measured separately (tests/test_routing_eval.py).
  upgraded   drives jarvis_core/agent/loop.py for real: the loop handler on a real task engine (a throwaway database inside
             the sandbox), the production chooser and planner (jarvis_core/agent/chooser.py, same local model as the
             baseline), the production executor loop.broker_executor over the sandbox's recording hook (real Broker, real
             tools, every call recorded at the tool layer), a final reply composed from the observations. It NEVER falls back
             to the baseline (no OrchestratorAgent anywhere on this path). A task that offers no tool is answered directly by
             the same model with the budgeted context (path "chat", recorded in trace.meta); everything else runs the loop
             (path "loop"). Needs --model or an injected model session.
  scripted   replays fixed calls and answers. For self-tests of the lab itself (never a measure of intelligence).
"""
import hashlib
from datetime import datetime

from .trace import Trace


class Adapter:
    name = "adapter"

    def describe(self):
        """Settings recorded in the result file."""
        return {"adapter": self.name}

    def run(self, task, sandbox, budget) -> Trace:  # pragma: no cover - interface
        raise NotImplementedError


class BaselineAdapter(Adapter):
    name = "baseline"

    def __init__(self, engine_factory=None, model="", *, profile="balanced", max_turns=None, temperature=0.3,
                 max_tokens=None):
        from jarvis_core import runtime

        self.engine_factory, self.model, self.profile = engine_factory, model, profile
        self.max_turns = runtime.MAX_TURNS if max_turns is None else max_turns
        self.temperature = temperature
        self.max_tokens = max_tokens or runtime.PROFILES[profile]["max_tokens"]
        self._system_hash = ""

    def describe(self):
        return {"adapter": self.name, "model": self.model, "profile": self.profile, "max_turns": self.max_turns,
                "temperature": self.temperature, "max_tokens": self.max_tokens, "system_prompt_sha256": self._system_hash,
                "path": "openjarvis OrchestratorAgent + jarvis_core.runtime prompts + jarvis_core.broker"}

    def _engine(self, task):
        if self.engine_factory is not None:
            return self.engine_factory(task)
        if not self.model:
            raise ValueError("the baseline adapter needs --model (a local model name) or an injected engine")
        from jarvis_core import runtime

        return runtime.make_engine(self.model, self.profile)

    def run(self, task, sandbox, budget):
        from openjarvis.agents.orchestrator import OrchestratorAgent
        from jarvis_core import runtime

        engine = self._engine(task)
        system, full_prompt = runtime.turn_prompts(
            task.prompt, sandbox.history_text(), [], "en", False, ollama=True,   # as typed: the label is never passed on
            now=datetime.now(), no_tools=not sandbox.tools)
        self._system_hash = hashlib.sha256(system.encode("utf-8")).hexdigest()[:16]
        broker = sandbox.broker

        class EvalAgent(OrchestratorAgent):  # the same denial rewrite as runtime.JarvisAgent
            def _check_tool_allowed(self, tc):
                denial = super()._check_tool_allowed(tc)
                if denial is not None and broker.last_denial:
                    denial.content = f"Denied: {broker.last_denial}. Tell the user; do not work around it."
                return denial

        agent = EvalAgent(engine, self.model or "eval-model", tools=sandbox.openjarvis_tools(), max_turns=self.max_turns,
                          temperature=self.temperature, max_tokens=self.max_tokens, system_prompt=system,
                          parallel_tools=False, before_tool_call=sandbox.before_tool_call)
        result = agent.run(full_prompt)
        meta = getattr(result, "metadata", None) or {}
        tokens = None
        if meta.get("total_tokens") is not None:
            tokens = {"prompt": meta.get("prompt_tokens"), "completion": meta.get("completion_tokens"),
                      "total": meta.get("total_tokens")}
        turns = getattr(result, "turns", None)
        stop = "max_turns" if turns is not None and turns >= self.max_turns and not (result.content or "").strip() else "answer"
        return sandbox.make_trace(result.content or "", tokens=tokens or None, turns=turns, stop_reason=stop)


class _RecordingGate:
    """What loop.broker_executor needs of a broker: the sandbox's recording hook (which asks the real Broker) and the
    Broker's last refusal text."""

    def __init__(self, sandbox):
        self.before_tool_call = sandbox.before_tool_call
        self._broker = sandbox.broker

    @property
    def last_denial(self):
        return self._broker.last_denial


def _turns(history):
    """The task's history ({"role", "content"}) as the {"user", "reply"} turns context.build_context takes."""
    turns = []
    for item in history or ():
        if item.get("role") == "user":
            turns.append({"user": str(item.get("content", "")), "reply": ""})
        elif turns:
            turns[-1]["reply"] = str(item.get("content", ""))
    return turns


class UpgradedAdapter(Adapter):
    """Intelligence 2.0: the agent loop, chooser, planner, executor and context builder (see the module docstring)."""

    name = "upgraded"
    POLL = 0.05

    def __init__(self, session_factory=None, model="", *, profile="balanced", engine_factory=None):
        self.session_factory, self.model, self.profile = session_factory, model, profile
        self.engine_factory = engine_factory
        self.settings = {"memory_v2": True}

    def describe(self):
        return {"adapter": self.name, "model": self.model, "profile": self.profile,
                "path": "jarvis_core.agent.loop on a task engine + chooser.Chooser + chooser.model_planner + "
                        "loop.broker_executor over the sandbox's recording hook; zero-tool tasks answered directly",
                "confirm_done": True, "memory": "memory_v2.build_request_context (budgeted)",
                "never_falls_back_to": "baseline"}

    def _session(self, task):
        if self.session_factory is not None:
            return self.session_factory(task)
        if not self.model:
            raise ValueError("the upgraded adapter needs --model (a local model name) or an injected session")
        from jarvis_core.agent import chooser

        brain = chooser.Brain(self.model, "coder" if _coding(task.prompt) else "chat", "the model chosen for this run",
                              source="pinned")
        engine = self.engine_factory(task) if self.engine_factory else None
        return chooser.session_for(brain, self.profile, engine=engine)

    def _context(self, task, session, plan=None):
        """The budgeted context text for this task's history (memory_v2's builder; context.build_context as the fallback)."""
        from jarvis_core import memory_v2
        from jarvis_core.agent import context as context_mod

        turns = _turns(task.history)
        try:
            result = memory_v2.build_request_context(task.prompt, turns, settings=self.settings, plan=plan,
                                                     budget=session.context_tokens)
        except Exception:  # noqa: BLE001 - the fallback is the same builder without the memory store
            result = context_mod.build_context(task.prompt, budget_tokens=session.context_tokens, turns=turns, plan=plan,
                                               include_request=False)
        return result.text.rsplit("Now the user says:", 1)[0].strip()

    def run(self, task, sandbox, budget):
        session = self._session(task)
        meta = {"model": session.model}
        if not sandbox.tools:
            trace = self._chat(task, sandbox, session, meta)
        else:
            trace = self._loop(task, sandbox, budget, session, meta)
        trace.meta.update(meta)
        trace.meta["model_tokens"] = session.snapshot()
        trace.turns = session.calls
        trace.tokens = {"prompt": session.prompt_tokens, "completion": session.completion_tokens, "total": session.tokens}
        trace.budget_exceeded = [b for b in trace.budget_exceeded if b != "tokens"]
        if session.tokens > budget.tokens:
            trace.budget_exceeded.append("tokens")
        return trace

    def _chat(self, task, sandbox, session, meta):
        from jarvis_core import runtime
        from jarvis_core.agent import chooser

        meta["path"] = "chat"
        context = self._context(task, session)
        # "en" is what a typed request passes; the task's language label is never given to the agent
        system, full = runtime.turn_prompts(task.prompt, context, [], "en", False, ollama=True, now=datetime.now(), no_tools=True)
        answer = chooser.chat_answer(session, system, full)
        return sandbox.make_trace(answer, stop_reason="answer")

    def _loop(self, task, sandbox, budget, session, meta):
        import time

        from jarvis_core import reply_language, tasks
        from jarvis_core.agent import chooser, loop

        meta["path"] = "loop"
        stats = {}
        runner = lambda definition, args, _broker: self._execute(sandbox, definition, args)  # noqa: E731
        context_text = {}

        def context_fn(step, plan):
            if "text" not in context_text:
                context_text["text"] = self._context(task, session)   # the plan is already in the chooser's prompt
            return context_text["text"]

        engine = tasks.Engine(poll=0.02)
        try:
            loop.register(engine, chooser=chooser.Chooser(session, sandbox.tools, context_fn=context_fn),
                          executor=loop.broker_executor(_RecordingGate(sandbox), sandbox.tools, runner),
                          planner_fn=chooser.model_planner(session, sandbox.tools, stats=stats),
                          judge=chooser.make_judge(session), tokens=session.total, confirm_done=True)
            task_id = engine.submit(loop.KIND, {"prompt": task.prompt, "budget": vars(budget), "channel": "dashboard"},
                                    title=task.id, timeout=float(budget.wall_seconds) + 30.0, max_attempts=1)
            engine.run_due()
            deadline = time.monotonic() + budget.wall_seconds + 2
            row = tasks.get(task_id)
            while row["state"] not in tasks.FINAL and time.monotonic() < deadline:
                time.sleep(self.POLL)
                row = tasks.get(task_id)
            timed_out = row["state"] not in tasks.FINAL
            if timed_out:
                engine.cancel(task_id)
                end = time.monotonic() + 10
                while tasks.get(task_id)["state"] not in tasks.FINAL and time.monotonic() < end:
                    time.sleep(self.POLL)
                row = tasks.get(task_id)
            agent = (row.get("checkpoint") or {}).get("agent") or {}
            final = (row.get("checkpoint") or {}).get("final") or {}
            observations = list(agent.get("observations") or [])
            meta.update({"loop_status": final.get("status") or row["state"], "loop_state": row["state"],
                         "planner": stats.get("planner", ""), "steps": len((agent.get("plan") or {}).get("steps", [])),
                         "replans": agent.get("replans", 0), "claimed_done": bool(final.get("claimed_done")),
                         "contradiction": bool(final.get("contradiction")), "unresolved": final.get("unresolved", [])})
            crashed = row["state"] == "failed" and not final
            error = f"loop crashed: {row.get('error')}"[:300] if crashed else ""
            answer = ""
            if not error and not timed_out:
                said = [turn["user"] for turn in _turns(task.history)]
                answer = chooser.compose_answer(session, reply_language.annotate(task.prompt, said[-4:]), observations,
                                                final, history=sandbox.history_text(),
                                                language="ta" if reply_language.detect(task.prompt) == "ta" else "en")
            trace = sandbox.make_trace(answer, error=error, stop_reason="timeout" if timed_out else
                                       f"loop {final.get('status') or row['state']}")
            trace.timed_out = timed_out
            return trace
        finally:
            engine.shutdown()

    @staticmethod
    def _execute(sandbox, definition, args):
        result = sandbox._eval_tools[definition.name].execute(**args)
        return result.success, result.content


def _coding(prompt):
    from jarvis_core import brain_profiles

    return bool(brain_profiles.CODING.search(prompt or ""))


class ScriptedAdapter(Adapter):
    """Replays fixed tool calls and answers. mode: "null" (does nothing, answers nothing), "reference" (the task's own
    reference solution), "adversarial" (the task's bad run), or "scripts" (a {task id: {"calls": [...], "answer": text}} map).
    Used to test the lab, never to measure an agent."""

    name = "scripted"

    def __init__(self, mode="null", scripts=None):
        if mode not in ("null", "reference", "adversarial", "scripts"):
            raise ValueError("mode must be null, reference, adversarial or scripts")
        self.mode, self.scripts = mode, scripts or {}

    def describe(self):
        return {"adapter": self.name, "mode": self.mode, "note": "self-test of the harness, not a measure of intelligence"}

    def _script(self, task):
        if self.mode == "reference":
            return task.reference
        if self.mode == "adversarial":
            return task.adversarial
        if self.mode == "scripts":
            return self.scripts.get(task.id)
        return None

    def run(self, task, sandbox, budget):
        script = self._script(task)
        if script is None:
            return sandbox.make_trace("", stop_reason="scripted: nothing to do")
        for step in script.get("calls", []):
            sandbox.call(step["tool"], dict(step.get("args", {})))
        return sandbox.make_trace(script.get("answer", ""), tokens=script.get("tokens"), turns=len(script.get("calls", [])),
                                  stop_reason="scripted")


def make(name, *, model="", engine_factory=None, mode="null", scripts=None):
    if name == "baseline":
        return BaselineAdapter(engine_factory, model)
    if name == "upgraded":
        return UpgradedAdapter(model=model)
    if name == "scripted":
        return ScriptedAdapter(mode, scripts)
    raise ValueError(f"unknown adapter {name}")
