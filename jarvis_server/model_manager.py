"""Read, select and warm the everyday Ollama models from this PC."""

import httpx
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route

from jarvis_core import gpu, model_choice, models, state, tools_misc

from . import web


def _error(message, status):
    return JSONResponse({"error": message}, status_code=status)


def _access_error(request):
    if not web.authorized(request):
        return web.denied()
    if web.transport(request) != "local" or not web.caller(request).this_pc:
        return _error("Manage models on this PC.", 403)
    return None


def _installed():
    # Apply the same eligibility checks as LocalEngine.generate.
    catalog = tools_misc._ollama("/api/tags")["models"]
    if not isinstance(catalog, list):
        raise ValueError("unexpected model list from Ollama")
    return {
        item["name"] for item in catalog
        if isinstance(item, dict) and item.get("name") in models.MODELS
        and isinstance(item.get("size"), (int, float)) and item["size"] > 0
        and not item.get("remote_model") and not item.get("remote_host")
    }


def _choices():
    installed = _installed()
    return {
        "selected": model_choice.everyday_model(state.load_settings()),
        "options": [
            {"name": name, "vram_mb": gpu.LLM_MB.get(name)}
            for name in models.MODELS if name in installed
        ],
    }


async def choices(request):
    refused = _access_error(request)
    if refused is not None:
        return refused
    try:
        return JSONResponse(await run_in_threadpool(_choices))
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return _error("Couldn't read the local Ollama models.", 502)


def _apply(action, model):
    try:
        installed = _installed()
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return _error("Couldn't read the local Ollama models.", 502)
    if model not in installed:
        return _error("Install this model before using it.", 400)
    if state.paused():
        return _error("Jarvis is paused. Tap Resume first.", 409)
    if action == "select":
        saved = state.save_settings({model_choice.SETTING: model})
        return JSONResponse({"selected": model_choice.everyday_model(saved)})

    profile = state.load_settings()["performance_profile"]
    options = models.PROFILES.get(profile, models.PROFILES["balanced"])
    try:
        with httpx.Client(base_url=models.ENDPOINT, timeout=httpx.Timeout(300, connect=3),
                          trust_env=False) as client:
            response = client.post("/api/generate", json={
                "model": model, "prompt": "", "stream": False, "keep_alive": "5m",
                "options": {"num_ctx": options["num_ctx"]},
            })
            response.raise_for_status()
            reply = response.json()
            if not isinstance(reply, dict) or reply.get("done_reason") != "load":
                return _error("Ollama didn't report that the model loaded.", 502)
    except (httpx.HTTPError, ValueError):
        return _error("Couldn't load the model in Ollama.", 502)
    return JSONResponse({"loaded": model})


async def change_model(request):
    refused = _access_error(request)
    if refused is not None:
        return refused
    try:
        await web.read_limited(request, 1024)
        body = await request.json()
    except web.BodyTooLarge as error:
        return _error(str(error), 413)
    except ValueError:
        return _error("Send a JSON model action.", 400)
    refused = await web.check(request, "models.select")
    if refused is not None:
        return refused
    if not isinstance(body, dict) or body.get("action") not in ("select", "load"):
        return _error("Choose Select or Load.", 400)
    if body.get("model") not in models.MODELS:
        return _error("Choose an approved local model.", 400)
    return await run_in_threadpool(_apply, body["action"], body["model"])


ROUTES = [
    Route("/api/v1/models/choice", web.needs("assistant", choices), methods=["GET"]),
    Route("/api/v1/models/choice", change_model, methods=["POST"]),
]
