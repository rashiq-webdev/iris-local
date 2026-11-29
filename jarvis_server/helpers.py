"""The session helpers in other Windows accounts check in here (signed requests only)

Moved out of voice_call_server.build_app() unchanged (Jarvis 2.0 milestone 3.7). Server state and helpers
are reached through `srv` (the voice_call_server module) at call time, so tests that patch server.X still
apply.
"""
import anyio
from jarvis_core import state
from starlette.responses import JSONResponse
from jarvis_server import web


async def helper_poll(request):
    from jarvis_core import sessions

    checked = await web.helper_checked(request)
    if checked is None:
        return JSONResponse({"error": "Not allowed."}, status_code=403)
    user, token, nonce, data = checked
    try:
        session = int(data.get("session"))
    except (TypeError, ValueError):
        return JSONResponse({"error": "Bad session."}, status_code=400)
    # The session must really be this account's (H2: a helper could claim the on-screen session of another
    # account and receive its commands, screen and typed text).
    owner = await anyio.to_thread.run_sync(sessions.session_user, session)
    if owner.casefold() != user.casefold():
        state.audit("session_helper", "refused", {"user": user, "session": session, "why": "not its session"})
        return JSONResponse({"error": "That session isn't yours."}, status_code=403)
    locked = data.get("locked") if isinstance(data.get("locked"), bool) else None
    command = await anyio.to_thread.run_sync(sessions.poll, session, user, locked, limiter=web.long_poll_limiter())
    return web.helper_reply({"command": command} if command else {}, token, nonce)


async def helper_result(request):
    from jarvis_core import sessions

    checked = await web.helper_checked(request)
    if checked is None:
        return JSONResponse({"error": "Not allowed."}, status_code=403)
    user, token, nonce, data = checked
    accepted = sessions.deliver(str(data.get("id", "")), data.get("ok"), data.get("value"), data.get("error"),
                                user=user)
    return web.helper_reply({"ok": accepted}, token, nonce)
