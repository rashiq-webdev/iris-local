"""Web Push: the PC can ring the phone (subscribe, settings, test)

Moved out of voice_call_server.build_app() unchanged (Jarvis 2.0 milestone 3.7). Server state and helpers
are reached through `srv` (the voice_call_server module) at call time, so tests that patch server.X still
apply.
"""
from starlette.responses import JSONResponse
from jarvis_server import web
from jarvis_core.branding import ASSISTANT_NAME


async def push_key(request):
    if not web.authorized(request):
        return web.denied()
    import jarvis_push

    return JSONResponse({"key": jarvis_push.public_key(), "triggers": jarvis_push.triggers(),
                         "labels": jarvis_push.TRIGGERS, "devices": jarvis_push.devices()})


async def push_subscribe(request):
    if not web.authorized(request):
        return web.denied()
    import jarvis_push

    data = await web.json_body(request)
    try:
        return JSONResponse(jarvis_push.subscribe(data.get("subscription") or {}, str(data.get("label", ""))))
    except ValueError as error:
        return JSONResponse({"error": str(error)}, status_code=400)


async def push_unsubscribe(request):
    if not web.authorized(request):
        return web.denied()
    import jarvis_push

    data = await web.json_body(request)
    return JSONResponse(jarvis_push.unsubscribe(str(data.get("endpoint", ""))))


async def push_settings(request):
    if not web.authorized(request):
        return web.denied()
    import jarvis_push

    data = await web.json_body(request)
    return JSONResponse({"triggers": jarvis_push.set_triggers(data.get("triggers") or {})})


async def push_test(request):
    if not web.authorized(request):
        return web.denied()
    import jarvis_push
    from jarvis_core import app_devices

    if not jarvis_push.devices() and not app_devices.devices():
        return JSONResponse({"error": f"No phone is set up for alerts yet: install the {ASSISTANT_NAME} app, or tap Enable "
                                      "calls in the browser."}, status_code=409)
    jarvis_push.send("test", f"{ASSISTANT_NAME} is calling", f"This is a test call. Tap to open {ASSISTANT_NAME}.", tag="test",
                     speak=f"This is {ASSISTANT_NAME}. Your call alerts are working.", force=True)
    return JSONResponse({"ok": True})
