"""/api/v1/companion/*: the Companion's authenticated event feed (docs/companion/EVENT_SYSTEM.md).

    GET  /api/v1/companion/events?since=<seq>&limit=50   {"enabled", "events", "cursor", "more", "now"}
    POST /api/v1/companion/events/read     {"ids": [...]}
    POST /api/v1/companion/events/snooze   {"id", "until"}
    POST /api/v1/companion/events/dismiss  {"ids": [...]}
    GET  /api/v1/companion/status          {"enabled", "unread"}
    POST /api/v1/companion/events/clear    this PC only (Jarvis Desktop / the HUD on this PC)

Signed in, and a paired device needs the "assistant" grant (the same one as chat and status). Which device is asking
comes from the request itself (web.caller): read, snooze and dismiss marks are kept per device. While the companion
is off every route answers "enabled": false and records nothing.
"""
import anyio
from starlette.responses import JSONResponse
from starlette.routing import Route

from jarvis_core import companion_events as events
from jarvis_server import web

A = "assistant"
MAX_BODY = 8192
NO_STORE = {"Cache-Control": "no-store"}


def _error(message, status=400):
    return JSONResponse({"error": message}, status_code=status, headers=NO_STORE)


def _viewer(request):
    return web.caller(request).device


async def _json(request):
    """The JSON object in the body, or a refusal response (too large, not JSON, not an object)."""
    try:
        await web.read_limited(request, MAX_BODY)
        data = await request.json()
    except web.BodyTooLarge as error:
        return None, _error(str(error), 413)
    except ValueError:
        return None, _error("Send a JSON body.")
    if not isinstance(data, dict):
        return None, _error("Send a JSON object.")
    return data, None


async def list_events(request):
    if not web.authorized(request):
        return web.denied()
    viewer = _viewer(request)
    since, limit = request.query_params.get("since", "0"), request.query_params.get("limit", "50")
    result = await anyio.to_thread.run_sync(lambda: events.feed(viewer, since, limit))
    return JSONResponse(result, headers=NO_STORE)


async def event_status(request):
    if not web.authorized(request):
        return web.denied()
    viewer = _viewer(request)
    return JSONResponse(await anyio.to_thread.run_sync(lambda: events.status(viewer)), headers=NO_STORE)


async def _post(request, operation):
    if not web.authorized(request):
        return web.denied()
    data, refused = await _json(request)
    if refused is not None:
        return refused
    viewer = _viewer(request)
    return JSONResponse(await anyio.to_thread.run_sync(lambda: operation(viewer, data)), headers=NO_STORE)


def _read(viewer, data):
    return {"enabled": events.enabled(), "changed": events.mark_read(viewer, data.get("ids"))}


def _dismiss(viewer, data):
    return {"enabled": events.enabled(), "changed": events.dismiss(viewer, data.get("ids"))}


def _snooze(viewer, data):
    return {"enabled": events.enabled(), "snoozed": events.snooze(viewer, str(data.get("id", "")), data.get("until"))}


async def mark_read(request):
    return await _post(request, _read)


async def dismiss(request):
    return await _post(request, _dismiss)


async def snooze(request):
    return await _post(request, _snooze)


async def clear(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "companion.clear")  # this PC only
    if refused:
        return refused
    return JSONResponse({"ok": True, "removed": await anyio.to_thread.run_sync(events.clear)}, headers=NO_STORE)


ROUTES = [
    Route("/api/v1/companion/events", web.needs(A, list_events), methods=["GET"]),
    Route("/api/v1/companion/status", web.needs(A, event_status), methods=["GET"]),
    Route("/api/v1/companion/events/read", web.needs(A, mark_read), methods=["POST"]),
    Route("/api/v1/companion/events/snooze", web.needs(A, snooze), methods=["POST"]),
    Route("/api/v1/companion/events/dismiss", web.needs(A, dismiss), methods=["POST"]),
    Route("/api/v1/companion/events/clear", clear, methods=["POST"]),
]
