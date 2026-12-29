"""Claude Code and Codex: answering their prompts, sending them messages, starting tasks

Moved out of voice_call_server.build_app() unchanged (Iris 2.0 milestone 3.7). Server state and helpers
are reached through `srv` (the voice_call_server module) at call time, so tests that patch server.X still
apply.
"""
import anyio
import json
import os
import re
from jarvis_core import state
from starlette.responses import JSONResponse
import voice_call_server as srv
from jarvis_server import web
from jarvis_core.branding import ASSISTANT_NAME


async def codex_send(request):
    """The user's message for a Codex session, typed on the signed-in page (the page asks them to confirm)."""
    if not web.authorized(request):
        return web.denied()
    if state.paused():
        return JSONResponse({"error": f"{ASSISTANT_NAME} is paused. Tap Resume first."}, status_code=409)
    from jarvis_core import codex_status, sessions

    data = await web.json_body(request)
    refused = await web.check(request, "codex.send")
    if refused:
        return refused
    thread, message = str(data.get("session", "")), str(data.get("message", "")).strip()
    row = next((item for item in srv.CODEX["rows"] if item.get("session") == thread), None)
    if row is None or not message or len(message) > 4000:
        return JSONResponse({"error": "Choose a Codex session and type a message."}, status_code=400)
    try:
        if (row.get("account") or "").casefold() == os.environ.get("USERNAME", "").casefold():
            result = await anyio.to_thread.run_sync(codex_status.send, thread, message)
        else:
            helper = sessions.session_of_user(row.get("account"))
            if helper is None:
                return JSONResponse({"error": f"{ASSISTANT_NAME}'s helper isn't running in {row.get('account')}'s "
                                              "account. Open 'Iris (shared)' there."}, status_code=409)
            result = await anyio.to_thread.run_sync(
                lambda: sessions.call("codex_send", {"thread": thread, "message": message}, timeout=100,
                                      session=helper))
    except (RuntimeError, ValueError, TimeoutError, OSError) as error:
        state.audit("codex_send", "failed", {"project": row.get("project"), "error": str(error)[:200]})
        return JSONResponse({"error": str(error)}, status_code=400)
    state.audit("codex_send", "sent", {"project": row.get("project"), "account": row.get("account"),
                                       "chars": len(message), "channel": "phone"})
    srv.record_step("done", f"Codex ({row.get('project')}): message sent")
    return JSONResponse({"ok": True, "output": (result or {}).get("output", "")})


async def claude_approve(request):
    """The user's choice on a Claude Code / Codex prompt (permission, question or plan), relayed to the waiting
    hook. Only choices that prompt offered are accepted."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "agent.answer")
    if refused:
        return refused
    data = await web.json_body(request)
    request_id = str(data.get("id", ""))
    if not re.fullmatch(r"[0-9a-f]{32}", request_id):
        return JSONResponse({"error": "Bad request."}, status_code=400)
    pending = srv.approval_file(request_id)
    try:
        if pending is None:
            raise OSError("not waiting")
        waiting = json.loads(pending.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return JSONResponse({"error": "That request is no longer waiting (answered at the PC or timed out)."},
                            status_code=410)
    try:
        decision = srv.check_agent_answer(waiting, data)
    except ValueError as error:
        return JSONResponse({"error": str(error)}, status_code=400)
    if waiting.get("mode") == "screen":
        # Entered in the session's tab on the PC, like the user would (jarvis_core/agent_prompts.py).
        from jarvis_core import agent_prompts

        try:
            await anyio.to_thread.run_sync(agent_prompts.answer_on_screen, waiting, decision)
        except agent_prompts.StopAnswering as error:
            if "any more" in str(error):  # answered at the PC meanwhile: nothing is waiting now
                pending.unlink(missing_ok=True)
            # Kept: the step list is gone after a restart, and this is how a changed Claude Code dialog shows (2026-12-29).
            state.audit("claude_code", "answer_on_screen_refused", {"kind": waiting.get("kind"), "why": str(error)[:200]})
            srv.record_step("failed", "answer Claude on the PC", str(error))
            return JSONResponse({"error": str(error)}, status_code=409)
        except Exception as error:  # noqa: BLE001 - shown on the phone, never as answered
            import traceback

            traceback.print_exc()  # into voice-call.log, for diagnosis
            state.audit("claude_code", "answer_on_screen_error",
                        {"kind": waiting.get("kind"), "error": f"{type(error).__name__}: {error}"[:300]})
            srv.record_step("failed", "answer Claude on the PC", str(error)[:200])
            return JSONResponse({"error": f"Couldn't enter it on the PC: {type(error).__name__}: {error}"},
                                status_code=500)
        pending.unlink(missing_ok=True)
    else:
        state.atomic_write(pending.with_suffix(".decision"), json.dumps(srv.sign_decision(pending, request_id, decision)))
    agent, action = waiting.get("agent") or "Claude Code", str(waiting.get("action", ""))
    # Logged: which choice (or that a question was answered), never the typed words.
    outcome = "answered" if "answers" in decision else decision["choice"]
    state.audit("agent_permission", outcome, {"agent": agent, "action": action[:200], "channel": "phone"})
    srv.record_step("done", f"{agent}: {outcome} — {action[:80]}")
    return JSONResponse({"ok": True})


async def claude_send(request):
    """Send from the HUD's Claude Code panel. The tap (after a confirm showing the text) is the approval."""
    if not web.authorized(request):
        return web.denied()
    if state.paused():
        return JSONResponse({"error": f"{ASSISTANT_NAME} is paused. Tap Resume first."}, status_code=409)
    from jarvis_core import tools_misc

    data = await web.json_body(request)
    refused = await web.check(request, "claude.send")
    if refused:
        return refused
    message = str(data.get("message", "")).strip()
    session = str(data.get("session", "")).strip()
    idle_action = str(data.get("idle_action", ""))
    if not message or len(message) > 2000 or not session or idle_action not in ("", "wait", "copy"):
        return JSONResponse({"error": "Choose a session and type a message (up to 2000 characters)."},
                            status_code=400)
    try:
        result = await anyio.to_thread.run_sync(
            lambda: tools_misc.claude_code_send(message, session, idle_action))
    except (LookupError, OSError, RuntimeError) as error:
        return JSONResponse({"error": str(error)}, status_code=400)
    state.audit("claude_send", "sent" if result.get("ok") else "not_sent",
                {"session": session, "idle_action": idle_action, "chars": len(message), "channel": "hud"})
    if result.get("needs_choice"):
        srv.record_step("waiting for your choice", f"message to Claude Code ({session})")
    else:
        srv.record_step("done" if result.get("ok") else "failed", f"message to Claude Code ({session})",
                    result.get("delivery") or result.get("error", "")[:120])
    return JSONResponse(result, status_code=200 if result.get("ok") or result.get("needs_choice") else 400)


async def claude_start(request):
    """Start a new Claude Code task from the HUD (the tap after a confirm showing the task is the approval)."""
    if not web.authorized(request):
        return web.denied()
    if state.paused():
        return JSONResponse({"error": f"{ASSISTANT_NAME} is paused. Tap Resume first."}, status_code=409)
    from jarvis_core import tools_misc

    data = await web.json_body(request)
    refused = await web.check(request, "claude.start")
    if refused:
        return refused
    task = str(data.get("task", "")).strip()
    if not task or len(task) > 3000:
        return JSONResponse({"error": "Describe the task (up to 3000 characters)."}, status_code=400)
    try:
        result = await anyio.to_thread.run_sync(lambda: tools_misc.claude_code_start(task, "jarvis"))
    except (LookupError, OSError, RuntimeError, ValueError) as error:
        return JSONResponse({"error": str(error)}, status_code=400)
    srv.record_step("done" if result.get("ok") else "failed", f"new Claude Code task ({ASSISTANT_NAME} project)",
                "" if result.get("ok") else result.get("error", "")[:160])
    return JSONResponse(result, status_code=200 if result.get("ok") else 400)
