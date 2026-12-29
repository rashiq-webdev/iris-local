"""Routes for "Other PCs" (Iris Connect, PC to PC): this PC's own app uses another paired PC through jarvis_core/pc_link.py.

Every route here answers only Iris on this PC itself. A paired phone, a browser on another device or a caller on the
home-network or VPN listener gets nothing (those listeners close the whole path too), so this PC is never a way through to
the other one. What the other PC allows is decided there, on every call.
"""
import asyncio
import json
import time

import anyio
from starlette.responses import JSONResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocketDisconnect

import voice_call_server as srv
from jarvis_core import pc_link, permissions, state
from jarvis_core.branding import ASSISTANT_NAME
from jarvis_server import web
from jarvis_server.taskutil import cancel_all

ONLY_HERE = f"Only {ASSISTANT_NAME} on this PC can use your other PCs."


def _answer(error):
    return JSONResponse({"error": str(error), "code": error.code}, status_code=error.status)


def _reads(handler, asks=True):
    """A read: signed in, and on this PC. One that asks another PC (or the network) also stops while paused."""

    async def guarded(request):
        if not web.authorized(request):
            return web.denied()
        if not web.caller(request).this_pc:
            return JSONResponse({"error": ONLY_HERE}, status_code=403)
        if asks and state.paused():
            return JSONResponse({"error": f"{ASSISTANT_NAME} is paused.", "code": "paused"}, status_code=409)
        try:
            return await handler(request)
        except pc_link.LinkError as error:
            return _answer(error)

    guarded.__name__, guarded.__doc__ = handler.__name__, handler.__doc__
    return guarded


def _acts(action, handler, raw=False):
    """An action: signed in, and past the permission check (this PC only, not while paused)."""

    async def guarded(request):
        if not web.authorized(request):
            return web.denied()
        refused = await web.check(request, action, raw=raw)
        if refused:
            return refused
        try:
            return await handler(request)
        except pc_link.LinkError as error:
            return _answer(error)

    guarded.__name__, guarded.__doc__ = handler.__name__, handler.__doc__
    return guarded


async def saved(request):
    return JSONResponse({"pcs": await anyio.to_thread.run_sync(pc_link.pcs), "max": pc_link.MAX_PCS})


async def find(request):
    return JSONResponse({"found": await anyio.to_thread.run_sync(pc_link.find)})


async def look(request):
    data = await web.json_body(request)
    return JSONResponse(await anyio.to_thread.run_sync(pc_link.look, str(data.get("address", ""))[:300]))


async def pair(request):
    data = await web.json_body(request)
    pc = await pc_link.pair(str(data.get("address", ""))[:300], str(data.get("code", ""))[:20], str(data.get("name", ""))[:200],
                            str(data.get("fingerprint", ""))[:100])
    srv.record_step("done", "Connected to another PC")
    return JSONResponse({"ok": True, "pc": pc})


async def info(request):
    return JSONResponse(await pc_link.info(request.path_params["pc_id"]))


async def change(request):
    """{"action": "rename", "name"} or {"action": "remove"}."""
    data = await web.json_body(request)
    pc_id = request.path_params["pc_id"]
    if data.get("action") == "rename":
        return JSONResponse({"ok": True, "pc": await anyio.to_thread.run_sync(pc_link.rename, pc_id, data.get("name"))})
    if data.get("action") == "remove":
        return JSONResponse(await pc_link.remove(pc_id))
    return JSONResponse({"error": "action must be rename or remove."}, status_code=400)


async def files(request):
    """The other PC's shared folders, or one folder's contents (?share=&path=)."""
    share, path = request.query_params.get("share", "")[:100], request.query_params.get("path", "")[:2000]
    where = "/api/v1/connect/files" + (f"/list?{pc_link.query(share=share, path=path)}" if share else "")
    return JSONResponse(await pc_link.call(request.path_params["pc_id"], "GET", where))


async def download(request):
    data = await web.json_body(request)
    share, path = str(data.get("share", ""))[:100], str(data.get("path", ""))[:2000]
    if not share or not path:
        return JSONResponse({"error": "Choose a file."}, status_code=400)
    return JSONResponse({"ok": True, **await pc_link.download(request.path_params["pc_id"], share, path)})


async def upload(request):
    """The file's bytes as the body, passed on piece by piece: ?share=&dir=&name=."""
    from jarvis_core import connect_files

    q, length = request.query_params, request.headers.get("content-length", "")
    if not length.isdigit():
        return JSONResponse({"error": "The size of the file is missing."}, status_code=411)
    if int(length) > connect_files.UPLOAD_MAX:
        return JSONResponse({"error": "That file is too big."}, status_code=413)
    return JSONResponse(await pc_link.upload(request.path_params["pc_id"], q.get("share", "")[:100], q.get("dir", "")[:2000],
                                             q.get("name", "")[:200], int(length), request.stream()))


async def clipboard(request):
    data = await web.json_body(request)
    if data.get("action") not in ("take", "send"):
        return JSONResponse({"error": "action must be take or send."}, status_code=400)
    from jarvis_server import api_v1

    refused = api_v1._clipboard_refused()  # locked, or the other Windows account is on screen: it may be somebody else's text
    if refused:
        return refused
    return JSONResponse(await pc_link.clipboard(request.path_params["pc_id"], data["action"]))


# ------------------------------------------------------------------------------------------------ live screen
MAX_WATCHERS = 3
_watching = {"count": 0}  # touched only on the server's event loop
_POINTER = ("move", "click", "double", "right", "scroll", "down", "up")


def _input(message):
    """One input for the other PC, rebuilt from the few fields it takes. None for anything else."""
    action = message.get("action")
    try:
        if action in _POINTER:
            out = {"action": action, "x": min(max(float(message["x"]), 0.0), 1.0), "y": min(max(float(message["y"]), 0.0), 1.0)}
            if action == "scroll":
                out["amount"] = max(-15, min(15, int(message.get("amount", 0))))
            return out
        if action == "type" and isinstance(message.get("text"), str) and message["text"]:
            return {"action": "type", "text": message["text"][:2000]}
        if action == "key" and isinstance(message.get("key"), str):
            return {"action": "key", "key": message["key"][:20]}
    except (KeyError, TypeError, ValueError):
        pass
    return None


async def screen(websocket):
    """The other PC's live screen in this PC's app. First message {"session"}; then the other PC's picture messages come in
    unchanged, and "ack" / "full" and {"type": "input", ...} go out. Inputs are played one after the other, in order."""
    from jarvis_server import api_v1

    origin = websocket.headers.get("origin", "")
    if origin and origin not in api_v1.ORIGINS or not web.helper_local(websocket):
        await websocket.close(code=4403)
        return
    await websocket.accept()
    try:
        hello = json.loads(await asyncio.wait_for(websocket.receive_text(), timeout=10))
        session = str(hello.get("session", ""))
    except (asyncio.TimeoutError, ValueError, AttributeError, KeyError, WebSocketDisconnect, RuntimeError):
        await _close(websocket, 4400, "")
        return

    def signed_in():
        entry = srv._sessions.entry(session)
        return bool(entry and entry.get("exp", 0) > time.time() and entry.get("device") == "desktop")

    me = permissions.Caller("desktop", "", True)
    if not signed_in():
        await _close(websocket, 4401, "Not signed in.")
        return
    refused = permissions.authorize("connect.pcs.use", {}, me)
    if refused:
        await _close(websocket, 4000, refused[0])
        return
    if _watching["count"] >= MAX_WATCHERS:
        await _close(websocket, 4000, "Too many live screens are open. Close one first.")
        return
    pc_id = websocket.path_params["pc_id"]
    _watching["count"] += 1
    try:
        try:
            upstream = await pc_link.open_screen(pc_id, str(hello.get("quality", "")))
        except pc_link.LinkError as error:
            await _close(websocket, 4000, str(error))
            return
        state.audit("other_pc", "screen_opened", {"id": pc_id})
        try:
            await _relay(websocket, upstream, pc_id, signed_in, me)
        finally:
            await upstream.close()
            state.audit("other_pc", "screen_closed", {"id": pc_id})
    finally:
        _watching["count"] -= 1


async def _relay(websocket, upstream, pc_id, signed_in, me):
    from websockets.exceptions import ConnectionClosed

    inputs = asyncio.Queue(maxsize=200)
    last_move = {"at": None}  # the newest pointer move still waiting: a newer one replaces it, so the pointer never lags behind

    async def from_app():
        while True:
            text = await websocket.receive_text()
            if text in ("ack", "full"):
                await upstream.send(text)
                continue
            try:
                message = json.loads(text)
            except ValueError:
                continue
            item = _input(message) if isinstance(message, dict) and message.get("type") == "input" else None
            if item is None:
                continue
            waiting = last_move["at"]
            if item["action"] == "move" and waiting is not None:
                waiting.update(item)
                continue
            try:
                inputs.put_nowait(item)
                last_move["at"] = item if item["action"] == "move" else None
            except asyncio.QueueFull:
                await websocket.send_text(json.dumps({"type": "refused", "why": "The other PC is too slow to follow. Wait a moment."}))

    held = {}  # the pointer button that is down on the other PC, with the place it was last at

    async def play():
        told = ""
        while True:
            item = await inputs.get()
            if last_move["at"] is item:
                last_move["at"] = None
            refused = permissions.authorize("connect.pcs.input", {}, me, quiet=True)
            why = refused[0] if refused else ""
            if item["action"] == "down" and not why:
                held.update(item, action="up")
            elif held and "x" in item:
                held.update(x=item["x"], y=item["y"])
            if not why or held and item["action"] == "up":  # letting go is always allowed
                try:
                    await pc_link.call(pc_id, "POST", "/screen/input", item, timeout=10)
                    if item["action"] == "up":
                        held.clear()
                except pc_link.LinkError as error:
                    why = str(error)
            if why != told:  # say it once, not for every movement
                told = why
                await websocket.send_text(json.dumps({"type": "refused", "why": why}))

    async def pictures():
        async for data in upstream:
            if isinstance(data, bytes):
                await websocket.send_bytes(data)

    async def allowed():
        while signed_in() and permissions.authorize("connect.pcs.use", {}, me, quiet=True) is None:
            await asyncio.sleep(1)

    tasks = [asyncio.ensure_future(job()) for job in (from_app, play, pictures, allowed)]
    code, reason = 4000, ""
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if tasks[3] in done:
            reason = f"{ASSISTANT_NAME} is paused." if state.paused() else "Signed out."
        elif tasks[2] in done and tasks[2].exception() is None or any(isinstance(task.exception(), ConnectionClosed) for task in done):
            # The other PC ended it. (When pictures() fails instead, it is this PC's app that went away: nothing to wait for.)
            await asyncio.wait([asyncio.ensure_future(upstream.wait_closed())], timeout=2)
            code, reason = _why(upstream.close_code, upstream.close_reason)
        for task in done:
            error = task.exception()
            if error is not None and not isinstance(error, (ConnectionClosed, WebSocketDisconnect, RuntimeError, pc_link.LinkError)):
                raise error
    finally:
        await cancel_all(tasks)
        if held:  # never leave the other PC's mouse button pressed
            try:
                await pc_link.call(pc_id, "POST", "/screen/input", dict(held), timeout=3)
            except pc_link.LinkError:
                pass  # it lets go by itself after 10 seconds
    await _close(websocket, code, reason)


def _why(code, reason):
    """The other PC's close code and words, for the owner of this one."""
    if code == 4403:
        return 4403, "The other PC doesn't let this one see its screen. On it, open My devices, choose this PC and switch on See the PC screen."
    if reason:
        return 4000, f"The other PC says: {reason}"
    return 4000, "The connection to the other PC broke off."


async def _close(websocket, code, reason):
    text = reason
    while len(text.encode("utf-8")) > 123:  # the most a WebSocket close may carry
        text = text[:-1]
    async def tell():
        if text != reason:
            await websocket.send_text(json.dumps({"type": "closed", "why": reason}))
        await websocket.close(code=code, reason=text)

    try:
        await asyncio.wait_for(tell(), timeout=5)  # an app that stopped reading must not keep this open
    except (RuntimeError, WebSocketDisconnect, asyncio.TimeoutError):
        pass  # already closed by the app


BASE = "/api/v1/connect/pcs"
ROUTES = [
    Route(BASE, _reads(saved, asks=False), methods=["GET"]),
    Route(BASE + "/find", _reads(find), methods=["GET"]),
    Route(BASE + "/look", _acts("connect.pcs", look), methods=["POST"]),
    Route(BASE + "/pair", _acts("connect.pcs", pair), methods=["POST"]),
    Route(BASE + "/{pc_id}", _reads(info), methods=["GET"]),
    Route(BASE + "/{pc_id}/change", _acts("connect.pcs", change), methods=["POST"]),
    Route(BASE + "/{pc_id}/files", _reads(files), methods=["GET"]),
    Route(BASE + "/{pc_id}/download", _acts("connect.pcs.use", download), methods=["POST"]),
    Route(BASE + "/{pc_id}/upload", _acts("connect.pcs.use", upload, raw=True), methods=["POST"]),
    Route(BASE + "/{pc_id}/clipboard", _acts("connect.pcs.use", clipboard), methods=["POST"]),
    WebSocketRoute(BASE + "/{pc_id}/screen", screen),
]
