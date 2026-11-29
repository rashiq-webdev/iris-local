"""The HUD's control buttons (/control): pause, lock, unlock, switch account, brain and scope

Moved out of voice_call_server.build_app() unchanged (Jarvis 2.0 milestone 3.7). Server state and helpers
are reached through `srv` (the voice_call_server module) at call time, so tests that patch server.X still
apply.
"""
import anyio
import assistant
from jarvis_core import state
from starlette.responses import JSONResponse
import voice_call_server as srv
from jarvis_server import web


async def control(request):
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import tools_system

    data = await request.json()
    action = data.get("action")
    # Emergency stop wins (v2 M1/M8), cloud scope "all" needs consent: jarvis_core/permissions.py (v2 3.3).
    refused = await web.check(request, "control")
    if refused:
        return refused
    if action in ("switch", "unlock"):
        refused = await web.check(request, "pc." + action)
        if refused:
            return refused
    if action == "switch":  # like Switch user: the sign-in screen, the account's tile, its PIN (SYSTEM helper)
        from jarvis_core import unlock

        account = str(data.get("account", "")).strip()
        if account.casefold() not in [name.casefold() for name in unlock.accounts()]:
            return JSONResponse({"ok": False, "detail": f"No PIN saved for {account or 'that account'}."},
                                status_code=400)
        result = await anyio.to_thread.run_sync(unlock.request_switch, account)
        srv.record_step("done" if result.get("ok") else "failed", f"switch to {account}", result.get("detail", ""))
        return JSONResponse(result, status_code=200 if result.get("ok") else 409)
    if action == "unlock":  # types the saved PIN on the lock screen (SYSTEM helper, see jarvis_core/unlock.py)
        from jarvis_core import unlock

        result = await anyio.to_thread.run_sync(unlock.request_unlock)
        srv.record_step("done" if result.get("ok") else "failed", "unlock the PC", result.get("detail", ""))
        return JSONResponse(result, status_code=200 if result.get("ok") else 409)
    if action == "cancel":  # the phone card's Stop / ✕: end this request (decline its approval, no more actions)
        state.cancel_requests("phone")  # the phone's requests only; the PC's own keep going
        with srv._live_lock:
            pending = srv.LIVE["pending"]
            if pending:
                pending["answer"] = False
                pending["event"].set()
            busy = srv.LIVE["busy"]
        state.audit("voice_call", "request_stopped", {"busy": busy})
        return JSONResponse({"ok": True, "was_busy": busy})
    if action == "resume":
        state.resume()
        state.audit("resume", "resumed", {"channel": "phone"})
        return JSONResponse({"ok": True, "paused": False})
    if action == "pause":
        stopped = await anyio.to_thread.run_sync(assistant.emergency_stop)
        with srv._live_lock:
            pending = srv.LIVE["pending"]
            if pending:
                pending["event"].set()
        return JSONResponse({"ok": True, "paused": True, "stopped": stopped})
    if action == "wake_set":
        on = bool(data.get("on"))
        state.save_settings({"wake_word": on})
        srv.record_step("done", "wake word: say 'Hey Jarvis' first" if on else "wake word off")
        return JSONResponse({"ok": True, "wake_word": on})
    if action == "scope_set":
        scope = data.get("scope")
        if scope not in ("safe", "all"):
            return JSONResponse({"error": "Unknown scope."}, status_code=400)
        if scope == "all" and data.get("confirmed") is not True:
            # Sending personal data to the cloud needs an explicit yes (v2 2.11), not just a request.
            return JSONResponse({"error": "Confirm first: the cloud brain would see personal data."},
                                status_code=400)
        state.save_settings({"cloud_scope": scope})
        if scope == "all":
            from jarvis_core import runtime

            consent = runtime.record_consent(state.load_settings())
            state.audit("cloud_consent", "given", consent)
        else:
            state.save_settings({"cloud_consent": {}})
            state.audit("cloud_consent", "withdrawn", {})
        srv.record_step("done", "cloud brain: every request" if scope == "all" else "cloud brain: privacy guard on")
        return JSONResponse({"ok": True, "scope": scope})
    if action == "brain_set":
        from jarvis_core.runtime import MESSAGES_MODELS, messages_model_options

        target = str(data.get("target", ""))
        if target == "local":
            state.save_settings({"cloud_brain": False})
            srv.record_step("done", "brain: local only")
            return JSONResponse({"ok": True, "cloud": False})
        if target == "groq" and srv._has_key("groq"):
            state.save_settings({"cloud_brain": True, "cloud_provider": "groq"})
            srv.record_step("done", "brain: Groq (privacy guard on)")
            return JSONResponse({"ok": True, "cloud": True})
        if target in messages_model_options(state.load_settings()) and srv._has_key("anthropic"):
            state.save_settings({"cloud_brain": True, "cloud_provider": "claude", "claude_model": target})
            scope = state.load_settings().get("cloud_scope", "safe")
            srv.record_step("done", f"brain: {MESSAGES_MODELS[target]['label']}"
                                + (" (every request)" if scope == "all" else " (privacy guard on)"))
            return JSONResponse({"ok": True, "cloud": True})
        return JSONResponse({"error": "That brain isn't available (no key or proxy)."}, status_code=409)
    if action in ("brain_cloud", "brain_claude", "brain_local"):
        if action == "brain_local":
            state.save_settings({"cloud_brain": False})
            srv.record_step("done", "brain: local only")
            return JSONResponse({"ok": True, "cloud": False})
        provider, secret, label = (("claude", "anthropic", "Claude Haiku 5.5") if action == "brain_claude"
                                   else ("groq", "groq", "Groq"))
        if not srv._has_key(secret):
            return JSONResponse({"error": f"No {label} key is stored on the PC."}, status_code=409)
        state.save_settings({"cloud_brain": True, "cloud_provider": provider})
        srv.record_step("done", f"brain: {label} cloud (privacy guard on)")
        return JSONResponse({"ok": True, "cloud": True, "provider": provider})
    if action == "keep_awake_off":
        status_now = srv.keep_awake().disable()
        state.audit("voice_call", "keep_awake", {"on": False})
        srv.record_step("done", "keep PC awake: off")
        return JSONResponse({"ok": True, "keep_awake": status_now})
    if state.paused():
        return JSONResponse({"error": "Jarvis is paused. Tap Resume first."}, status_code=409)
    if action == "keep_awake_on":
        status_now = srv.keep_awake().enable(hours=4)
        state.audit("voice_call", "keep_awake", {"on": True, "hours": 4})
        srv.record_step("done", "keep PC awake: on for 4 hours")
        return JSONResponse({"ok": True, "keep_awake": status_now})
    if action in tools_system.MEDIA_KEYS:
        result = tools_system.press_media(action)
    elif action == "lock":
        result = tools_system.lock_computer()
    else:
        return JSONResponse({"error": "Unknown control."}, status_code=400)
    state.audit("voice_call", "control", {"action": action})
    srv.record_step("done", f"control: {action}")
    return JSONResponse(result)
