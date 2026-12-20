"""/api/v1/memory/v2/*: inspect, add, edit, delete and export the scoped memory (Intelligence 2.0 M5, jarvis_core/memory_v2.py).

    GET  /api/v1/memory/v2?scope=&key=&q=&limit=&offset=   {"enabled", "items"}; with q, the records that match the words
    GET  /api/v1/memory/v2/item?id=                        one record
    GET  /api/v1/memory/v2/export?scope=&key=              the records as a JSON download
    POST /api/v1/memory/v2/add      {"text", "scope", "key", "sensitive", "importance", "tags"}   needs the setting memory_v2
    POST /api/v1/memory/v2/update   {"id", "text"?, "sensitive"?, "importance"?, "tags"?}         needs the setting memory_v2
    POST /api/v1/memory/v2/delete   {"id", "confirmed": true}                                      works while paused or off

Reads, exports and deletes keep working when the setting is off (turning a feature off must not trap the owner's data).
Reads need the paired device's `assistant` grant, writes go through permissions.authorize (memory.v2.write / .delete).
"""
import anyio
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from jarvis_core import memory_v2 as store
from jarvis_core import state
from jarvis_server import web

A = "assistant"
OFF = "Memory v2 is off. Turn on memory_v2 in settings to add or change memories."


def _error(message, status=400):
    return JSONResponse({"error": message}, status_code=status, headers={"Cache-Control": "no-store"})


async def _run(fn, *args):
    return await anyio.to_thread.run_sync(lambda: fn(*args))


def _number(value, name, default=None):
    if value in (None, ""):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a whole number") from None


async def memory_list(request):
    if not web.authorized(request):
        return web.denied()
    params = request.query_params
    scope, key, query = params.get("scope") or None, params.get("key") or None, params.get("q", "").strip()
    try:
        limit = _number(params.get("limit"), "limit", 100)
        if query:
            items = await _run(lambda: store.search(query, scope, key, limit=limit))
        else:
            items = await _run(lambda: store.list_items(scope, key, limit=limit, offset=_number(params.get("offset"), "offset", 0)))
    except (ValueError, LookupError) as error:
        return _error(str(error))
    return JSONResponse({"enabled": store.enabled(), "items": items}, headers={"Cache-Control": "no-store"})


async def memory_item(request):
    if not web.authorized(request):
        return web.denied()
    try:
        item = await _run(store.get, _number(request.query_params.get("id"), "id", 0))
    except ValueError as error:
        return _error(str(error))
    if item is None:
        return _error("No memory has that id.", 404)
    return JSONResponse({"item": item}, headers={"Cache-Control": "no-store"})


async def memory_export(request):
    if not web.authorized(request):
        return web.denied()
    params = request.query_params
    try:
        data = await _run(lambda: store.export(params.get("scope") or None, params.get("key") or None))
    except ValueError as error:
        return _error(str(error))
    import json

    return Response(json.dumps(data, ensure_ascii=False, indent=2), media_type="application/json",
                    headers={"Cache-Control": "no-store",
                             "Content-Disposition": 'attachment; filename="iris-memory.json"'})


async def _body(request):
    try:
        return await web.json_body(request), None
    except web.BodyError as error:
        return None, _error(str(error), error.status)


async def memory_add(request):
    if not web.authorized(request):
        return web.denied()
    data, bad = await _body(request)
    if bad:
        return bad
    refused = await web.check(request, "memory.v2.write")
    if refused:
        return refused
    if not store.enabled():
        return _error(OFF, 409)
    try:
        item = await _run(lambda: store.add(data.get("text"), data.get("scope", "user"), data.get("key", ""),
                                            source="user", sensitive=data.get("sensitive") is True,
                                            importance=data.get("importance", 0.5), tags=data.get("tags") or ()))
    except ValueError as error:
        return _error(str(error))
    return JSONResponse({"ok": True, "item": item})


async def memory_update(request):
    if not web.authorized(request):
        return web.denied()
    data, bad = await _body(request)
    if bad:
        return bad
    refused = await web.check(request, "memory.v2.write")
    if refused:
        return refused
    if not store.enabled():
        return _error(OFF, 409)
    try:
        item_id = _number(data.get("id"), "id")
        if item_id is None:
            return _error("Which memory?")
        sensitive = data.get("sensitive")
        if sensitive is not None and not isinstance(sensitive, bool):
            return _error("sensitive must be true or false.")
        item = await _run(lambda: store.update(item_id, text=data.get("text"), sensitive=sensitive,
                                               importance=data.get("importance"), tags=data.get("tags")))
    except ValueError as error:
        return _error(str(error))
    if item is None:
        return _error("No memory has that id.", 404)
    return JSONResponse({"ok": True, "item": item})


async def memory_delete(request):
    if not web.authorized(request):
        return web.denied()
    data, bad = await _body(request)
    if bad:
        return bad
    refused = await web.check(request, "memory.v2.delete")
    if refused:
        return refused
    try:
        item_id = _number(data.get("id"), "id")
    except ValueError as error:
        return _error(str(error))
    if item_id is None:
        return _error("Which memory?")
    return JSONResponse({"ok": True, "deleted": await _run(store.delete, item_id), "id": item_id})


ROUTES = [
    Route("/api/v1/memory/v2", web.needs(A, memory_list)),
    Route("/api/v1/memory/v2/item", web.needs(A, memory_item)),
    Route("/api/v1/memory/v2/export", web.needs(A, memory_export)),
    Route("/api/v1/memory/v2/add", memory_add, methods=["POST"]),
    Route("/api/v1/memory/v2/update", memory_update, methods=["POST"]),
    Route("/api/v1/memory/v2/delete", memory_delete, methods=["POST"]),
]
