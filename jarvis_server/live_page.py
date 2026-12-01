"""The paired phone's Jarvis Live call page."""
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path

from starlette.responses import FileResponse
from starlette.routing import Route

from jarvis_core import livekit_server
from jarvis_server import web


# Outside static/: the general /static mount serves files with no sign-in and no page policy, so the call page's
# files live here and are served only by the routes below (security review, 2026-12-01).
FILES = Path(__file__).resolve().parent / "live_page_files"


def _csp():
    config = livekit_server.supervisor.snapshot()
    policy = web.csp.replace("media-src blob: data:;", "media-src 'self' blob: data: mediastream:;")
    if config is None:
        return policy
    try:
        address = IPv4Address(config.address)
    except ValueError:
        return policy
    if address not in IPv4Network("100.64.0.0/10"):
        return policy
    return policy.replace("connect-src 'self';",
                          f"connect-src 'self' ws://{address}:7880 wss://{address}:7880;")


def _asset(request, name, media_type):
    if not web.authorized(request):
        response = web.denied()
    else:
        response = FileResponse(FILES / name,
                                media_type=media_type)
        if name == "live.html":
            response.headers["Content-Security-Policy"] = _csp()
            response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


async def page(request):
    return _asset(request, "live.html", "text/html")


async def script(request):
    return _asset(request, "live.js", "text/javascript")


ROUTES = [
    Route("/app/live", page),
    Route("/app/live.js", script),
]
