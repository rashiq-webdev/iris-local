"""/api/v1/guide/*: the desktop overlay's feed of guide drawings (jarvis_core/guide.py, docs/product/GUIDE_MODE.md).

    GET  /api/v1/guide/events?since=<seq>   {"enabled", "overlay", "cursor", "state", "events", "now"}
    POST /api/v1/guide/state                {"state": "idle|listening|working|done"}   this PC only
    POST /api/v1/guide/clear                this PC only
    GET  /api/v1/guide/pill?since=<seq>     {"cursor", "now", "pills": [{id, summary, seconds, left, outcome}]}   confirmation pills
    POST /api/v1/guide/pill/result          {"id", "result": "now"|"cancel"}   this PC only (jarvis_core/pill.py)

Signed in; the overlay is the desktop app on this PC. Drawings are published by the guide tools inside the server,
never by this route, so a paired phone cannot draw on the PC screen. While the setting `overlay_companion` is off the
feed answers overlay:false and no events.
"""
import anyio
from starlette.responses import JSONResponse
from starlette.routing import Route

from jarvis_core import guide, pill
from jarvis_server import web

NO_STORE = {"Cache-Control": "no-store"}


async def events(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "guide.read")  # this PC only: the overlay draws on this PC's screen
    if refused:
        return refused
    try:
        since = max(0, int(request.query_params.get("since", "0")))
    except ValueError:
        since = 0
    if not guide.overlay_enabled():
        return JSONResponse({"enabled": guide.enabled(), "overlay": False, "cursor": 0, "state": "idle",
                             "events": []}, headers=NO_STORE)
    result = await anyio.to_thread.run_sync(lambda: guide.STORE.feed(since))
    return JSONResponse({"enabled": guide.enabled(), "overlay": True, **result}, headers=NO_STORE)


async def set_state(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "guide.state")
    if refused:
        return refused
    try:
        data = await web.json_body(request, 512)
        guide.STORE.set_state(data.get("state"))
    except web.BodyError as error:
        return JSONResponse({"error": str(error)}, status_code=error.status, headers=NO_STORE)
    except guide.GuideError as error:
        return JSONResponse({"error": str(error)}, status_code=400, headers=NO_STORE)
    return JSONResponse({"ok": True}, headers=NO_STORE)


async def clear(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "guide.clear")
    if refused:
        return refused
    guide.STORE.reset()
    return JSONResponse({"ok": True}, headers=NO_STORE)


async def pill_feed(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "guide.read")
    if refused:
        return refused
    try:
        since = max(0, int(request.query_params.get("since", "0")))
    except ValueError:
        since = 0
    return JSONResponse(await anyio.to_thread.run_sync(lambda: pill.STORE.feed(since)), headers=NO_STORE)


async def pill_result(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "guide.pill")
    if refused:
        return refused
    try:
        data = await web.json_body(request, 512)
        row = pill.STORE.tap(data.get("id"), data.get("result"))
    except web.BodyError as error:
        return JSONResponse({"error": str(error)}, status_code=error.status, headers=NO_STORE)
    except guide.GuideError as error:
        return JSONResponse({"error": str(error)}, status_code=400, headers=NO_STORE)
    return JSONResponse({"ok": True, "outcome": row["outcome"]}, headers=NO_STORE)


ROUTES = [
    Route("/api/v1/guide/pill", pill_feed, methods=["GET"]),
    Route("/api/v1/guide/pill/result", pill_result, methods=["POST"]),
    Route("/api/v1/guide/events", events, methods=["GET"]),
    Route("/api/v1/guide/state", set_state, methods=["POST"]),
    Route("/api/v1/guide/clear", clear, methods=["POST"]),
]
