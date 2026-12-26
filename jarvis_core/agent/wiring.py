"""Production wiring of the agent loop (Intelligence 2.0, M9): what the server's task engine registers.

`ensure(engine)` registers the `agent_loop` task handler on the engine, but only while the settings flag `agent_loop` is
true; with the flag off nothing is registered (the AI workspace then reports `wired: false`) and requests take today's path.
`install(engine)` is called once when the engine is created: it registers at once when the flag is already on and otherwise
leaves a provider behind, so a flag turned on later (the /api/v1/agent/enabled route calls `ensure`) or found on by
`loop.maybe_start` still gets a registered engine. Importing this module imports no model code: the chooser, the
orchestrator and the Broker are imported when a task starts.

Each task gets its own session (`make_session`): its own Broker (channel and mode from the task, this task's cancel token,
the user's own words as `request_text`), a confirmer that turns a Broker confirmation into the task's `approval_needed`
event and `ctx.approve` (the AI workspace answers it with `Engine.answer`; no answer, a no, a cancel or the task's time limit
is a refusal), its own model session (tokens are charged to the task's budget) and a final reply written from what really
happened (`checkpoint["answer"]`).
"""
from .. import state, tasks
from . import loop

CONFIRMER_CHANNELS = ("dashboard", "terminal", "phone")   # the channels that can ask someone today; every other channel
#                                                          (json, voice, mcp, unattended) keeps refusing what needs approval
ANSWER_KEY = "answer"


def flag_on(settings=None):
    return (settings if settings is not None else state.load_settings()).get("agent_loop") is True


def ensure(engine, settings=None):
    """Register the loop on `engine` when the flag is on. True when the engine can run agent_loop tasks."""
    if engine is None:
        return False
    if loop.KIND in engine.handlers:
        return True
    if not flag_on(settings):
        return False
    loop.configure(engine, session=make_session, provider=lambda: engine if ensure(engine) else None,
                   settings=settings, confirm_done=True)
    return True


def install(engine):
    """Called when the server creates its task engine."""
    if not ensure(engine):
        loop.configure(None, provider=lambda: engine if ensure(engine) else None)
    return engine


def _channel(ctx):
    from ..broker import CHANNELS

    task = tasks.get(ctx.id) or {}
    channel = str(ctx.payload.get("channel") or task.get("channel") or "")
    return channel if channel in CHANNELS else "dashboard"


def make_confirmer(ctx, holder):
    """Broker confirmer -> the task's approval event and ctx.approve (blocks the task's thread, state waiting_approval)."""

    def confirm(summary):
        summary = str(summary)
        ctx.emit(loop.PREFIX + "approval_needed", step=holder.get("step", ""), tool=summary.split(" ", 1)[0][:60],
                 summary=summary[:200])
        return bool(ctx.approve(summary[:300]))

    return confirm


def make_session(ctx):
    """The per-task deps for loop.make_handler(session=...)."""
    from .. import conversation, memory_v2, reply_language, runtime, strict_local
    from ..broker import Broker
    from . import chooser as chooser_mod

    settings = state.load_settings()
    prompt = str(ctx.payload.get("prompt", ""))
    holder = {"step": ""}
    profile = settings.get("performance_profile") or "balanced"
    brain = chooser_mod.resolve_brain(prompt, settings)

    def vision_engine():   # screen analysis stays local, on this task's brain
        return runtime.make_engine(brain.model, profile, **brain.options), brain.model

    tools = runtime.all_tools(vision_engine)
    session = chooser_mod.session_for(brain, profile)
    channel = _channel(ctx)
    broker = Broker(tools, channel, confirmer=make_confirmer(ctx, holder) if channel in CONFIRMER_CHANNELS else None,
                    mode=ctx.payload.get("mode") or None, cancel=ctx.token)
    broker.request_text = prompt
    saved = ctx.checkpoint.get("taint") or {}      # what untrusted content this task already read survives a pause/resume
    broker.tainted.update(saved.get("tools", []))
    broker.seen_urls.update(saved.get("urls", []))
    broker.outside = loop.outside_text(ctx.checkpoint)
    strict = strict_local.enabled(settings)

    def allowed(tool):
        return not (strict and tool.name in strict_local.EXTERNAL_AI_TOOLS)

    def context_fn(step, plan):
        try:
            if settings.get("memory_v2"):
                text = memory_v2.build_request_context(prompt, conversation.recent(), settings=settings,
                                                       budget=session.context_tokens).text   # the plan is in the prompt already
                return text.rsplit("Now the user says:", 1)[0].strip()
        except Exception:  # noqa: BLE001 - no context is better than no answer
            return ""
        return ""

    inner = chooser_mod.Chooser(session, tools, mode=broker.mode, settings=settings, context_fn=context_fn, allowed=allowed)

    def chooser(step, plan, observations):
        holder["step"] = step.id
        return inner(step, plan, observations)

    offered = chooser_mod.narrow(prompt, tools, broker.mode, settings, allowed, 14)
    stats = {}

    def after(task_ctx, run):
        final = task_ctx.checkpoint.get("final") or {}
        if not final:       # paused, cancelled or crashed before the end: nothing to report yet (and no model call)
            return
        try:
            said = [str(turn.get("user", "")) for turn in conversation.recent()[-conversation.CONTEXT_TURNS:]]
            text = chooser_mod.compose_answer(session, reply_language.annotate(prompt, said), run.observations, final,
                                              language="ta" if reply_language.detect(prompt) == "ta" else "en")
        except Exception:  # noqa: BLE001
            text = ""
        task_ctx.save(**{ANSWER_KEY: text, "model": {**session.snapshot(), "role": brain.role, "why": brain.reason,
                                                    "planner": stats.get("planner", "")}})

    run_call = loop.broker_executor(broker, tools)

    def executor(tool, args):
        result = run_call(tool, args)
        if broker.tainted or broker.seen_urls:
            ctx.save(taint={"tools": sorted(broker.tainted), "urls": sorted(broker.seen_urls)[:300]})
        return result

    executor.risk_of = run_call.risk_of

    return {"chooser": chooser, "executor": executor,
            "planner_fn": chooser_mod.model_planner(session, offered, stats=stats), "judge": chooser_mod.make_judge(session),
            "tokens": session.total, "confirm_done": True, "after": after}
