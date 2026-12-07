"""Jarvis Live's optional one-step setup (jarvis_core/livekit_setup.py): read the status, start, cancel or remove."""
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route

from jarvis_core import livekit_setup

from . import web
from jarvis_core.branding import ASSISTANT_NAME


def _error(message, status):
    return JSONResponse({"error": message}, status_code=status)


async def read(request):
    # Signed in (a paired phone needs the assistant grant, applied by web.needs); changing it needs this PC.
    if not web.authorized(request):
        return web.denied()
    return JSONResponse(await run_in_threadpool(livekit_setup.status))


def _operate(body):
    action = body.get("action")
    if action == "start":
        return {"job": livekit_setup.start()}
    if action == "cancel":
        return {"job": livekit_setup.cancel()}
    if action == "remove":
        return livekit_setup.remove()
    raise ValueError("Choose Start, Cancel or Remove.")


async def change(request):
    if not web.authorized(request):
        return web.denied()
    try:
        await web.read_limited(request, 1024)
        body = await web.json_body(request)
    except web.BodyError as error:  # not JSON (415), malformed or not an object (400): the shared reader's answer
        return _error(str(error), error.status)
    except web.BodyTooLarge as error:
        return _error(str(error), 413)
    except ValueError:
        return _error("Send a JSON setup action.", 400)
    if not isinstance(body, dict):
        return _error("Send a JSON setup action.", 400)
    refused = await web.check(request, "live.setup")
    if refused is not None:
        return refused
    try:
        return JSONResponse(await run_in_threadpool(_operate, body))
    except ValueError as error:
        return _error(str(error), 400)
    except RuntimeError as error:
        return _error(str(error), 409)
    except OSError:
        return _error(f"{ASSISTANT_NAME} Live could not change its files. Close anything using them and try again.", 500)


ROUTES = [
    Route("/api/v1/live/setup", web.needs("assistant", read), methods=["GET"]),
    Route("/api/v1/live/setup", change, methods=["POST"]),
]
