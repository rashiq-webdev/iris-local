"""Read, select and warm everyday models, and serve the local AI Hub."""

import httpx
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route

from jarvis_core import (
    gpu, hardware, model_bench, model_catalog, model_choice, model_downloads, model_measure,
    models, recommend, state, tools_misc,
)

from . import web


def _error(message, status):
    return JSONResponse({"error": message}, status_code=status)


def _access_error(request):
    """Jarvis Desktop on this PC, or a paired phone (its "models" grant is checked by the permission broker, or by
    _phone_reads for reads). Tailscale browser pages without a device can't manage models."""
    if not web.authorized(request):
        return web.denied()
    who = web.caller(request)
    if who.device:
        return _phone_reads(who)
    if web.transport(request) != "local" or not who.this_pc:
        return _error("Manage models on this PC.", 403)
    return None


def _phone_reads(who):
    from jarvis_core import app_devices

    if not app_devices.allowed(who.device, "models"):
        return _error("This device isn't allowed to manage AI models. Change it in Jarvis Desktop > Devices.", 403)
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


def _hub_view():
    errors = {}

    def read(field, fallback, fn, *args, **kwargs):
        # One unavailable source should not hide the rest of the Hub.
        try:
            return fn(*args, **kwargs)
        except Exception as error:
            errors[field] = str(error) or type(error).__name__
            return fallback

    settings = read("settings", {}, state.load_settings)
    hw = read("hardware", {"schema": 1, "models": [], "loaded": None, "errors": []},
              hardware.inventory, settings)
    if "hardware" in errors:
        hw["errors"].append(errors["hardware"])
    catalog = read("catalog", {}, model_catalog.load)
    entries = catalog.get("models", [])
    local = hw.get("models") or []
    names = {item["name"] for item in local}
    loaded = set(hw.get("loaded") or [])
    tags = {
        entry["id"]: entry.get("engines", {}).get("ollama", {}).get("tag")
        for entry in entries
    }
    catalog_tags = set(tags.values())
    installed = {model_id for model_id, tag in tags.items() if tag in names}
    workload = {"tamil_speech": bool(settings.get("tamil_enabled"))}

    read("record_loaded", [], model_measure.record_loaded)
    measurements = read("measurements", {}, model_measure.measured)
    benchmarks = read("benchmarks", {}, model_bench.results)
    # Installed digests from the inventory (no extra Ollama call): a tool test counts only for the model build
    # that is installed now.
    digests = {item["name"]: item.get("digest") or "" for item in local if isinstance(item, dict)}

    def rank(purpose):
        ranked = recommend.recommend(entries, hw, purpose=purpose, workload=workload,
                                     measured=measurements, installed=installed)
        return [item if isinstance(item, str) else item["id"] for item in ranked]

    rankings = {
        purpose: read(f"recommendations.{purpose}", [], rank, purpose)
        for purpose in model_catalog.PURPOSES
    }
    rows = []
    for entry in entries:
        model_id = entry["id"]
        present = model_id in installed
        fit = read(f"fit.{model_id}", None, recommend.classify, entry, hw,
                   measured=measurements.get(model_id), workload=workload, installed=present)
        rows.append({
            **entry,
            "installed": present,
            "loaded": tags[model_id] in loaded,
            "fit": fit,
            "recommended_for": [purpose for purpose, ids in rankings.items() if model_id in ids],
            "benchmark": benchmarks.get(model_id),
            "tools_verified": bool(model_id in benchmarks and read(
                f"tools_verified.{model_id}", False, model_bench.tools_verified, model_id, installed=digests)),
        })

    view = {
        "catalog": {key: catalog.get(key) for key in ("version", "updated", "notes")},
        "hardware": hw,
        "reflex_only": read("reflex_only", True, recommend.reflex_only, entries, hw,
                            workload=workload),
        "models": rows,
        "recommendations": rankings,
        "benchmarks": benchmarks,
        "other_installed": [
            {
                "tag": item["name"],
                **{key: item.get(key) for key in (
                    "size_gb", "family", "parameter_size", "quantization",
                )},
            }
            for item in local if item["name"] not in catalog_tags
        ],
        "selected": read("selected", model_choice.DEFAULT, model_choice.everyday_model, settings),
        "download": read("download", {}, model_downloads.status),
        "storage": read("storage", {}, model_downloads.storage),
    }
    if errors:
        view["errors"] = errors
    return view


async def hub(request):
    if not web.authorized(request):
        return web.denied()
    view = await run_in_threadpool(_hub_view)
    who = web.caller(request)
    if not who.this_pc:
        # A phone sees the PC's models and hardware, never its folders (the path names the Windows account).
        for section in (view.get("hardware", {}).get("storage"), view.get("storage")):
            if isinstance(section, dict) and "model_dir" in section:
                section["model_dir"] = None
    # Whether this caller may download, delete or switch models (the phone shows its controls only then).
    view["can_manage"] = bool(who.this_pc and web.transport(request) == "local") or (
        bool(who.device) and _phone_reads(who) is None)
    return JSONResponse(view)


def _downloads_view():
    return {"download": model_downloads.status(), "history": model_downloads.history(20)}


async def downloads(request):
    if not web.authorized(request):
        return web.denied()
    return JSONResponse(await run_in_threadpool(_downloads_view))


def _model(body):
    model = body.get("model")
    if not isinstance(model, str) or not model.strip():
        raise ValueError("Choose a model.")
    return model


def _change_download(body):
    action = body.get("action")
    if action not in ("start", "cancel", "retry"):
        raise ValueError("Choose Start, Cancel or Retry.")
    if action in ("start", "retry") and state.paused():
        raise RuntimeError("Jarvis is paused. Tap Resume first.")
    if action == "start":
        model_downloads.start(_model(body), confirmed=True)
    elif action == "cancel":
        model_downloads.cancel()
    else:
        model_downloads.retry()
    return model_downloads.status()


def _delete_model(body):
    model = _model(body)
    protected = set(gpu.loaded_models() or [])
    protected.add(model_choice.everyday_model(state.load_settings()))
    tag = model_downloads.delete(model, confirmed=True, protected=protected)
    return {"deleted": tag}


async def _mutation(request, permission, operation):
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
    if not isinstance(body, dict):
        return _error("Send a JSON model action.", 400)
    refused = await web.check(request, permission)
    if refused is not None:
        return refused
    try:
        return JSONResponse(await run_in_threadpool(operation, body))
    except (ValueError, PermissionError) as error:
        return _error(str(error), 400)
    except RuntimeError as error:
        return _error(str(error), 409)
    except httpx.HTTPError:
        return _error("Couldn't reach the local Ollama server.", 502)


def _benchmark(body):
    model = _model(body)
    if state.paused():
        raise RuntimeError("Jarvis is paused. Tap Resume first.")
    return model_bench.benchmark(model)


async def benchmark(request):
    # Takes about a minute: _mutation runs it in a worker thread.
    return await _mutation(request, "models.benchmark", _benchmark)


async def change_download(request):
    return await _mutation(request, "models.download", _change_download)


async def delete_model(request):
    return await _mutation(request, "models.delete", _delete_model)


ROUTES = [
    Route("/api/v1/models/choice", web.needs("assistant", choices), methods=["GET"]),
    Route("/api/v1/models/choice", change_model, methods=["POST"]),
    Route("/api/v1/ai-hub", web.needs("assistant", hub), methods=["GET"]),
    Route("/api/v1/ai-hub/downloads", web.needs("assistant", downloads), methods=["GET"]),
    Route("/api/v1/ai-hub/downloads", change_download, methods=["POST"]),
    Route("/api/v1/ai-hub/models/delete", delete_model, methods=["POST"]),
    Route("/api/v1/ai-hub/benchmark", benchmark, methods=["POST"]),
]
