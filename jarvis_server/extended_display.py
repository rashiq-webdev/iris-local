"""Owner controls and Android viewer binding for Extended display (preview)."""
import json
import logging
from contextlib import asynccontextmanager

import anyio
from starlette.responses import JSONResponse
from starlette.routing import Route

from jarvis_core import extended_display as mode, permissions
from jarvis_server import web
from jarvis_core.branding import ASSISTANT_NAME

LOG = logging.getLogger(__name__)


def _reply(data, code=200):
    return JSONResponse(data, status_code=code, headers={"Cache-Control": "no-store"})


async def _call(fn, *args):
    try:
        return _reply(await anyio.to_thread.run_sync(fn, *args))
    except PermissionError as error:
        return _reply({"error": str(error)}, 403)
    except (OSError, RuntimeError, ValueError) as error:
        return _reply({"error": str(error)}, 409)


def _owner_refused(request, action=None):
    if not web.authorized(request):
        return web.denied()
    who = web.caller(request)
    if action:
        refused = permissions.authorize(action, {}, who)
        if refused is not None:
            message, code = refused
            return _reply({"error": message}, code)
    if not who.this_pc or who.device:
        return _reply({"error": "Open Extended display on this PC."}, 403)
    return None


async def start(request):
    refused = _owner_refused(request, "connect.extended_display.start")
    if refused is not None:
        return refused
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        return _reply({"error": "Send JSON."}, 415)
    try:
        body = await web.read_limited(request, 4096)
        data = json.loads(body)
    except web.BodyTooLarge:
        return _reply({"error": "Request too large."}, 413)
    except ValueError:
        return _reply({"error": "Send JSON."}, 400)
    if not isinstance(data, dict):
        return _reply({"error": "Send a JSON object."}, 400)
    device = data.get("device")
    if not isinstance(device, str) or not 0 < len(device) <= 128:
        return _reply({"error": "Choose a paired phone or tablet."}, 400)
    import voice_call_server as srv
    from jarvis_core import sessions

    if await anyio.to_thread.run_sync(srv.pc_locked):
        return _reply({"error": "Sign in on the PC first."}, 423)
    if await anyio.to_thread.run_sync(sessions.delegate, sessions.SCREEN):
        return _reply({"error": f"Switch back to the {ASSISTANT_NAME} Windows session first."}, 409)
    return await _call(mode.turn_on, device)


async def stop(request):
    refused = _owner_refused(request, "connect.extended_display.stop")
    if refused is not None:
        return refused
    return await _call(mode.turn_off)


async def status(request):
    refused = _owner_refused(request)
    if refused is not None:
        return refused
    return await _call(mode.status)


async def viewer(request):
    if not web.authorized(request):
        return web.denied()
    return await _call(mode.binding, web.caller(request).device)


ROUTES = [
    Route("/api/v1/connect/extended-display/start", start, methods=["POST"]),
    Route("/api/v1/connect/extended-display/stop", stop, methods=["POST"]),
    Route("/api/v1/connect/extended-display/status", status, methods=["GET"]),
    Route("/api/v1/connect/extended-display/viewer", viewer, methods=["GET"]),
]


async def media_monitor(connection, screens, *, watching=False, capture_target=None):
    """Resolve an explicitly tagged video or input request against the transport's own enumeration."""
    session = connection.query_params.get("extended_session")
    if not session:
        raise RuntimeError("The extended display session is missing.")
    who = web.caller(connection)
    bound = await anyio.to_thread.run_sync(
        lambda: mode.binding(who.device, session, watching=watching, capture_target=capture_target))
    i = bound["monitor"]
    if (not 0 <= i < len(screens) or screens[i]["index"] != i
            or any(screens[i][k] != bound[k] for k in ("x", "y", "w", "h"))):
        raise RuntimeError("The virtual monitor moved. Reopen Extended display.")
    return i


async def _sweep():
    while True:
        await anyio.sleep(2)
        try:
            await anyio.to_thread.run_sync(mode.expire)
        except (OSError, RuntimeError, ValueError):
            LOG.exception("Extended display restoration is pending")
            await anyio.sleep(28)


@asynccontextmanager
async def lifespan(app=None):
    try:
        await anyio.to_thread.run_sync(mode.recover)
    except (OSError, RuntimeError, ValueError):
        LOG.exception("Extended display startup restoration is pending")
    async with anyio.create_task_group() as group:
        group.start_soon(_sweep)
        try:
            yield
        finally:
            group.cancel_scope.cancel()
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(mode.recover)
