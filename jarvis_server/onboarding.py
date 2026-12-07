"""First-run setup state: GET /api/v1/setup/status and POST /api/v1/setup/update (jarvis_core/onboarding.py).

Reading needs a sign-in (no secrets: step states, the setup level, what the person wants help with, and two facts the
steps show). Changing it is the direct action `onboarding.update`, from this PC only: a paired phone cannot rewrite the
PC's setup. Authorization is checked before the state file is touched, so an anonymous call never creates it."""
import anyio
from starlette.responses import JSONResponse
from starlette.routing import Route

from jarvis_core import onboarding, state

from . import web


def _facts():
    """What the ready step may say, read from the real state; a failed read leaves the fact out (never invented)."""
    facts = {}
    try:
        from jarvis_core import model_choice
        facts["selected_model"] = model_choice.everyday_model(state.load_settings())
    except Exception:
        pass
    try:
        from jarvis_core import app_devices
        facts["paired_devices"] = len(app_devices._load())
    except Exception:
        pass
    return facts


async def setup_status(request):
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "onboarding.status")  # this PC only, like the update
    if refused is not None:
        return refused
    view = await anyio.to_thread.run_sync(onboarding.status)
    return JSONResponse({**view, "facts": await anyio.to_thread.run_sync(_facts)})


async def setup_update(request):
    if not web.authorized(request):  # the permission check does not sign anyone in
        return web.denied()
    refused = await web.check(request, "onboarding.update")
    if refused is not None:
        return refused
    body = await web.json_body(request)
    try:
        view = await anyio.to_thread.run_sync(onboarding.update, body)
    except onboarding.OnboardingError as error:
        return JSONResponse({"error": str(error)}, status_code=400)
    return JSONResponse({**view, "facts": await anyio.to_thread.run_sync(_facts)})


ROUTES = [
    Route("/api/v1/setup/status", setup_status, methods=["GET"]),
    Route("/api/v1/setup/update", setup_update, methods=["POST"]),
]
