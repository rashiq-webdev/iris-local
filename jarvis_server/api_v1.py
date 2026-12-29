"""/api/v1: the API Iris Desktop uses (Iris 2.0 milestones 3.4 + 6.1).

Signing in: the desktop app runs on this PC and reads the local token file (only this Windows account can read it),
then POST /api/v1/session {"token"} returns a session token it sends as "Authorization: Bearer <session>". Bearer
sessions work only from this PC (127.0.0.1, nothing forwarded by Tailscale) and are marked as the desktop's, so the
token is useless elsewhere. Every approval and safety rule is the same as for the HUD and the phone: these handlers
call the same code.

    POST /api/v1/session        {"token"} -> {"session", "expires"}
    GET  /api/v1/status         what the HUD shows (busy, steps, pending approval, Claude sessions, PC metrics, ...)
    POST /api/v1/chat           {"text", "lang"?, "speak"?} -> {"reply", "tools", "brain", "seconds", "audio"?}
    POST /api/v1/chat/pictures  the same, with up to 8 photos or video stills; answered by the local model without tools
    POST /api/v1/chat/stream    the same, with the reply as it is written (one JSON event per line: text, reset,
                                done/error); POST /api/v1/chat/stop ends only that reply
    POST /api/v1/voice?lang=    raw 16 kHz 16-bit mono PCM -> like chat, plus "heard" (same voice lock and noise gate)
    GET  /api/v1/voice/more?token=   the rest of a long spoken reply
    POST /api/v1/approve        {"id", "allow"}
    POST /api/v1/stop           emergency stop
    GET  /api/v1/agent/...      the AI workspace (jarvis_server/agent_api.py): agent tasks, plan, events, controls, brain
    GET  /api/v1/tasks          recent tasks; /api/v1/tasks/{id} with its events
    POST /api/v1/tasks/{id}/cancel                   stop a task (queued or waiting: now; running: at its next check)
    POST /api/v1/tasks/{id}/answer {"approval_id", "allow"}   answer the question a task is waiting on
    POST /api/v1/agents/answer  a Claude Code / Codex prompt's answer (only options that prompt offered)
    POST /api/v1/claude/send | /api/v1/claude/start | /api/v1/codex/send   {"confirmed": true, ...} like the HUD
    GET  /api/v1/dev/processes  processes Iris started; /{name}/output (secrets scrubbed); POST /{name}/stop
    POST /api/v1/control        the HUD's controls (brain, cloud scope with consent, wake word, keep awake, pause/resume)
    POST /api/v1/settings/local-only {"on", "confirmed"?}  strict local-only mode; off needs this PC + confirmed
    GET  /api/v1/diag/client-stats  the phone live view's own measurements (opt-in ?stats=1; this PC only): scripts/read_client_stats.py
    GET  /api/v1/diag/threads   per-thread CPU time by name (this PC only), for finding idle CPU: scripts/thread_cpu_watch.py
    GET/POST /api/v1/settings/video-engine {"engine": python|auto|rust, "confirmed"?}  which video worker streams the screen; this PC only
    POST /api/v1/settings/mode  {"mode", "confirmed"?}  advanced needs confirmed; while paused only down to safe
    GET  /api/v1/devices        paired devices; POST /api/v1/devices/revoke {"id"}
    GET  /api/v1/models         installed and loaded local models, free video memory; POST /models/unload {"model"}
                                POST /models/install {"model", "confirmed": true} (recommended models only); GET it
                                for the download's progress
    GET  /api/v1/memory         notes, folders, counts; POST /memory/search {"query"}; /memory/forget {"id", "confirmed"};
                                /memory/folders {"action": "add"|"remove", "path"}
    GET  /api/v1/security       mode, grants, cloud consent, voice lock, skills, MCP servers, recent audit (redacted)
    GET  /api/v1/reminders      reminders, watches, notification history; POST /reminders {"when", "message", "repeat"};
                                POST /reminders/{id}/action {"action": "pause"|"resume"|"delete"}; /watches/{id}/delete
    GET  /api/v1/preferences    saved preferences + on/off; POST /preferences {"name", "value"}; /preferences/forget
                                {"name"}; /preferences/enabled {"on"}
    POST /api/v1/settings/roots {"action": "add"|"remove", "path"}   extra folders Iris's file tools may use
    POST /api/v1/settings/grants {"grants": [...]}                   standing approvals (only the grantable ones)
    GET  /api/v1/settings/keys  which of the user's keys are stored (never the keys) and the Claude endpoint;
                                POST {"action": "set"|"remove"|"endpoint", "name"?, "value"?, "url"?} (this PC only)
    GET  /api/v1/updates        check GitHub for a release on request (Desktop on this PC only)
    GET  /api/v1/health         {"ok", "api": 1} (no sign-in; for the app's first-run check)
    WS   /api/v1/events         first message {"session"}; then {"type": "status", ...} whenever something changes
"""
import asyncio
import hashlib
import hmac
import json
import secrets
import time

import anyio
from starlette.responses import JSONResponse, Response
from starlette.routing import Route, WebSocketRoute

import voice_call_server as srv
from jarvis_core import state
from jarvis_server import agent_api, agents, companion, companion_personal, control as control_module, guide as guide_routes, live, memory_v2 as memory_v2_routes, phone_app, voice, web
from jarvis_core.branding import ASSISTANT_NAME

API_VERSION = 1
# The desktop app's own origins (Tauri on Windows serves the UI from http://tauri.localhost; Vite dev on :1420).
ORIGINS = ("http://tauri.localhost", "https://tauri.localhost", "tauri://localhost", "http://localhost:1420")
DESKTOP_SESSION_SECONDS = 7 * 24 * 3600


async def health(request):
    # "pair": whether this listener takes pairing (the private-VPN listener closes it on purpose); the Phone addresses check reads it.
    reply = {"ok": True, "api": API_VERSION, "build": srv.page_build(), "pair": web.transport(request) != "vpn"}
    if web.caller(request).this_pc:  # About shows it; nobody else learns the version without signing in
        from jarvis_core import updates

        reply["version"] = updates.current()
    return JSONResponse(reply)


async def check_updates(request):
    if not web.authorized(request):
        return web.denied()
    if not web.caller(request).this_pc or not web.bearer(request):
        return _error(f"Updates can only be checked from {ASSISTANT_NAME} Desktop on this PC.", 403)
    if request.method != "GET":
        return JSONResponse({"error": "Use GET to check for updates."}, status_code=405, headers={"Allow": "GET"})
    from jarvis_core import updates

    result = await anyio.to_thread.run_sync(updates.check)
    if "error" in result:
        return _error(result["error"], 502)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


async def session(request):
    """Trade the local token for a desktop session. This PC only; the token never leaves it."""
    if not web.helper_local(request):
        return JSONResponse({"error": "The desktop sign-in only works on the PC itself."}, status_code=403)
    try:
        data = await web.json_body(request)
        expected = srv.LOCAL_TOKEN.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):
        return JSONResponse({"error": f"{ASSISTANT_NAME} isn't set up for desktop sign-in yet."}, status_code=403)
    if not expected or not hmac.compare_digest(str(data.get("token", "")), expected):
        state.audit("api", "desktop_login_denied", {})
        return JSONResponse({"error": "Invalid local token."}, status_code=403)
    token = secrets.token_urlsafe(32)
    expires = time.time() + DESKTOP_SESSION_SECONDS
    srv._sessions.add(token, expires, "desktop")
    state.audit("api", "desktop_login", {})
    return JSONResponse({"session": token, "expires": int(expires)})


async def status(request):
    return await live.live(request)


async def chat(request):
    return await voice.text(request)


async def chat_pictures(request):
    return await voice.pictures(request)


async def chat_stream(request):
    return await voice.text_stream(request)


async def chat_stop(request):
    return await voice.text_stream_stop(request)


async def speak(request):
    return await voice.turn(request)


async def speak_more(request):
    return await voice.turn_audio(request)


async def voice_status(request):
    return await voice.voice_status(request)


async def voice_enroll(request):
    return await voice.voice_enroll(request)


async def voice_save(request):
    return await voice.voice_save(request)


async def voice_lock(request):
    return await voice.voice_lock(request)


async def approve(request):
    return await live.approve(request)


async def stop(request):
    return await live.stop(request)


async def approve_voice(request):
    return await live.approve_voice(request)


def _task_view(task):
    """What the app shows; the payload and checkpoint (a task's own working data) stay on the server."""
    keep = ("id", "kind", "title", "state", "attempts", "max_attempts", "next_run", "created", "updated", "channel",
            "result", "error", "cancel_requested")
    view = {key: task.get(key) for key in keep}
    approval = task.get("approval") or {}
    view["approval"] = ({"id": approval.get("id"), "summary": approval.get("summary", "")}
                        if task.get("state") == "waiting_approval" and approval.get("id") else None)
    return view


async def tasks_list(request):
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import tasks

    rows = await anyio.to_thread.run_sync(lambda: tasks.listing(limit=50))
    return JSONResponse({"tasks": [_task_view(task) for task in rows]})


async def task_detail(request):
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import tasks

    task_id = request.path_params["task_id"]
    task = await anyio.to_thread.run_sync(lambda: tasks.get(task_id))
    if not task:
        return JSONResponse({"error": "No such task."}, status_code=404)
    events = await anyio.to_thread.run_sync(lambda: tasks.events(task_id))
    return JSONResponse({"task": _task_view(task), "events": events[-100:]})


async def task_cancel(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "task.cancel")
    if refused:
        return refused
    task_id = request.path_params["task_id"]
    stopped = await anyio.to_thread.run_sync(lambda: srv.task_engine().cancel(task_id))
    state.audit("api", "task_cancel", {"task": task_id[:12], "stopped": bool(stopped)})
    if not stopped:
        return JSONResponse({"error": "That task already finished."}, status_code=409)
    return JSONResponse({"ok": True})


async def task_answer(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "task.answer")
    if refused:
        return refused
    data = await web.json_body(request)
    task_id = request.path_params["task_id"]
    allowed = data.get("allow") is True
    answered = await anyio.to_thread.run_sync(
        lambda: srv.task_engine().answer(task_id, str(data.get("approval_id", "")), allowed))
    state.audit("api", "task_answer", {"task": task_id[:12], "allowed": allowed, "taken": bool(answered)})
    if not answered:
        return JSONResponse({"error": "That question is no longer waiting."}, status_code=409)
    return JSONResponse({"ok": True, "allowed": allowed})


async def agent_answer(request):
    return await agents.claude_approve(request)


async def claude_send(request):
    return await agents.claude_send(request)


async def claude_start(request):
    return await agents.claude_start(request)


async def codex_send(request):
    return await agents.codex_send(request)


async def dev_processes(request):
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import tools_terminal

    return JSONResponse(await anyio.to_thread.run_sync(tools_terminal.list_processes))


async def dev_output(request):
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import tools_terminal

    name = request.path_params["name"]
    try:
        return JSONResponse(await anyio.to_thread.run_sync(lambda: tools_terminal.process_output(name, 80)))
    except (LookupError, OSError) as error:
        return JSONResponse({"error": str(error)}, status_code=404)


async def dev_stop(request):
    """Stop a process Iris started (only those; the app confirms first)."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "dev.stop")
    if refused:
        return refused
    from jarvis_core import tools_terminal

    name = request.path_params["name"]
    try:
        result = await anyio.to_thread.run_sync(lambda: tools_terminal.stop_process(name))
    except (LookupError, OSError) as error:
        return JSONResponse({"error": str(error)}, status_code=404)
    state.audit("api", "dev_process_stop", {"name": name[:40], "stopped": result.get("stopped")})
    srv.record_step("done", f"stopped {name}")
    return JSONResponse(result)


async def control(request):
    return await control_module.control(request)


async def devices(request):
    return await phone_app.app_devices_list(request)


async def devices_revoke(request):
    return await phone_app.app_devices_revoke(request)


async def set_mode(request):
    """Change the permission mode from the desktop app. Advanced needs an explicit confirm; while Iris is paused
    only lowering to safe is allowed (the emergency stop wins)."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "settings.mode")
    if refused:
        return refused
    data = await web.json_body(request)
    mode = data.get("mode")
    if mode not in state.MODES:
        return JSONResponse({"error": "Unknown mode."}, status_code=400)
    previous = state.load_settings()["mode"]
    state.save_settings({"mode": mode})
    state.audit("mode", "changed", {"from": previous, "to": mode, "channel": "desktop"})
    srv.record_step("done", f"mode: {mode}")
    return JSONResponse({"ok": True, "mode": mode})


async def settings_local_only(request):
    """POST /api/v1/settings/local-only {"on": bool, "confirmed"?}: strict local-only mode (docs/intelligence/LOCAL_ONLY.md).
    On: this PC or a paired phone with the assistant grant, also while paused. Off: this PC only, confirmed."""
    if not web.authorized(request):
        return web.denied()
    data = await web.json_body(request)  # an unreadable body is refused (415 / 413 / 400) by the app's BodyError handler
    if not isinstance(data, dict) or not isinstance(data.get("on"), bool):
        return _error('Send {"on": true} or {"on": false}.')
    refused = await web.check(request, "settings.local_only")
    if refused:
        return refused
    previous = bool(state.load_settings().get("local_only_mode"))
    state.save_settings({"local_only_mode": data["on"]})
    state.audit("local_only", "on" if data["on"] else "off",
                {"was": previous, "channel": web.caller(request).channel})
    srv.record_step("done", "strict local-only mode: " + ("on" if data["on"] else "off"))
    return JSONResponse({"ok": True, "local_only_mode": data["on"]})


async def video_engine_status(request):
    """GET /api/v1/settings/video-engine: the engine setting and what a new stream would use (assistant grant)."""
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import video_stream

    return JSONResponse(video_stream.engine_status())


async def act_mode_status(request):
    """GET /api/v1/settings/act-mode: the chosen acting mode, the one in force and the Drive consent (this PC only)."""
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import act_modes

    return JSONResponse(act_modes.status(), headers={"Cache-Control": "no-store"})


async def settings_act_mode(request):
    """POST /api/v1/settings/act-mode {"act_mode": "drive"|"background"|"guide"|"dry_run", "confirmed"?}: this PC only. Drive
    needs confirmed (and records the one-time drive_mode grant on a migrated install). Writes the legacy dry_run and guide_mode
    settings in step. While paused only a stricter mode is accepted."""
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import act_modes

    refused = await web.check(request, "settings.act_mode")
    if refused:
        return refused
    data = await web.json_body(request)
    if not isinstance(data, dict) or data.get("act_mode") not in act_modes.MODES:
        return _error("Send {\"act_mode\": \"drive\"}, \"background\", \"guide\" or \"dry_run\".")
    try:
        result = act_modes.choose(data["act_mode"], confirmed=data.get("confirmed") is True)
    except ValueError as error:
        return _error(error)
    return JSONResponse({"ok": True, **result})


async def settings_video_engine(request):
    """POST /api/v1/settings/video-engine {"engine": "python"|"auto"|"rust", "confirmed"?}: this PC only; auto or rust need
    confirmed. Choosing "auto" records the owner's acceptance of the native worker; "python" is always the safe way back. The
    worker still falls back to Python by itself if the native one fails before its first frame."""
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import video_stream

    refused = await web.check(request, "settings.video_engine")
    if refused:
        return refused
    data = await web.json_body(request)  # an unreadable body is refused (415 / 413 / 400) by the app's BodyError handler
    if not isinstance(data, dict) or data.get("engine") not in ("python", "auto", "rust"):
        return _error('Send {"engine": "python"}, {"engine": "auto"} or {"engine": "rust"}.')
    previous = state.load_settings().get("video_engine", "python")
    changes = {"video_engine": data["engine"]}
    if data["engine"] == "auto":
        changes["video_engine_native_accepted"] = True
    state.save_settings(changes)
    state.audit("video_engine", "chosen", {"from": previous, "to": data["engine"], "channel": web.caller(request).channel})
    return JSONResponse({"ok": True, **video_stream.engine_status()})


async def audio_engine_status(request):
    """GET /api/v1/settings/audio-engine: the PC-sound engine setting and what a new session would use (assistant grant)."""
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import audio_stream

    return JSONResponse(audio_stream.engine_status())


async def settings_audio_engine(request):
    """POST /api/v1/settings/audio-engine {"engine": "python"|"auto"|"rust"}: this PC only; auto or rust need confirmed. "auto"
    records the owner's acceptance of the native worker; "python" is always the safe way back. The microphone and Talk through
    PC never use the native worker, whatever this says."""
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import audio_stream

    refused = await web.check(request, "settings.audio_engine")
    if refused:
        return refused
    data = await web.json_body(request)  # an unreadable body is refused (415 / 413 / 400) by the app's BodyError handler
    if not isinstance(data, dict) or data.get("engine") not in ("python", "auto", "rust"):
        return _error('Send {"engine": "python"}, {"engine": "auto"} or {"engine": "rust"}.')
    previous = state.load_settings().get("audio_engine", "python")
    changes = {"audio_engine": data["engine"]}
    if data["engine"] == "auto":
        changes["audio_engine_native_accepted"] = True
    state.save_settings(changes)
    state.audit("audio_engine", "chosen", {"from": previous, "to": data["engine"], "channel": web.caller(request).channel})
    return JSONResponse({"ok": True, **audio_stream.engine_status()})


async def secure_screen_status(request):
    """GET /api/v1/settings/secure-screen: whether lock screen viewing is on and the helper can do it."""
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import secure_screen

    from jarvis_core import unlock

    on = secure_screen.enabled()
    # "control" too: without it the desktop's "enrolled phone may tap" switch always showed off, whatever was saved (2026-12-19).
    return JSONResponse({"on": on, "installed": secure_screen.available(), "control": on and secure_screen.control_enabled(),
                         "helper": await anyio.to_thread.run_sync(unlock.helper_state), "can_set_up": unlock.can_set_up()})


async def settings_secure_screen(request):
    """POST /api/v1/settings/secure-screen {"on": bool, "confirmed"?}: view the lock screen and Windows prompts on a paired
    device (jarvis_core/secure_screen.py). On: this PC and confirmed. Off: any signed-in device with the assistant grant."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "settings.secure_screen")
    if refused:
        return refused
    data = await web.json_body(request)  # an unreadable body is refused (415 / 413 / 400) by the app's BodyError handler
    if not isinstance(data, dict) or not isinstance(data.get("on"), bool):
        return _error('Send {"on": true} or {"on": false}.')
    previous = bool(state.load_settings().get("secure_screen_view"))
    changes = {"secure_screen_view": data["on"]}
    if not data["on"]:
        changes["secure_screen_control"] = False  # control rests on viewing: switching viewing off switches control off with it
    state.save_settings(changes)
    state.audit("secure_screen", "on" if data["on"] else "off", {"was": previous, "channel": web.caller(request).channel})
    return JSONResponse({"ok": True, "on": data["on"]})


async def settings_unlock_setup(request):
    """POST /api/v1/settings/unlock-setup {"confirmed": true}: install or repair the unlock helper (Windows' administrator prompt
    appears on this PC). This PC only: a phone can't start an administrator install."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "settings.unlock_setup")
    if refused:
        return refused
    from jarvis_core import unlock

    result = await anyio.to_thread.run_sync(unlock.launch_setup)
    return JSONResponse(result, status_code=200 if result.get("ok") else 500)


async def settings_unlock_enrol(request):
    """POST /api/v1/settings/unlock-enrol {"confirmed": true, "remove": false}: open the enrolment window so a phone can control the
    lock screen. This PC only. Windows' administrator prompt appears and the person types the fingerprint the phone shows."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "settings.unlock_enrol")
    if refused:
        return refused
    try:
        data = json.loads(await web.read_limited(request, 1024) or b"{}")
    except (web.BodyTooLarge, ValueError):
        return _error("Send JSON.", 400)
    from jarvis_core import unlock

    result = await anyio.to_thread.run_sync(lambda: unlock.launch_enrol(
        remove=bool(isinstance(data, dict) and data.get("remove")), show_key=bool(isinstance(data, dict) and data.get("showKey"))))
    return JSONResponse(result, status_code=200 if result.get("ok") else 500)


_secure_audit = {"at": 0.0}
_control_audit = {"at": 0.0, "count": 0}


async def settings_secure_screen_control(request):
    """POST /api/v1/settings/secure-screen-control {"on": bool, "confirmed"?}: let an enrolled phone tap and type on the lock screen.
    On: this PC and confirmed, and viewing must already be on. Off: any signed-in device with the assistant grant."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "settings.secure_screen_control")
    if refused:
        return refused
    data = await web.json_body(request)  # an unreadable body is refused (415 / 413 / 400) by the app's BodyError handler
    if not isinstance(data, dict) or not isinstance(data.get("on"), bool):
        return _error('Send {"on": true} or {"on": false}.')
    if data["on"] and not state.load_settings().get("secure_screen_view"):
        return _error("Turn on viewing the lock screen first.", 409)
    previous = bool(state.load_settings().get("secure_screen_control"))
    state.save_settings({"secure_screen_control": data["on"]})
    state.audit("secure_screen", "control_on" if data["on"] else "control_off", {"was": previous, "channel": web.caller(request).channel})
    return JSONResponse({"ok": True, "on": data["on"]})


async def secure_screen_input(request):
    """POST /api/v1/screen/secure/input: ONE tap, key or text, signed by an enrolled phone (jarvis_core/secure_screen.request_input).
    The body is the phone's signed JSON, relayed to the SYSTEM helper unchanged: the helper, not this server, decides whether the
    signature is good. Needs a paired device with the screen.view, screen.secure and screen.secure.control grants, both settings on,
    Iris not paused and not in safe mode. Nothing typed is ever logged here."""
    if not web.authorized(request):
        return web.denied()
    who = web.caller(request)
    if "json" not in request.headers.get("content-type", ""):
        return _error("Send JSON.", 415)
    try:
        body = json.loads(await web.read_limited(request, 2048) or b"{}")
    except web.BodyTooLarge:
        return _error("That input is too large.", 413)
    except ValueError:
        return _error("Send JSON.", 400)
    if not isinstance(body, dict):
        return _error("Send a JSON object.", 400)
    refused = await web.check(request, "screen.secure.input", quiet=True)  # rules first: grant, safe mode, pause (an "allowed" line per keystroke would show the typing rhythm)
    if refused:
        return refused
    if not who.device:  # only a paired phone: a PIN browser or the PC itself has no key to sign with
        return _error("Only a paired phone can control the lock screen.", 403)
    for grant in ("screen.view", "screen.secure"):
        refused = web.capability_refused(request, grant)
        if refused:
            return refused
    from jarvis_core import secure_screen as secure

    settings_now = state.load_settings()
    if not (settings_now.get("secure_screen_view") and settings_now.get("secure_screen_control")):
        return JSONResponse({"error": f"Controlling the lock screen is off. Turn it on in {ASSISTANT_NAME} Desktop > Settings.",
                             "reason": "off"}, status_code=403)
    if not secure.available():
        return JSONResponse({"error": "Lock screen control isn't set up on this PC.", "reason": "not_installed"}, status_code=503)
    result = await anyio.to_thread.run_sync(secure.request_input, body)
    now = time.monotonic()
    _control_audit["count"] += 1
    if now - _control_audit["at"] >= 10:  # one line every ten seconds with a count: the kind of action, never what was typed
        state.audit("secure_screen", "control", {"events": _control_audit["count"], "channel": who.channel})
        _control_audit["at"], _control_audit["count"] = now, 0
    if result.get("ok"):
        return JSONResponse({"ok": True, "detail": result.get("detail", "")})
    status = 403 if result.get("detail") == "not authorised" else 409 if result.get("reason") == "not_locked" else 422 if result.get("reason") == "bad_text" else 503 if result.get("reason") in ("unsafe_folder", "text_off", "no_key") else 429 if result.get("reason") == "busy" else 502
    return JSONResponse({"error": result.get("detail", "Not done."), "reason": result.get("reason", "failed")}, status_code=status)


async def secure_screen_key(request):
    """GET /api/v1/screen/secure/key: the helper's public typing key and its fingerprint, for a paired phone that may view and control
    the lock screen. The phone pins it (after the owner compared the fingerprint with the enrolment window) and encrypts typed text to it."""
    if not web.authorized(request):
        return web.denied()
    who = web.caller(request)
    if not who.device:
        return _error("Only a paired phone can type on the lock screen.", 403)
    for grant in ("screen.view", "screen.secure"):
        refused = web.capability_refused(request, grant)
        if refused:
            return refused
    if state.paused():
        return _error(f"{ASSISTANT_NAME} is paused.", 409)
    from jarvis_core import secure_screen as secure

    settings_now = state.load_settings()
    if not (settings_now.get("secure_screen_view") and settings_now.get("secure_screen_control")):
        return JSONResponse({"error": f"Controlling the lock screen is off. Turn it on in {ASSISTANT_NAME} Desktop > Settings.",
                             "reason": "off"}, status_code=403)
    found = await anyio.to_thread.run_sync(secure.text_key)
    if found is None:
        return JSONResponse({"error": "Typing isn't set up on this PC yet: in Settings > Lock screen press Repair unlock.",
                             "reason": "no_key"}, status_code=503)
    return JSONResponse(found, headers={"Cache-Control": "no-store"})


async def secure_screen(request):
    """GET /api/v1/screen/secure: one JPEG of the lock screen or a Windows permission prompt, view only. Needs the setting
    on, this device's screen.view AND screen.secure grants, and Iris not paused. 409 {"reason": "not_locked"} when the
    normal desktop is showing (use the ordinary screen view)."""
    if not web.authorized(request):
        return web.denied()
    who = web.caller(request)
    if not (who.device or who.this_pc):  # a PIN-signed browser session has no per-device grants to check
        return _error(f"The lock screen can only be viewed from a paired device or {ASSISTANT_NAME} on this PC.", 403)
    refused = web.capability_refused(request, "screen.view")
    if refused:
        return refused
    if state.paused():
        return _error(f"{ASSISTANT_NAME} is paused.", 409)
    from jarvis_core import secure_screen as secure

    if not secure.enabled():
        return JSONResponse({"error": f"Viewing the lock screen is off. Turn it on in {ASSISTANT_NAME} Desktop > Settings.",
                             "reason": "off"}, status_code=403)
    if not secure.available():
        from jarvis_core import unlock

        return JSONResponse({"error": "Lock screen viewing isn't set up on this PC. " + unlock.how_to_set_up(),
                             "reason": "not_installed"}, status_code=503)
    result = await anyio.to_thread.run_sync(secure.request_shot)
    if not result.get("ok"):
        status = {"not_locked": 409, "too_fast": 429}.get(result.get("reason"), 502)
        return JSONResponse({"error": result.get("detail", "No frame."), "reason": result.get("reason", "failed")},
                            status_code=status, headers={"Retry-After": "1"} if status == 429 else None)
    now = time.monotonic()
    if now - _secure_audit["at"] > 60:  # once a minute, never the picture
        _secure_audit["at"] = now
        state.audit("secure_screen", "viewed", {"desktop": result["desktop"], "channel": web.caller(request).channel})
    return Response(result["jpeg"], media_type="image/jpeg",
                    headers={"Cache-Control": "no-store", "X-Jarvis-Desktop": result["desktop"]})


async def models(request):
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import gpu, tools_misc

    def gather():
        try:
            found = tools_misc.local_models()
        except Exception:  # noqa: BLE001 - Ollama not running: say so
            found = {"installed": [], "loaded": [], "error": "The local AI engine isn't answering. Restart the PC; if that doesn't help, open Settings, About, Repair " + ASSISTANT_NAME + " on the PC."}
        try:
            found["free_vram_mb"] = gpu.free_mb()
        except Exception:  # noqa: BLE001
            found["free_vram_mb"] = None
        from jarvis_core import hardware
        from jarvis_core import models as model_registry

        try:
            found["recommendation"] = hardware.recommendation()
        except Exception:  # noqa: BLE001
            found["recommendation"] = None

        found["providers"] = model_registry.catalog(state.load_settings())  # which brains can be used (v2 5.4)
        return found

    return JSONResponse(await anyio.to_thread.run_sync(gather))


def _deep_configured(settings):
    return settings.get("deep_brain") == "colibri" and bool(settings.get("colibri_model"))


async def models_deep(request):
    """The optional Colibri deep brain: set up? running? (Iris Desktop on this PC only; never the key.)"""
    if not web.authorized(request):
        return web.denied()
    if not web.caller(request).this_pc:
        return _error(f"Only {ASSISTANT_NAME} Desktop on this PC manages the deep brain.", 403)
    from jarvis_core import colibri_engine, models as model_registry

    def gather():
        settings = state.load_settings()
        configured = _deep_configured(settings)
        return {"configured": configured, "running": colibri_engine.running(settings),
                "model": str(settings.get("colibri_model") or ""), "url": model_registry.colibri_url(settings) or "",
                "vram_gb": float(settings.get("colibri_vram_gb", 5)),
                "note": "" if configured else "Colibri is not set up."}

    return JSONResponse(await anyio.to_thread.run_sync(gather))


async def models_deep_control(request):
    """Start (confirmed, this PC only; can take minutes) or stop (also while paused) the Colibri deep brain."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "models.deep")
    if refused:
        return refused
    from jarvis_core import colibri_engine

    data = await web.json_body(request)
    action = data.get("action") if isinstance(data, dict) else None
    if action not in ("start", "stop"):
        return _error("Expected action to be start or stop.")
    try:
        if action == "start":
            settings = await anyio.to_thread.run_sync(state.load_settings)
            if not _deep_configured(settings):
                return _error("Colibri is not set up. Run: iris-settings deep-brain colibri --model-dir <folder>", 409)
            await anyio.to_thread.run_sync(colibri_engine.start, settings)
        else:
            await anyio.to_thread.run_sync(colibri_engine.stop)
    except RuntimeError as error:
        return _error(str(error), 409)
    return JSONResponse({"ok": True, "running": action == "start"})


async def models_unload(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "models.unload")
    if refused:
        return refused
    from jarvis_core import tools_misc

    name = str((await web.json_body(request)).get("model", ""))

    def unload():
        loaded = {item["name"] for item in tools_misc.local_models()["loaded"]}
        if name not in loaded:
            raise LookupError("That model isn't loaded.")
        return tools_misc.unload_model(name)

    try:
        result = await anyio.to_thread.run_sync(unload)
    except LookupError as error:
        return JSONResponse({"error": str(error)}, status_code=404)
    state.audit("api", "model_unloaded", {"model": name[:60]})
    return JSONResponse(result)


async def models_install_status(request):
    if not web.authorized(request):  # web.needs() checks a paired device's grant only; sign-in is the handler's job
        return web.denied()
    from jarvis_core import tools_misc

    return JSONResponse(tools_misc.pull_status())


async def models_install(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "models.install")
    if refused:
        return refused
    from jarvis_core import tools_misc

    data = await web.json_body(request)
    name = str(data.get("model", "")) if isinstance(data, dict) else ""
    try:
        result = await anyio.to_thread.run_sync(tools_misc.start_pull, name)
    except ValueError as error:
        return _error(str(error))
    except RuntimeError as error:
        return _error(str(error), 409)
    state.audit("api", "model_install_started", {"model": name[:60]})
    return JSONResponse(result)


# The keys a user can bring (Credential Manager names) and what each one is for. Storing a key never turns a cloud
# brain on: that stays a separate choice, with its own consent.
# The list is server-driven (the desktop shows whatever it gets): the OpenAI-compatible providers added by key come
# from jarvis_core/cloud_compat.py, each under its own Credential Manager name. "google" is shared by the Gemini voices
# and the Gemini cloud brain.
def _key_slots():
    from jarvis_core import cloud_compat

    slots = {"anthropic": ("Claude", ""), "groq": ("Groq", ""),
             "google": ("Google AI Studio (Gemini voices and the Gemini cloud brain)", "")}
    for provider in cloud_compat.COMPAT.values():
        if provider.secret not in slots:
            slots[provider.secret] = (provider.label, provider.note)
    return slots


KEYS = {name: label for name, (label, _note) in _key_slots().items()}


def _keys_view():
    from jarvis_core import cloud_compat, secret_store

    settings = state.load_settings()
    custom = cloud_compat.custom_config(settings)
    return {"keys": [{"name": name, "label": label, "note": note, "stored": secret_store.has_secret(name)}
                     for name, (label, note) in _key_slots().items()],
            "claude_endpoint": str(settings.get("claude_base_url") or ""),
            # The custom endpoint's address and model are not secrets; its key is under "custom" above.
            "custom_endpoint": {"base_url": custom["base_url"], "model": custom["model"], "tools": custom["tools"]}
            if custom else {"base_url": "", "model": "", "tools": False}}


APP_PAGE = "https://openiris.in/download/#android"      # where a new phone gets the app


async def connect_remote(request):
    """GET /api/v1/connect/remote: phone access over the user's own Tailscale (read-only; this PC only): installed,
    signed in, HTTPS certificates, whether Iris is published to the tailnet, this PC's address, next steps."""
    if not web.authorized(request):
        return web.denied()
    if not web.caller(request).this_pc:
        return _error(f"Only on the PC itself ({ASSISTANT_NAME} Desktop).", 403)
    from jarvis_core import remote_access

    found = await anyio.to_thread.run_sync(remote_access.status)
    return JSONResponse({**found, "app_page": APP_PAGE, "app_qr_svg": qr_svg(APP_PAGE)})


async def connect_remote_setup(request):
    """GET: how the one-button phone access set-up is going. POST {"confirmed": true}: start or carry on; {"stop": true}: stop.
    This PC only (jarvis_core/phone_access.py)."""
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import phone_access

    if request.method == "POST":
        refused = await web.check(request, "connect.remote.setup")  # first: the rule is this-PC-only, reads the body, is audited
        if refused:
            return refused
        if (await web.json_body(request)).get("stop") is True:
            await anyio.to_thread.run_sync(phone_access.cancel)
        else:
            phone_access.start()
    elif not web.caller(request).this_pc:
        return _error(f"Only on the PC itself ({ASSISTANT_NAME} Desktop).", 403)
    return JSONResponse(phone_access.view())


async def connect_alt_status(request):
    """GET /api/v1/connect/alt: the guided "other ways to connect" setup (WireGuard + DuckDNS) next to Tailscale: the
    state of each step. This PC only. Never any key, token or phone config."""
    if not web.authorized(request):
        return web.denied()
    if not web.caller(request).this_pc:
        return _error(f"Only on the PC itself ({ASSISTANT_NAME} Desktop).", 403)
    from jarvis_core import remote_alt

    return JSONResponse(await anyio.to_thread.run_sync(remote_alt.status), headers={"Cache-Control": "no-store"})


async def _alt_post(request, action, work):
    """The shared shape of the guided-setup POST routes: signed in, permission (this PC only), bounded JSON body,
    then `work(data)` off the event loop. A fixed-sentence AltError is a 400; nothing else is echoed."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, action)
    if refused:
        return refused
    data = await web.json_body(request)
    from jarvis_core import remote_alt

    try:
        result = await anyio.to_thread.run_sync(lambda: work(remote_alt, data))
    except remote_alt.AltError as error:
        return _error(str(error))
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


def _alt_duckdns(remote_alt, data):
    if "subdomain" not in data and "token" not in data and "updater" not in data and not data.get("update_now"):
        raise remote_alt.AltError("Send a name, a token, updater, or update_now.")
    result = remote_alt.set_duckdns(data.get("subdomain"), data.get("token"), data.get("updater"))
    if data.get("update_now") is True:
        result["update"] = remote_alt.update_now()
    return {"ok": True, **result}


async def connect_alt_duckdns(request):
    """POST /api/v1/connect/alt/duckdns {subdomain?, token?, updater?, update_now?}: the DuckDNS name (a file), the
    token (Windows Credential Manager only, never echoed), the 5-minute updater on or off, or one update now."""
    return await _alt_post(request, "connect.alt.duckdns", _alt_duckdns)


async def connect_alt_forget(request):
    """POST /api/v1/connect/alt/forget: remove the DuckDNS token from Credential Manager and stop the updater."""
    return await _alt_post(request, "connect.alt.forget", lambda remote_alt, data: remote_alt.forget_duckdns())


async def connect_alt_wireguard(request):
    """POST /api/v1/connect/alt/wireguard {port?}: make the WireGuard key pair for this PC and the phone. The phone's
    config comes back ONCE (text; the screen draws the QR); the PC's config is written under the data folder."""
    def work(remote_alt, data):
        result = remote_alt.generate(data.get("port"))
        result["qr_svg"] = qr_svg(result["phone_config"])
        return result

    return await _alt_post(request, "connect.alt.wireguard", work)


async def connect_alt_check(request):
    """POST /api/v1/connect/alt/check: run the diagnostics (DNS at DuckDNS and a public resolver, the public address, the
    WireGuard service). Reads only; says what it cannot verify."""
    return await _alt_post(request, "connect.alt.check", lambda remote_alt, data: remote_alt.diagnose())


async def connect_addresses(request):
    """GET /api/v1/connect/addresses: every address this PC can be reached at, which one the phone app can be given, with
    a QR for each usable one. This PC only. No network probes here (the check is a separate call)."""
    if not web.authorized(request):
        return web.denied()
    if not web.caller(request).this_pc:
        return _error(f"Only on the PC itself ({ASSISTANT_NAME} Desktop).", 403)
    from jarvis_core import phone_addresses

    return JSONResponse(await anyio.to_thread.run_sync(lambda: phone_addresses.view(qr_svg)),
                        headers={"Cache-Control": "no-store"})


async def _addresses_post(request, action, work):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, action)
    if refused:
        return refused
    data = await web.json_body(request)
    from jarvis_core import phone_addresses

    try:
        result = await anyio.to_thread.run_sync(lambda: work(phone_addresses, data))
    except phone_addresses.AddressError as error:
        return _error(str(error))
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


async def connect_addresses_check(request):
    """POST /api/v1/connect/addresses/check {id}: does this address answer as the PC, asked live from this PC."""
    return await _addresses_post(request, "connect.addresses.check",
                                 lambda module, data: module.check(str(data.get("id", ""))[:200], qr_svg))


async def connect_addresses_custom(request):
    """POST /api/v1/connect/addresses/custom {action: "add" | "remove", address}: the owner's own list (https host names or
    IPv4 only; the same rule as the phone app). While paused only removing works."""
    def work(module, data):
        action = data.get("action")
        if action == "add":
            return {"ok": True, "address": module.add_custom(data.get("address"))}
        if action == "remove":
            return {"ok": True, "address": module.remove_custom(data.get("address"))}
        raise module.AddressError('Send {"action": "add" or "remove", "address": "..."}.')

    return await _addresses_post(request, "connect.addresses.custom", work)


async def settings_keys(request):
    """GET /api/v1/settings/keys: which keys are stored (yes/no only: a key is never sent back) and the Claude
    endpoint."""
    if not web.authorized(request):
        return web.denied()
    if not web.caller(request).this_pc:
        return _error(f"Keys can only be managed on the PC itself ({ASSISTANT_NAME} Desktop).", 403)
    return JSONResponse(await anyio.to_thread.run_sync(_keys_view))


async def settings_keys_change(request):
    """POST /api/v1/settings/keys {"action": "set", "name", "value"} | {"action": "remove", "name"} |
    {"action": "endpoint", "url"} ("" = Anthropic directly). The same storage and side effects as iris-settings."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "settings.keys")
    if refused:
        return refused
    from jarvis_core import runtime, secret_store

    data = await web.json_body(request)
    if not isinstance(data, dict):
        return _error("Expected a JSON object.")
    action, name = data.get("action"), data.get("name")
    if action in ("set", "remove") and name not in KEYS:
        return _error("Unknown key.")

    def change():
        if action == "set":
            secret_store.set_secret(name, str(data.get("value") or ""))   # ValueError if it isn't key-shaped
        elif action == "remove":
            secret_store.delete_secret(name)
            settings = state.load_settings()
            if name == "anthropic" and settings.get("cloud_provider") == "claude":
                state.save_settings({"cloud_provider": "groq"})
            elif name == "groq":
                state.save_settings({"cloud_brain": False})
            elif name == "google":
                state.save_settings({"tamil_voice": "local", "english_voice": "local"})
            # Removing the key of the cloud brain in use turns the cloud brain off (it would have no key to use).
            if name != "anthropic" and name == runtime.CLOUD_PROVIDERS[runtime.cloud_choice(settings)[0]][1]:
                state.save_settings({"cloud_brain": False})
        elif action == "custom_endpoint":
            from jarvis_core import cloud_compat

            url = str(data.get("url") or "").strip()
            if not url:   # clearing it
                state.save_settings({"custom_endpoint": {}})
                if state.load_settings().get("cloud_provider") == "custom":
                    state.save_settings({"cloud_brain": False, "cloud_provider": "groq"})
            else:
                try:
                    saved = cloud_compat.check_custom_endpoint(url, str(data.get("model") or "").strip(),
                                                               data.get("tools") is True)
                except cloud_compat.EndpointRefused as error:
                    raise ValueError(str(error)) from error
                state.save_settings({"custom_endpoint": saved})
        elif action == "endpoint":
            url = str(data.get("url") or "").strip()
            try:
                runtime.claude_base_url({"claude_base_url": url})   # only a proxy on this PC, or https
            except RuntimeError as error:
                raise ValueError(str(error)) from error
            state.save_settings({"claude_base_url": url})
        else:
            raise ValueError("action must be set, remove, endpoint or custom_endpoint.")
        return _keys_view()

    try:
        result = await anyio.to_thread.run_sync(change)
    except ValueError as error:
        return _error(str(error))
    state.audit("api", f"key_{action}", {"name": name} if action in ("set", "remove") else {"endpoint_set": bool(
        str(data.get("url") or "").strip())})
    return JSONResponse(result)


async def memory_overview(request):
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import memory

    def gather():
        return {"status": memory.status(), "notes": memory.notes(100), "folders": memory.folders()}

    return JSONResponse(await anyio.to_thread.run_sync(gather))


async def memory_search(request):
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import memory

    query = str((await web.json_body(request)).get("query", ""))[:300]
    try:
        return JSONResponse({"results": await anyio.to_thread.run_sync(lambda: memory.search(query, 10))})
    except ValueError as error:
        return JSONResponse({"error": str(error)}, status_code=400)


async def chat_sessions_list(request):
    """GET /api/v1/chat/sessions: the chats kept on this PC, newest first {id, title, updated, created, count, channel}."""
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import chat_sessions

    viewer = chat_sessions.owner_of(web.caller(request))  # this PC sees every chat; a phone or remote page only its own
    return JSONResponse({"enabled": chat_sessions.enabled(), "sessions": await anyio.to_thread.run_sync(chat_sessions.listing, viewer)},
                        headers={"Cache-Control": "no-store"})


async def chat_session_get(request):
    """GET /api/v1/chat/sessions/{session_id}: one chat with all its messages."""
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import chat_sessions

    session = await anyio.to_thread.run_sync(chat_sessions.get, request.path_params["session_id"],
                                             chat_sessions.owner_of(web.caller(request)))
    if session is None:
        return _error("That chat isn't kept on this PC.", 404)
    return JSONResponse(session, headers={"Cache-Control": "no-store"})


_net_check = {"at": 0.0, "ms": None}


async def net_check_get(request):
    """GET /api/v1/net/check: how long this PC takes to open a connection to a public address (its internet), for the phone's live-screen
    lag diagnosis. The address is a well-known public resolver; nothing is sent. Cached for 8 seconds so a phone cannot make the PC probe in a loop."""
    if not web.authorized(request):
        return web.denied()
    started = time.monotonic()
    if started - _net_check["at"] > 8:
        def probe():
            import socket

            best = None
            for host in ("1.1.1.1", "8.8.8.8"):
                t0 = time.monotonic()
                try:
                    with socket.create_connection((host, 443), timeout=2.5):
                        ms = int((time.monotonic() - t0) * 1000)
                    best = ms if best is None else min(best, ms)
                except OSError:
                    continue
            return best

        _net_check["ms"] = await anyio.to_thread.run_sync(probe)
        _net_check["at"] = time.monotonic()
    return JSONResponse({"internet_ms": _net_check["ms"], "handled_ms": int((time.monotonic() - started) * 1000)},
                        headers={"Cache-Control": "no-store"})


async def web_search_get(request):
    """GET /api/v1/web/search?q=...: a public web search run on this PC for a paired phone (its voice assistant has no search of its
    own). Read-only; the results are untrusted text. Refused while paused; the query is capped; nothing is opened on either device."""
    if not web.authorized(request):
        return web.denied()
    if state.paused():
        return _error(f"{ASSISTANT_NAME} is paused.", 409)
    query = (request.query_params.get("q") or "").strip()[:300]
    if not query:
        return _error("Say what to search for.", 400)
    from jarvis_core import tools_misc

    result = await anyio.to_thread.run_sync(lambda: tools_misc.web_search(query, 5))
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


async def chat_session_resume(request):
    """POST /api/v1/chat/sessions/{session_id}/resume: make Iris remember that chat's last exchanges, so the next message
    carries on from it. Refused while a request is running."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "chat.resume")
    if refused:
        return refused
    from jarvis_core import chat_sessions

    if srv._turn_lock.locked():
        return _error(f"{ASSISTANT_NAME} is working on a request. Try again when it is done.", 409)
    seeded = await anyio.to_thread.run_sync(chat_sessions.resume, request.path_params["session_id"],
                                            chat_sessions.owner_of(web.caller(request)))
    if seeded is None:
        return _error("That chat isn't kept on this PC.", 404)
    state.audit("chat_history", "resume", {"exchanges": seeded, "channel": web.caller(request).channel})
    return JSONResponse({"ok": True, "remembered": seeded})


async def chat_session_delete(request):
    """POST /api/v1/chat/sessions/{session_id}/delete: forget one kept chat (this PC only)."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "chat.delete")
    if refused:
        return refused
    from jarvis_core import chat_sessions

    gone = await anyio.to_thread.run_sync(chat_sessions.delete, request.path_params["session_id"])
    state.audit("chat_history", "delete", {"found": gone})
    return JSONResponse({"ok": True, "deleted": 1 if gone else 0})


async def chat_sessions_delete_all(request):
    """POST /api/v1/chat/sessions/delete-all {"confirmed": true}: forget every kept chat (this PC only, confirmed)."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "chat.delete", {"all": True})
    if refused:
        return refused
    from jarvis_core import chat_sessions

    count = await anyio.to_thread.run_sync(chat_sessions.delete_all)
    state.audit("chat_history", "delete_all", {"count": count})
    return JSONResponse({"ok": True, "deleted": count})


async def memory_forget(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "memory.forget")
    if refused:
        return refused
    from jarvis_core import memory

    data = await web.json_body(request)
    try:
        note_id = int(data.get("id"))
    except (TypeError, ValueError):
        return JSONResponse({"error": "Which note?"}, status_code=400)
    return JSONResponse(await anyio.to_thread.run_sync(lambda: memory.forget_note(note_id)))


async def memory_folders(request):
    """Add or remove an indexed folder (the user's own choice in the app, like `iris-settings memory`)."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "memory.folders")
    if refused:
        return refused
    from jarvis_core import memory

    data = await web.json_body(request)
    action, path = data.get("action"), str(data.get("path", "")).strip()
    try:
        if action == "add":
            folder = await anyio.to_thread.run_sync(lambda: memory.add_folder(path))
            counts = await anyio.to_thread.run_sync(memory.reindex)
            return JSONResponse({"ok": True, "folder": folder, "indexed": counts})
        if action == "remove":
            removed = await anyio.to_thread.run_sync(lambda: memory.remove_folder(path))
            return JSONResponse({"ok": True, "folder": removed})
    except (ValueError, PermissionError, LookupError) as error:
        return JSONResponse({"error": str(error)}, status_code=400)
    return JSONResponse({"error": "Unknown action."}, status_code=400)


async def security(request):
    if not web.authorized(request):
        return web.denied()

    def gather():
        from jarvis_core import app_devices, diagnostics, mcp_client, skill_store, voiceprint

        settings = state.load_settings()
        consent = settings.get("cloud_consent") or {}
        servers = {name: {"tools": {tool: info.get("risk", "consequential")
                                    for tool, info in record.get("tools", {}).items()},
                          "approved": record.get("approved", "")}
                   for name, record in mcp_client.registry().items()}
        skills = {name: {"version": record.get("version"), "highest_risk": record.get("highest_risk"),
                         "approved": record.get("approved")} for name, record in skill_store.registry().items()}
        recent = diagnostics.recent_audit(60)[::-1]
        return {"mode": settings["mode"], "local_only_mode": bool(settings.get("local_only_mode")),
                "modes": list(state.MODES), "grants": settings.get("grants", []),
                "grantable": list(state.GRANTABLE), "approved_roots": settings.get("approved_roots", []),
                "paused": state.paused(),
                "cloud": {**_cloud_with_keyed_providers(srv._cloud_status(settings), settings),
                          "scope": settings.get("cloud_scope", "safe"), "consent_since": consent.get("since")},
                "voice_lock": voiceprint.status(), "auto_sign_in": srv.AUTO_SIGN_IN.exists(),
                "devices": len(app_devices.devices()), "skills": skills, "mcp_servers": servers,
                "wake_word": bool(settings.get("wake_word")), "audit": recent[:40]}

    return JSONResponse(await anyio.to_thread.run_sync(gather), headers={"Cache-Control": "no-store"})


def _cloud_with_keyed_providers(status, settings):
    """The HUD's brain choices plus the OpenAI-compatible providers that have a key (and, for the custom endpoint, a
    saved address). Each lists its models; picking one never needs more than the key's presence, and nothing turns on
    by itself."""
    from jarvis_core import cloud_compat, runtime
    from jarvis_core.secret_store import has_secret

    options = list(status.get("options") or [])
    for provider in cloud_compat.COMPAT.values():
        if has_secret(provider.secret) and cloud_compat.is_ready(provider.id, settings):
            options.append({"id": provider.id, "label": provider.label, "vendor": provider.label,
                            "models": cloud_compat.model_options(provider.id, settings),
                            "model": cloud_compat.compat_model(provider.id, settings),
                            "any_model": provider.any_model, "chat_only": not cloud_compat.tools_allowed(
                                provider.id, settings), "note": provider.note})
    current = status.get("current")
    if runtime.cloud_choice(settings)[0] in cloud_compat.COMPAT:
        current = runtime.cloud_choice(settings)[0]
    return {**status, "options": options, "key": bool(options), "current": current}


def _error(error, status=400):
    return JSONResponse({"error": str(error)}, status_code=status)


async def reminders_overview(request):
    if not web.authorized(request):
        return web.denied()
    import reminders

    def gather():
        return {"reminders": reminders.list_reminders(state.ROOT)[-100:], "watches": reminders.list_watches(state.ROOT),
                "notifications": reminders.history(state.ROOT, 30)}

    return JSONResponse(await anyio.to_thread.run_sync(gather))


async def reminders_add(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "reminders.add")
    if refused:
        return refused
    import reminders

    data = await web.json_body(request)
    when, message, repeat = str(data.get("when", "")).strip(), str(data.get("message", "")).strip(), data.get("repeat", "none")
    try:
        added = await anyio.to_thread.run_sync(lambda: reminders.add(state.ROOT, when, message, repeat=repeat))
    except (ValueError, OSError) as error:
        return _error(error)
    state.audit("api", "reminder_added", {"repeat": repeat})
    return JSONResponse({"ok": True, "reminder": added})


async def reminders_action(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "reminders.change")
    if refused:
        return refused
    import reminders

    action = (await web.json_body(request)).get("action")
    try:
        entry = int(request.path_params["entry_id"])
    except ValueError:
        return _error("Which reminder?")
    if action == "delete":
        await anyio.to_thread.run_sync(lambda: reminders.remove(state.ROOT, entry))
    elif action in ("pause", "resume"):
        await anyio.to_thread.run_sync(lambda: reminders.set_paused(state.ROOT, entry, action == "pause"))
    else:
        return _error("Unknown action.")
    return JSONResponse({"ok": True})


async def watches_delete(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "watches.delete")
    if refused:
        return refused
    import reminders

    try:
        watch = int(request.path_params["watch_id"])
    except ValueError:
        return _error("Which watch?")
    await anyio.to_thread.run_sync(lambda: reminders.remove_watch(state.ROOT, watch))
    return JSONResponse({"ok": True})


async def preferences(request):
    if not web.authorized(request):
        return web.denied()
    import personal_memory

    enabled = not (state.ROOT / "memory-disabled").exists()
    items = await anyio.to_thread.run_sync(lambda: personal_memory.run("list", root=state.ROOT)) if enabled else {}
    return JSONResponse({"enabled": enabled, "items": items})


async def preferences_set(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "preferences.set")
    if refused:
        return refused
    import personal_memory

    data = await web.json_body(request)
    try:
        result = await anyio.to_thread.run_sync(
            lambda: personal_memory.run("set", str(data.get("name", "")), str(data.get("value", "")), root=state.ROOT))
    except ValueError as error:
        return _error(error)
    return JSONResponse({"ok": True, **result})


async def preferences_forget(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "preferences.forget")
    if refused:
        return refused
    import personal_memory

    name = str((await web.json_body(request)).get("name", ""))
    try:
        return JSONResponse(await anyio.to_thread.run_sync(lambda: personal_memory.run("forget", name, root=state.ROOT)))
    except ValueError as error:
        return _error(error)


async def preferences_enabled(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "preferences.enabled")
    if refused:
        return refused
    import personal_memory

    on = (await web.json_body(request)).get("on") is True
    await anyio.to_thread.run_sync(lambda: personal_memory.run("enable" if on else "disable", root=state.ROOT))
    state.audit("api", "preferences_enabled", {"on": on})
    return JSONResponse({"ok": True, "enabled": on})


def check_root(path):
    """An extra folder for Iris's file tools: an existing local folder, never a drive root, a network share,
    Windows, Program Files or Iris's own data (the classic dashboard's rules, plus the last two)."""
    import os
    from pathlib import Path

    raw = str(path or "").strip().strip('"')
    if not raw or raw.startswith(("\\\\", "//")):
        raise ValueError("Use a folder on this PC (not a network share).")
    folder = Path(os.path.abspath(raw))
    if not folder.is_dir():
        raise ValueError(f"{folder} isn't a folder.")
    folder = folder.resolve()
    blocked = [Path(os.environ.get("SystemRoot", r"C:\Windows")), Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
               Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")), state.ROOT]
    if folder == Path(folder.anchor) or any(folder == b.resolve() or b.resolve() in folder.parents for b in blocked):
        raise PermissionError(f"Drive roots, Windows, Program Files and {ASSISTANT_NAME}'s own data can't be approved.")
    return str(folder)


async def settings_roots(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "settings.roots")
    if refused:
        return refused
    data = await web.json_body(request)
    roots = list(state.load_settings()["approved_roots"])
    try:
        if data.get("action") == "add":
            folder = check_root(data.get("path"))
            roots = sorted({*roots, folder})
        elif data.get("action") == "remove":
            target = str(data.get("path", ""))
            roots = [item for item in roots if item != target]
        else:
            return _error("Unknown action.")
    except (ValueError, PermissionError) as error:
        return _error(error)
    state.save_settings({"approved_roots": roots})
    state.audit("api", "approved_roots", {"action": data.get("action"), "count": len(roots)})
    return JSONResponse({"ok": True, "approved_roots": roots})


async def settings_grants(request):
    if not web.authorized(request):
        return web.denied()
    grants = (await web.json_body(request)).get("grants")
    if not isinstance(grants, list) or any(grant not in state.GRANTABLE for grant in grants):
        return _error(f"Grants must be from: {', '.join(state.GRANTABLE)}")
    adds = bool(set(grants) - set(state.load_settings().get("grants", [])))
    refused = await web.check(request, "settings.grants", {"adds": adds})  # while paused: only taken away
    if refused:
        return refused
    state.save_settings({"grants": sorted(set(grants))})
    state.audit("api", "grants", {"grants": sorted(set(grants))})
    return JSONResponse({"ok": True, "grants": sorted(set(grants))})


async def connect_devices(request):
    """Every paired device with its type, status and permission grants, and the capability labels (Connect C1)."""
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import app_devices

    return JSONResponse({"devices": app_devices.devices(), "capabilities": app_devices.CAPABILITIES,
                         "max": app_devices.max_devices(), "types": list(app_devices.TYPES)})


async def connect_device_update(request):
    """The owner's changes to one device: name, type, trusted, preferred, grants (only from this PC)."""
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import app_devices

    device_id = request.path_params["device_id"]
    data = await web.json_body(request)
    current = app_devices.info(device_id)
    grants = data.get("grants")
    adds = isinstance(grants, list) and bool(set(grants) - set((current or {}).get("grants", [])))
    refused = await web.check(request, "connect.device", {"adds": adds})  # while paused: grants only taken away
    if refused:
        return refused
    if current is None:
        return _error("No such device.", 404)
    try:
        updated = app_devices.update(device_id, name=data.get("name"), trusted=data.get("trusted"),
                                     preferred=data.get("preferred"), grants=grants, kind=data.get("type"),
                                     accept_key=data.get("accept_key"))
    except (ValueError, LookupError) as error:
        return _error(error)
    if data.get("accept_key") is True:
        # A replaced pinned key ends every web session this device opened (VPN review, 2026-12-03): a cookie made
        # with the old key must not outlive it. The phone signs in again with the new key.
        srv._sessions.drop_device(device_id)
    return JSONResponse({"ok": True, "device": updated})


async def connect_pin(request):
    """Signing in with the call PIN from another device: whether it works and what such a browser may do (this PC only).
    POST {"remote_sign_in"?: true|false, "grants"?: [...]}; while paused it can only be narrowed. {"unlock": true} lets
    callers locked out by wrong PINs try again; {"new_pin": true, "confirmed": true} makes a new PIN, which is in this answer
    only, and unpairs every device (voice_call_server.change_pin)."""
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import app_devices, permissions

    settings = state.load_settings()
    if request.method == "GET":
        refused = await web.check(request, "connect.pin", {"adds": False}, quiet=True)
        if refused:
            return refused
    else:
        data = await web.json_body(request)
        on, grants, unlock, new = (data.get(name) for name in ("remote_sign_in", "grants", "unlock", "new_pin"))
        known = isinstance(grants, list) and all(g in permissions.REMOTE_WEB_CHOICES for g in grants)
        stored = settings.get("remote_web_grants")
        adds = unlock is not None or on not in (None, False) or (grants is not None and not (
            known and set(grants) <= set(stored if isinstance(stored, list) else ())))
        refused = await web.check(request, "connect.pin", {"adds": adds})
        if refused:
            return refused
        if new is not None:
            if new is not True or data.get("confirmed") is not True:
                return _error("A new PIN removes every paired phone and signs out every browser. Send confirmed: true to go ahead.")
            pin = srv.new_pin()
            await anyio.to_thread.run_sync(srv.change_pin, pin)
            return JSONResponse({"ok": True, "pin": pin})
        if unlock is not None:
            if unlock is not True:
                return _error("Send unlock: true.")
            await anyio.to_thread.run_sync(srv._login_guard.reset)
            on = settings.get("remote_pin_sign_in") is True  # nothing else changes
        if (on is None and grants is None) or (on is not None and not isinstance(on, bool)) or (grants is not None and not known):
            return _error("Send remote_sign_in (true or false), or grants from: " + ", ".join(permissions.REMOTE_WEB_CHOICES) + ".")
        change = {**({} if on is None else {"remote_pin_sign_in": on}),
                  **({} if grants is None else {"remote_web_grants": [g for g in permissions.REMOTE_WEB_CHOICES if g in grants]})}
        settings = await anyio.to_thread.run_sync(state.save_settings, change)
        state.audit("connect_pin", "changed", {"remote_sign_in": settings["remote_pin_sign_in"], "grants": settings["remote_web_grants"]})
    on = settings.get("remote_pin_sign_in") is True
    stored = settings.get("remote_web_grants")
    pinned = any(d["identity"]["state"] == "pinned" for d in app_devices.devices())
    return JSONResponse({"remote_sign_in": on, "grants": [g for g in permissions.REMOTE_WEB_CHOICES if isinstance(stored, list) and g in stored],
                         "choices": {g: app_devices.CAPABILITIES[g] for g in permissions.REMOTE_WEB_CHOICES},
                         "suggest_off": on and pinned, "short_pin": len(str(srv.settings()["call_pin"])) < 8,
                         "locked": await anyio.to_thread.run_sync(srv._login_guard.locked)})


async def connect_lan_status(request):
    """The local-network connection: on/off, port, this PC's home-network addresses, certificate fingerprint."""
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import connect_lan

    return JSONResponse(await anyio.to_thread.run_sync(connect_lan.status))


async def connect_lan_set(request):
    """Turn the local-network connection on or off (this PC only; while paused only off)."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "connect.lan")  # first, before anything about the request is answered
    if refused:
        return refused
    data = await web.json_body(request)
    if not isinstance(data, dict) or not isinstance(data.get("enabled"), bool):
        return _error("Send {\"enabled\": true or false}.")
    from jarvis_core import connect_lan

    change = {"connect_lan_enabled": data["enabled"]}
    if data.get("port") is not None:
        try:
            port = int(data["port"])
        except (TypeError, ValueError):
            return _error("The port must be a number.")
        if not 1024 <= port <= 65535 or port == srv.PORT:
            return _error(f"Choose a port from 1024 to 65535 (not {ASSISTANT_NAME}'s own).")
        change["connect_lan_port"] = port
    state.save_settings(change)
    state.audit("connect_lan", "turned_on" if data["enabled"] else "turned_off", {})
    return JSONResponse({"ok": True, **(await connect_lan.apply(srv.build_app))})


async def privacy_status(request):
    """Privacy Mode: supported here (and why not), on or off, since when, why it last ended."""
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import privacy_mode

    return JSONResponse(await anyio.to_thread.run_sync(privacy_mode.status))


async def privacy_set(request):
    """Turn Privacy Mode on (the PC's screens go dark, only the virtual monitor stays) or off (screens back, then
    Windows locks). Needs the device's "privacy" grant; turning it on must be confirmed; while paused only off."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "privacy.set")
    if refused:
        return refused
    data = await web.json_body(request)
    if not isinstance(data, dict) or not isinstance(data.get("on"), bool):
        return _error("Send {\"on\": true or false}.")
    if data["on"] and srv.pc_locked():
        return _error("The PC is locked. Sign in on the PC first.", 423)
    from jarvis_core import privacy_mode

    who = web.caller(request)
    try:
        if data["on"]:
            result = await anyio.to_thread.run_sync(lambda: privacy_mode.turn_on(who.device, who.channel))
        else:
            result = await anyio.to_thread.run_sync(lambda: privacy_mode.turn_off("turned off from " + who.channel))
    except RuntimeError as error:
        return _error(str(error), 409)
    except OSError as error:
        return _error(f"Windows refused the display change: {error}", 500)
    return JSONResponse({"ok": True, **result})


async def notifications_list(request):
    """The phones' recent notifications, for Iris Desktop on this PC only (memory only; never logged)."""
    if not web.authorized(request):
        return web.denied()
    if not web.caller(request).this_pc:
        return _error(f"Only {ASSISTANT_NAME} Desktop on this PC shows phone notifications.", 403)
    from jarvis_core import app_devices, connect_notifications

    names = {d["id"]: d["name"] for d in app_devices.devices()}
    listed = await anyio.to_thread.run_sync(connect_notifications.listing)
    return JSONResponse({"devices": [{"id": device, "name": names.get(device, "Phone"), "items": items}
                                     for device, items in listed.items()],
                         **connect_notifications.settings()})


async def notifications_change(request):
    """{"op": "dismiss", "device", "key"} | {"op": "mute", "package", "muted"} | {"op": "toast", "on"} |
    {"op": "clear"}: only at the PC."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "connect.notifications")
    if refused:
        return refused
    from jarvis_core import connect_notifications

    data = await web.json_body(request)
    op = data.get("op")
    try:
        if op == "dismiss":
            connect_notifications.dismiss(str(data.get("device", "")), data.get("key"))
        elif op == "mute":
            connect_notifications.set_muted(data.get("package"), data.get("muted") is True)
        elif op == "toast":
            connect_notifications.set_toast(data.get("on") is True)
        elif op == "clear":
            connect_notifications.clear()
        else:
            return _error("op must be dismiss, mute, toast or clear.")
    except ValueError as error:
        return _error(error)
    if op in ("mute", "toast"):
        state.audit("connect_notifications", op, {"on": data.get("on") if op == "toast" else data.get("muted")})
    return JSONResponse({"ok": True, **connect_notifications.settings()})


def _clipboard_refused():
    """Never while the PC is locked, Iris is paused or the other Windows account is on screen."""
    from jarvis_core import sessions

    if state.paused():
        return _error(f"{ASSISTANT_NAME} is paused.", 409)
    if srv.pc_locked():
        return _error("The PC is locked.", 423)
    if sessions.delegate(sessions.SCREEN):
        return _error("The other Windows account is on screen.", 409)
    return None


async def clipboard_pc_read(request):
    """The PC's clipboard for a device with the "clipboard" grant: {"text"}, or {"held": why} (password managers'
    private copies, files, sign-in links, password-like text: best effort), or {"empty": true}. Audited without
    content."""
    refused = _clipboard_refused()
    if refused:
        return refused
    from jarvis_core import connect_clipboard

    try:
        found = await anyio.to_thread.run_sync(connect_clipboard.read_pc)
    except OSError as error:
        return _error(error, 409)
    who = web.caller(request)
    connect_clipboard.record("to phone", who.device or "this-pc", found.get("text", ""), found.get("held", ""))
    state.audit("connect_clipboard", "read", {"device": who.device, "held": bool(found.get("held")),
                                               "length": len(found.get("text", ""))})
    return JSONResponse(found)


async def clipboard_pc_write(request):
    """Put a device's text on the PC's clipboard (kept out of Windows' clipboard history and cloud clipboard)."""
    refused = await web.check(request, "clipboard.write")
    if refused:
        return refused
    refused = _clipboard_refused()
    if refused:
        return refused
    from jarvis_core import connect_clipboard

    data = await web.json_body(request)
    text = data.get("text") if isinstance(data, dict) else None
    if not isinstance(text, str) or not text:
        return _error("Send {\"text\": ...}.")
    if len(text) > connect_clipboard.TEXT_MAX:
        return _error(f"At most {connect_clipboard.TEXT_MAX} characters.", 413)
    try:
        await anyio.to_thread.run_sync(connect_clipboard.write_pc, text)
    except Exception as error:  # noqa: BLE001 - pywin32 raises its own error type, not OSError: say so, don't crash
        return _error(f"Couldn't use the PC's clipboard: {getattr(error, 'strerror', None) or error}"[:200], 409)
    who = web.caller(request)
    connect_clipboard.record("to PC", who.device or "this-pc", text)
    state.audit("connect_clipboard", "written", {"device": who.device, "length": len(text)})
    return JSONResponse({"ok": True})


async def clipboard_settings(request):
    """For Iris Desktop on this PC: which devices get the PC's copies by themselves, and what crossed lately."""
    if not web.authorized(request):
        return web.denied()
    if not web.caller(request).this_pc:
        return _error(f"Only {ASSISTANT_NAME} Desktop on this PC shows the clipboard history.", 403)
    from jarvis_core import connect_clipboard

    return JSONResponse({"auto": connect_clipboard.auto_devices(), "history": connect_clipboard.history()})


async def diag_client_stats(request):
    """GET /api/v1/diag/client-stats: what the phone's live view measured about itself (fps it drew, decode time, round trip, route),
    from pages opened with ?stats=1 (jarvis_core/client_stats.py). This PC only; numbers only, newest last, in memory."""
    if not web.authorized(request):
        return web.denied()
    if not web.caller(request).this_pc:
        return _error(f"Only {ASSISTANT_NAME} on this PC shows the phone's measurements.", 403)
    from jarvis_core import client_stats

    return JSONResponse({"reports": client_stats.snapshot()}, headers={"Cache-Control": "no-store"})


async def diag_threads(request):
    """GET /api/v1/diag/threads: every thread's cumulative CPU time by name (jarvis_core.diagnostics.thread_cpu), to find what
    burns idle CPU: read it twice a few seconds apart (scripts/thread_cpu_watch.py) and subtract. This PC only; names and
    numbers, nothing else."""
    if not web.authorized(request):
        return web.denied()
    if not web.caller(request).this_pc:
        return _error(f"Only {ASSISTANT_NAME} on this PC shows its thread diagnostics.", 403)
    from jarvis_core import diagnostics

    return JSONResponse(await anyio.to_thread.run_sync(diagnostics.thread_cpu))


async def clipboard_settings_change(request):
    """{"device", "on"}: send the PC's copies to that device by itself (latest only, a minute at most), or stop;
    {"op": "clear"}: forget the history. Only at the PC; while paused only off."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "connect.clipboard")
    if refused:
        return refused
    from jarvis_core import app_devices, connect_clipboard

    data = await web.json_body(request)
    if data.get("op") == "clear":
        connect_clipboard.clear()
        return JSONResponse({"ok": True})
    device = str(data.get("device", ""))
    if app_devices.info(device) is None:
        return _error("No such device.", 404)
    on = data.get("on") is True
    if on and not app_devices.allowed(device, "clipboard"):
        return _error("Allow \"Share the clipboard\" for that device in My devices first.", 409)
    auto = connect_clipboard.set_auto(device, on)
    state.audit("connect_clipboard", "auto_on" if on else "auto_off", {"device": device})
    return JSONResponse({"ok": True, "auto": auto})


async def continuity_send(request):
    """From Iris Desktop to a phone (C9): {"device", "kind": "link"|"text"|"file"|"ring"|"ring_stop"|"media",
    "url"|"text"|"path"|"action"}. Queued with an expiry; delivered only while the device keeps its grant.
    "Sent" means queued, not that the phone acted (ringing and media also need the phone's own switch)."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "connect.continuity")
    if refused:
        return refused
    from jarvis_core import app_devices, connect_continuity, device_commands

    data = await web.json_body(request)
    device, kind = str(data.get("device", "")), data.get("kind")
    if app_devices.info(device) is None:
        return _error("No such device.", 404)
    if not app_devices.allowed(device, "continuity"):
        return _error("Allow \"Send links, text and files; ring the phone; media controls\" for it in My devices.", 409)
    try:
        if kind == "link":
            url, host = connect_continuity.check_url(data.get("url"))
            device_commands.queue(device, "link", url=url)
            detail = {"host": host}
        elif kind == "text":
            text = str(data.get("text") or "")[:5000]
            if not text:
                return _error("Type something to send.")
            device_commands.queue(device, "text", text=text)
            detail = {"length": len(text)}
        elif kind == "file":
            sent = await anyio.to_thread.run_sync(connect_continuity.send_file, device, data.get("path"))
            detail = {"size": sent["size"]}
        elif kind in ("ring", "ring_stop"):
            device_commands.queue(device, kind)
            detail = {}
        elif kind == "media":
            action = data.get("action")
            if action not in ("play_pause", "next", "previous"):
                return _error("action must be play_pause, next or previous.")
            device_commands.queue(device, "media", action=action)
            detail = {"action": action}
        else:
            return _error("kind must be link, text, file, ring, ring_stop or media.")
    except (ValueError, PermissionError, FileNotFoundError) as error:
        return _error(error)
    state.audit("connect_continuity", f"to_phone_{kind}", {"device": device, **detail})
    return JSONResponse({"ok": True, "sent": True})


async def continuity_pc(request):
    """From a phone to this PC (C9): {"kind": "open_link", "url"} | {"kind": "media", "action"}. The device's
    "continuity" grant; not in safe mode; never while locked, paused or with the other account on screen."""
    refused = await web.check(request, "continuity.pc")
    if refused:
        return refused
    refused = _clipboard_refused()
    if refused:
        return refused
    from jarvis_core import connect_continuity

    data = await web.json_body(request)
    who = web.caller(request)
    try:
        if data.get("kind") == "open_link":
            host = await anyio.to_thread.run_sync(connect_continuity.open_on_pc, data.get("url"))
            state.audit("connect_continuity", "opened_on_pc", {"device": who.device, "host": host})
        elif data.get("kind") == "media":
            await anyio.to_thread.run_sync(connect_continuity.press_media, data.get("action"))
            state.audit("connect_continuity", "pc_media", {"device": who.device, "action": data.get("action")})
        else:
            return _error("kind must be open_link or media.")
    except ValueError as error:
        return _error(error)
    except OSError as error:
        return _error(f"The PC couldn't do that: {error}", 409)
    return JSONResponse({"ok": True})


async def calls_overview(request):
    """Each phone's call state and how the last command went (Iris Desktop on this PC only)."""
    if not web.authorized(request):
        return web.denied()
    if not web.caller(request).this_pc:
        return _error(f"Only {ASSISTANT_NAME} Desktop on this PC shows calls.", 403)
    from jarvis_core import connect_calls

    return JSONResponse({"devices": connect_calls.overview()})


async def calls_command(request):
    """{"device", "kind": "dial"|"answer"|"decline"|"hangup"|"reply", "number" | "key", "title", "text"}: only from
    Iris Desktop; dialling confirmed; answer/decline only while that phone is ringing. "Sent" means queued."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "connect.calls")
    if refused:
        return refused
    from jarvis_core import app_devices, connect_calls, device_commands

    data = await web.json_body(request)
    device, kind = str(data.get("device", "")), data.get("kind")
    if app_devices.info(device) is None:
        return _error("No such device.", 404)
    if not app_devices.allowed(device, "calls"):
        return _error("Allow \"Calls and messages from the PC\" for it in My devices.", 409)
    try:
        if kind == "dial":
            device_commands.queue(device, "dial", number=connect_calls.check_number(data.get("number")))
        elif kind in ("answer", "decline"):
            if not connect_calls.ringing(device):
                return _error("That phone isn't ringing.", 409)
            device_commands.queue(device, kind)
        elif kind == "hangup":
            device_commands.queue(device, "hangup")
        elif kind == "reply":
            text = str(data.get("text") or "").strip()[:1000]
            key, title = str(data.get("key") or "")[:200], str(data.get("title") or "")[:120]
            if not text or not key:
                return _error("Which notification, and what reply?")
            device_commands.queue(device, "reply", key=key, title=title, text=text)
        else:
            return _error("kind must be dial, answer, decline, hangup or reply.")
    except ValueError as error:
        return _error(error)
    state.audit("connect_calls", kind, {"device": device})  # never the number or the reply text
    return JSONResponse({"ok": True, "sent": True})


def pairing_link(secret, address=None):
    """What the QR code holds: the app opens it, asks the owner to confirm, then redeems the secret (Connect C2).
    With the home-network listener running it also carries that listener's addresses and certificate fingerprint (v=2:
    scanning it is how the phone learns which certificate to trust there); otherwise it holds only the secret and the
    phone redeems it at its own server, as before. address: this PC's Tailscale address when the caller already asked for it."""
    import platform

    from jarvis_core import connect_lan, connect_pairing, remote_access

    lan = connect_lan.status()
    usable = lan["running"] and lan["fingerprint"] and lan["addresses"]
    if not usable:
        # A new phone knows no address yet, and the secret alone led it nowhere. The app never takes a secret together with an
        # address it cannot pin, so this code carries the address and the 6 digits are typed after it.
        address = remote_access.status().get("address") if address is None else address
        if address:
            return connect_pairing.link(addresses=[address], pc=platform.node()[:40])
    return connect_pairing.link(secret=secret, pc=platform.node()[:40], fingerprint=lan["fingerprint"] if usable else "",
                                addresses=[f"{ip}:{lan['port']}" for ip in lan["addresses"]] if usable else ())


def qr_svg(text):
    """The QR code as inline SVG ("" if segno isn't installed: the 6-digit code still works)."""
    try:
        import segno
    except ImportError:
        return ""
    svg = segno.make(text, error="m").svg_inline(scale=6, border=2, dark="#0b1220", light="#ffffff")
    # segno's inline SVG has no namespace (it is meant for pasting into HTML). Shown as an image (data: URL, as the
    # desktop's Pair tab does) a browser then draws a broken picture, so the namespace is added.
    return svg if "xmlns=" in svg.split(">", 1)[0] else svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1)


async def connect_pair_start(request):
    """Start pairing a new device (this PC only, not while paused): a 6-digit code and a QR code, for 5 minutes."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "connect.pair")
    if refused:
        return refused
    import platform

    from jarvis_core import app_devices, connect_lan, connect_pairing, remote_access

    if len(app_devices.devices()) >= app_devices.max_devices():
        return _error(f"{app_devices.max_devices()} devices are already paired. Remove one first.", 409)
    address = (await anyio.to_thread.run_sync(remote_access.status)).get("address") or ""
    pairing = connect_pairing.start()
    link = await anyio.to_thread.run_sync(lambda: pairing_link(pairing["secret"], address))
    lan = connect_lan.status()
    needs_code = "&s=" not in link
    return JSONResponse({"ok": True, "code": pairing["code"], "expires_in": pairing["expires_in"],
                         "qr_svg": qr_svg(link), "link": link, "qr_needs_code": needs_code, "reachable": "&a=" in link,
                         # To type in the app when its QR scan can't take an address (the released Beta 2 app on a new phone).
                         "address": address,
                         # A phone that already has this PC's address (it was paired before): the secret alone, as older app
                         # versions need it. An app that still holds a key refuses the code that carries an address.
                         "again_qr_svg": qr_svg(connect_pairing.link(secret=pairing["secret"], pc=platform.node()[:40]))
                         if needs_code else "",
                         # What the phone shows to compare when the code is typed at the home-network address.
                         "check_code": connect_pairing.check_code(lan["fingerprint"]) if lan["running"] else ""})


async def connect_pair_cancel(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "connect.pair.cancel")
    if refused:
        return refused
    from jarvis_core import connect_pairing

    return JSONResponse({"ok": True, "cancelled": connect_pairing.cancel()})


async def events(websocket):
    """Status pushed when it changes (replaces polling /live). Sign-in is the first message, not the URL, so the
    session never lands in a log."""
    origin = websocket.headers.get("origin", "")
    if origin and origin not in ORIGINS or not web.helper_local(websocket):
        await websocket.close(code=4403)
        return
    await websocket.accept()
    try:
        hello = json.loads(await asyncio.wait_for(websocket.receive_text(), timeout=10))
        entry = srv._sessions.entry(str(hello.get("session", "")))
        if not entry or entry.get("exp", 0) <= time.time() or entry.get("device") != "desktop":
            await websocket.send_json({"type": "error", "error": "Not signed in."})
            await websocket.close(code=4401)
            return
        await websocket.send_json({"type": "hello", "api": API_VERSION})
        last = ""
        while True:
            srv._metrics["wanted"] = time.monotonic()  # someone is watching: keep the PC metrics fresh
            snapshot = await anyio.to_thread.run_sync(live.snapshot)
            text = json.dumps(snapshot, sort_keys=True, default=str)
            digest = hashlib.sha256(text.encode()).hexdigest()
            if digest != last:
                await websocket.send_text(json.dumps({"type": "status", **snapshot}, default=str))
                last = digest
            await asyncio.sleep(1.0 if snapshot.get("busy") else 2.5)
            if srv._sessions.entry(str(hello.get("session", ""))) is None:  # signed out (e.g. new PIN)
                await websocket.close(code=4401)
                return
    except Exception:  # noqa: BLE001 - the app closed or went away
        try:
            await websocket.close()
        except Exception:  # noqa: BLE001
            pass


A = "assistant"  # the grant a paired device needs for these read routes (Connect C1)

ROUTES = [
    Route("/api/v1/health", health), Route("/api/v1/session", session, methods=["POST"]),
    Route("/api/v1/updates", web.needs(A, check_updates)),
    Route("/api/v1/status", web.needs(A, status)), Route("/api/v1/chat", chat, methods=["POST"]),
    Route("/api/v1/chat/pictures", chat_pictures, methods=["POST"]),
    Route("/api/v1/chat/stream", chat_stream, methods=["POST"]), Route("/api/v1/chat/stop", chat_stop, methods=["POST"]),
    Route("/api/v1/chat/sessions", web.needs(A, chat_sessions_list), methods=["GET"]),
    Route("/api/v1/chat/sessions/delete-all", chat_sessions_delete_all, methods=["POST"]),
    Route("/api/v1/chat/sessions/{session_id}", web.needs(A, chat_session_get), methods=["GET"]),
    Route("/api/v1/web/search", web.needs(A, web_search_get), methods=["GET"]),
    Route("/api/v1/net/check", web.needs(A, net_check_get), methods=["GET"]),
    Route("/api/v1/chat/sessions/{session_id}/resume", chat_session_resume, methods=["POST"]),
    Route("/api/v1/chat/sessions/{session_id}/delete", chat_session_delete, methods=["POST"]),
    Route("/api/v1/voice", speak, methods=["POST"]), Route("/api/v1/voice/more", web.needs(A, speak_more)),
    Route("/api/v1/voice/status", web.needs(A, voice_status)), Route("/api/v1/voice/enroll", voice_enroll, methods=["POST"]),
    Route("/api/v1/voice/save", voice_save, methods=["POST"]), Route("/api/v1/voice/lock", voice_lock, methods=["POST"]),
    Route("/api/v1/approve", approve, methods=["POST"]), Route("/api/v1/stop", stop, methods=["POST"]),
    Route("/api/v1/approve/voice", approve_voice, methods=["POST"]),
    Route("/api/v1/tasks", web.needs(A, tasks_list)), Route("/api/v1/tasks/{task_id}", web.needs(A, task_detail)),
    Route("/api/v1/tasks/{task_id}/cancel", task_cancel, methods=["POST"]),
    Route("/api/v1/tasks/{task_id}/answer", task_answer, methods=["POST"]),
    Route("/api/v1/agents/answer", agent_answer, methods=["POST"]),
    Route("/api/v1/claude/send", claude_send, methods=["POST"]),
    Route("/api/v1/claude/start", claude_start, methods=["POST"]),
    Route("/api/v1/codex/send", codex_send, methods=["POST"]),
    Route("/api/v1/dev/processes", web.needs("agents", dev_processes)),
    Route("/api/v1/dev/processes/{name}/output", web.needs("agents", dev_output)),
    Route("/api/v1/dev/processes/{name}/stop", dev_stop, methods=["POST"]),
    Route("/api/v1/control", control, methods=["POST"]),
    Route("/api/v1/settings/mode", set_mode, methods=["POST"]),
    Route("/api/v1/settings/local-only", settings_local_only, methods=["POST"]),
    Route("/api/v1/settings/video-engine", web.needs(A, video_engine_status), methods=["GET"]),
    Route("/api/v1/settings/video-engine", settings_video_engine, methods=["POST"]),
    Route("/api/v1/settings/act-mode", web.needs(A, act_mode_status), methods=["GET"]),
    Route("/api/v1/settings/act-mode", settings_act_mode, methods=["POST"]),
    Route("/api/v1/settings/audio-engine", web.needs(A, audio_engine_status), methods=["GET"]),
    Route("/api/v1/settings/audio-engine", settings_audio_engine, methods=["POST"]),
    Route("/api/v1/settings/secure-screen", web.needs(A, secure_screen_status), methods=["GET"]),
    Route("/api/v1/settings/secure-screen", settings_secure_screen, methods=["POST"]),
    Route("/api/v1/settings/secure-screen-control", settings_secure_screen_control, methods=["POST"]),
    Route("/api/v1/settings/unlock-setup", settings_unlock_setup, methods=["POST"]),
    Route("/api/v1/settings/unlock-enrol", settings_unlock_enrol, methods=["POST"]),
    Route("/api/v1/screen/secure/input", secure_screen_input, methods=["POST"]),
    Route("/api/v1/screen/secure/key", web.needs("screen.secure", secure_screen_key)),
    Route("/api/v1/screen/secure", web.needs("screen.secure", secure_screen)),
    Route("/api/v1/devices", web.needs(A, devices)), Route("/api/v1/devices/revoke", devices_revoke, methods=["POST"]),
    Route("/api/v1/models", web.needs(A, models)), Route("/api/v1/models/unload", models_unload, methods=["POST"]),
    Route("/api/v1/models/deep", web.needs(A, models_deep)),
    Route("/api/v1/settings/keys", web.needs(A, settings_keys)), Route("/api/v1/settings/keys", settings_keys_change, methods=["POST"]),
    Route("/api/v1/models/install", web.needs(A, models_install_status)),
    Route("/api/v1/models/install", models_install, methods=["POST"]),
    Route("/api/v1/models/deep", models_deep_control, methods=["POST"]),
    Route("/api/v1/memory", web.needs(A, memory_overview)), Route("/api/v1/memory/search", web.needs(A, memory_search), methods=["POST"]),
    Route("/api/v1/memory/forget", memory_forget, methods=["POST"]),
    Route("/api/v1/memory/folders", memory_folders, methods=["POST"]),
    Route("/api/v1/security", web.needs(A, security)),
    Route("/api/v1/connect/devices", web.needs(A, connect_devices)),
    Route("/api/v1/connect/devices/{device_id}", connect_device_update, methods=["POST"]),
    Route("/api/v1/connect/pair/start", connect_pair_start, methods=["POST"]),
    Route("/api/v1/connect/pin", connect_pin, methods=["GET", "POST"]),
    Route("/api/v1/connect/lan", web.needs(A, connect_lan_status)),
    Route("/api/v1/connect/remote", web.needs(A, connect_remote)),
    Route("/api/v1/connect/remote/setup", web.needs(A, connect_remote_setup), methods=["GET"]),
    Route("/api/v1/connect/remote/setup", connect_remote_setup, methods=["POST"]),
    Route("/api/v1/connect/alt", web.needs(A, connect_alt_status)),
    Route("/api/v1/connect/addresses", web.needs(A, connect_addresses)),
    Route("/api/v1/connect/privacy", web.needs_device("privacy", privacy_status)),
    Route("/api/v1/connect/notifications", notifications_list),
    Route("/api/v1/connect/clipboard/pc", web.needs_device("clipboard", clipboard_pc_read)),
    Route("/api/v1/connect/clipboard/pc", web.needs_device("clipboard", clipboard_pc_write, gate_only=True),
          methods=["POST"]),
    Route("/api/v1/diag/threads", diag_threads),
    Route("/api/v1/diag/client-stats", diag_client_stats),
    Route("/api/v1/connect/clipboard", clipboard_settings),
    Route("/api/v1/connect/continuity/send", continuity_send, methods=["POST"]),
    Route("/api/v1/connect/calls", calls_overview),
    Route("/api/v1/connect/calls", calls_command, methods=["POST"]),
    Route("/api/v1/connect/continuity/pc", web.needs_device("continuity", continuity_pc, gate_only=True),
          methods=["POST"]),
    Route("/api/v1/connect/clipboard", clipboard_settings_change, methods=["POST"]),
    Route("/api/v1/connect/notifications", notifications_change, methods=["POST"]),
    Route("/api/v1/connect/privacy", web.needs_device("privacy", privacy_set, gate_only=True), methods=["POST"]),
    Route("/api/v1/connect/lan", connect_lan_set, methods=["POST"]),
    Route("/api/v1/connect/alt/duckdns", connect_alt_duckdns, methods=["POST"]),
    Route("/api/v1/connect/alt/forget", connect_alt_forget, methods=["POST"]),
    Route("/api/v1/connect/alt/wireguard", connect_alt_wireguard, methods=["POST"]),
    Route("/api/v1/connect/alt/check", connect_alt_check, methods=["POST"]),
    Route("/api/v1/connect/addresses/check", connect_addresses_check, methods=["POST"]),
    Route("/api/v1/connect/addresses/custom", connect_addresses_custom, methods=["POST"]),
    Route("/api/v1/connect/pair/cancel", connect_pair_cancel, methods=["POST"]),
    Route("/api/v1/reminders", web.needs(A, reminders_overview)), Route("/api/v1/reminders/add", reminders_add, methods=["POST"]),
    Route("/api/v1/reminders/{entry_id}/action", reminders_action, methods=["POST"]),
    Route("/api/v1/watches/{watch_id}/delete", watches_delete, methods=["POST"]),
    Route("/api/v1/preferences", web.needs(A, preferences)), Route("/api/v1/preferences/set", preferences_set, methods=["POST"]),
    Route("/api/v1/preferences/forget", preferences_forget, methods=["POST"]),
    Route("/api/v1/preferences/enabled", preferences_enabled, methods=["POST"]),
    Route("/api/v1/settings/roots", settings_roots, methods=["POST"]),
    Route("/api/v1/settings/grants", settings_grants, methods=["POST"]),
    *agent_api.ROUTES,
    *companion.ROUTES,
    *companion_personal.ROUTES,
    *memory_v2_routes.ROUTES,
    *guide_routes.ROUTES,
    WebSocketRoute("/api/v1/events", events),
]
