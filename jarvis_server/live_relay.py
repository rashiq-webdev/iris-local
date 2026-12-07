"""Jarvis Live signalling for the phone, through Jarvis's own HTTPS address.

The phone app loads Jarvis over HTTPS (Tailscale Serve), and Android's WebView refuses a plain ws:// connection from an
HTTPS page, so it can't reach LiveKit's signalling port (7880) directly. These routes relay LiveKit's signalling
websocket (and its "validate" check) to the LiveKit server on this PC. Only signalling passes here; the call's audio
goes straight to LiveKit over Tailscale (WebRTC). Only a signed-in caller may open the relay, and LiveKit itself still
checks the room token the client sends.
"""
import asyncio
import http.client
from urllib.parse import urlencode

from starlette.responses import Response
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocketDisconnect

from jarvis_core import livekit_server, permissions, state
from . import web
from jarvis_core.branding import ASSISTANT_NAME

PREFIX = "/livekit"
UPSTREAM = ("127.0.0.1", 7880)
MAX_MESSAGE = 1 << 20  # LiveKit signalling messages are small (SDP offers/answers, a few KB); both directions
MAX_RELAYS = 4  # open relays at once (one call needs one; a few for reconnects)
_open = {"relays": 0}  # touched only on the server's event loop


def _target(path, query):
    """The LiveKit path for a relayed request; never anything but /rtc, /rtc/v1 and their validate checks."""
    allowed = {"/rtc", "/rtc/v1", "/rtc/validate", "/rtc/v1/validate"}
    if path not in allowed:
        return None
    return path + ("?" + urlencode(query, doseq=True) if query else "")


def _ready():
    return livekit_server.enabled() and livekit_server.supervisor.snapshot() is not None


def _allowed(connection):
    """Signed in AND allowed to make Jarvis Live calls right now: a paired phone with its grant, or Jarvis Desktop;
    refused while paused like starting a call (security review 2026-12-01: signed in alone was too little)."""
    if not web.authorized(connection) or not _ready():
        return False
    who = web.caller(connection)
    if not ((who.channel == "phone" and who.device) or who.channel == "desktop"):
        return False
    return permissions.authorize("live.session", {}, who) is None


async def signal(websocket):
    target = _target(websocket.url.path[len(PREFIX):], list(websocket.query_params.multi_items()))
    if target is None or not _allowed(websocket) or _open["relays"] >= MAX_RELAYS:
        await websocket.close(code=1008)
        return
    from websockets.asyncio.client import connect

    _open["relays"] += 1
    try:
        try:
            upstream = await connect(f"ws://{UPSTREAM[0]}:{UPSTREAM[1]}{target}", max_size=MAX_MESSAGE,
                                     open_timeout=5, proxy=None)
        except Exception:  # noqa: BLE001 - LiveKit not listening: the client sees a closed socket and reports it
            await websocket.close(code=1011)
            return
        await _relay(websocket, upstream)
    finally:
        _open["relays"] -= 1


async def _relay(websocket, upstream):
    from websockets.exceptions import ConnectionClosed

    await websocket.accept()
    state.audit("live_voice", "signal_relay", {"channel": web.caller(websocket).channel})

    async def to_livekit():
        while True:
            message = await websocket.receive()
            if message["type"] == "websocket.disconnect":
                return
            data = message.get("bytes")
            if data is None:
                data = message.get("text")
            if data is not None:
                if len(data) > MAX_MESSAGE:
                    return  # far bigger than any signalling message: end the relay
                await upstream.send(data)

    async def to_client():
        async for data in upstream:
            if isinstance(data, bytes):
                await websocket.send_bytes(data)
            else:
                await websocket.send_text(data)

    tasks = [asyncio.ensure_future(to_livekit()), asyncio.ensure_future(to_client())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    except (WebSocketDisconnect, ConnectionClosed):
        pass
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await upstream.close()
        try:
            await websocket.close()
        except RuntimeError:  # already closed by the client
            pass


async def validate(request):
    """LiveKit's client calls <url>/rtc/validate after a failed connection, to show the reason."""
    if not _allowed(request):
        return web.denied()
    target = _target(request.url.path[len(PREFIX):], list(request.query_params.multi_items()))
    if target is None:
        return Response(status_code=404)

    def fetch():
        conn = http.client.HTTPConnection(*UPSTREAM, timeout=5)
        try:
            conn.request("GET", target)
            reply = conn.getresponse()
            return reply.status, reply.read(4096)
        finally:
            conn.close()

    import anyio

    try:
        status, body = await anyio.to_thread.run_sync(fetch)
    except OSError:
        return Response(f"{ASSISTANT_NAME} Live is unavailable.", status_code=503)
    return Response(body, status_code=status, media_type="text/plain", headers={"Cache-Control": "no-store"})


ROUTES = [
    WebSocketRoute(PREFIX + "/rtc", signal),
    WebSocketRoute(PREFIX + "/rtc/v1", signal),
    Route(PREFIX + "/rtc/validate", validate, methods=["GET"]),
    Route(PREFIX + "/rtc/v1/validate", validate, methods=["GET"]),
]
