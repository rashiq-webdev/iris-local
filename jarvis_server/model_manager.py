"""Read, select and warm everyday models, and serve the local AI Hub."""

import httpx
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.routing import Route

import ollama_runtime
from jarvis_core import (
    brain_profiles, community_catalog, gpu, hardware, model_bench, model_catalog, model_choice, model_downloads, model_import,
    model_measure, model_trust, models, recommend, security_lab, state, tools_misc,
)

from . import web
from jarvis_core.branding import ASSISTANT_NAME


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
        return _error(f"This device isn't allowed to manage AI models. Change it in {ASSISTANT_NAME} Desktop > Devices.", 403)
    return None


def _installed():
    # Apply the same eligibility checks as LocalEngine.generate.
    try:
        reply = tools_misc._ollama("/api/tags")
    except httpx.ConnectError:  # nothing has needed the local AI since the PC started
        tools_misc.start_engine()
        reply = tools_misc._ollama("/api/tags")
    catalog = reply["models"]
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
    except RuntimeError as error:  # the local AI engine is missing or didn't start: its own sentence
        return _error(str(error), 502)
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return _error("Couldn't read the AI models on this PC. Wait a minute, then try again.", 502)


def _apply(action, model):
    try:
        installed = _installed()
    except RuntimeError as error:  # the local AI engine is missing or didn't start: its own sentence
        return _error(str(error), 502)
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return _error("Couldn't read the AI models on this PC. Wait a minute, then try again.", 502)
    if model not in installed:
        return _error("Install this model before using it.", 400)
    if state.paused():
        return _error(f"{ASSISTANT_NAME} is paused. Tap Resume first.", 409)
    if action == "select":
        saved = state.save_settings({model_choice.SETTING: model, model_choice.COMMUNITY_SETTING: None})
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
        body = await web.json_body(request)
    except web.BodyError as error:  # not JSON (415), malformed or not an object (400): the shared reader's answer
        return _error(str(error), error.status)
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
    engine = (hw.get("engines") or {}).get("ollama") or {}
    if engine.get("running") is False and ollama_runtime.installed():
        # Without this the Hub says that no model is installed until the first question after a PC restart.
        read("engine", None, tools_misc.start_engine)
        if "engine" not in errors:
            hw = read("hardware", hw, hardware.inventory, settings)
    engine = (hw.get("engines") or {}).get("ollama")
    if isinstance(engine, dict):
        engine["installed"] = engine.get("running") is True or ollama_runtime.installed()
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
        raise RuntimeError(f"{ASSISTANT_NAME} is paused. Tap Resume first.")
    if action == "start":
        tools_misc.start_pull(_model(body))
    elif action == "cancel":
        model_downloads.cancel()
    else:
        tools_misc.start_engine()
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
        body = await web.json_body(request)
    except web.BodyError as error:  # not JSON (415), malformed or not an object (400): the shared reader's answer
        return _error(str(error), error.status)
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
        return _error("The local AI engine didn't answer. Wait a minute, then try again.", 502)


def _benchmark(body):
    model = _model(body)
    if state.paused():
        raise RuntimeError(f"{ASSISTANT_NAME} is paused. Tap Resume first.")
    from jarvis_core import companion_sources  # the Companion feed (no-op while it is off)

    try:
        result = model_bench.benchmark(model)
    except Exception:
        companion_sources.model_event("bench", model, "failed")
        raise
    companion_sources.model_event("bench", model, "done")
    return result


async def benchmark(request):
    # Takes about a minute: _mutation runs it in a worker thread.
    return await _mutation(request, "models.benchmark", _benchmark)


async def change_download(request):
    return await _mutation(request, "models.download", _change_download)


async def delete_model(request):
    return await _mutation(request, "models.delete", _delete_model)


def _experimental_known(tag):
    """In the community catalog, or imported by the user as a GGUF file or an Ollama model."""
    if community_catalog.by_tag(tag) is not None:
        return True
    item = model_import.by_tag(tag)
    return item is not None and item["kind"] in ("gguf", "ollama")


def _installed_community():
    """{tag: digest} of the installed experimental models: the community catalog's and the user's imports."""
    catalog = tools_misc._ollama("/api/tags")["models"]
    if not isinstance(catalog, list):
        raise ValueError("unexpected model list from Ollama")
    return {item["name"]: item.get("digest") for item in catalog
            if isinstance(item, dict) and _experimental_known(item.get("name"))
            and isinstance(item.get("size"), (int, float)) and item["size"] > 0
            and not item.get("remote_model") and not item.get("remote_host")}


def _community_view(full=True):
    """The Community Models list: each entry as the screen shows it, plus what this PC knows about it.

    full=False (a phone or browser, not this PC): the imports list is minimal (id, kind, name, installed, active,
    level) with no file name, architecture, sizes, warnings, digests or import job."""
    installed = _installed_community()
    selected = model_choice.everyday_model(state.load_settings())
    items = []
    for entry in community_catalog.models():
        tag = entry.get("ollama_tag")
        digest = installed.get(tag)
        view = community_catalog.describe(entry)
        view.update(
            installed=tag in installed,
            active=selected == tag,
            level=model_trust.level(tag, digest) if digest else model_trust.CHAT_ONLY,
            checks=model_trust.evidence(tag, digest) if digest else None,
        )
        if full:
            view["digest"] = digest or None  # the build the owner reviews; granting tools must send it back
        items.append(view)
    imports = []
    for record in model_import.records():
        tag = record["tag"]
        digest = installed.get(tag)
        level = model_trust.level(tag, digest) if digest else model_trust.CHAT_ONLY
        if not full:
            imports.append({"id": record["id"], "kind": record["kind"], "name": record.get("name"),
                            "installed": tag in installed, "active": selected == tag, "level": level})
            continue
        imports.append(dict(
            record, experimental=True, installed=tag in installed, active=selected == tag, starts_in="chat-only",
            level=level, digest=digest or None,
            checks=model_trust.evidence(tag, digest) if digest else None,
            may_download_automatically=False))
    view = {"models": items, "imports": imports, "selected": selected,
            "required_checks": list(model_trust.REQUIRED_CHECKS),
            # Whether the stored grants and imports passed their integrity check; when not, every level above is
            # chat-only and `message` says what the owner can do (model_trust.integrity).
            "trust_record": model_trust.integrity(), "imports_record": model_import.integrity()}
    if full:
        view["import_job"] = model_import.status()
    return view


async def community(request):
    # Like the Hub itself: signed in, and a paired phone with the assistant grant may read the list (names, levels,
    # what is active); choosing a model still needs the "models" grant, and tools can only be allowed on this PC.
    if not web.authorized(request):
        return web.denied()
    who = web.caller(request)
    full = bool(who.this_pc and web.transport(request) == "local")
    try:
        return JSONResponse(await run_in_threadpool(_community_view, full))
    except RuntimeError as error:  # the local AI engine is missing or didn't start: its own sentence
        return _error(str(error), 502)
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return _error("Couldn't read the AI models on this PC. Wait a minute, then try again.", 502)


def _community_select(body):
    tag = _model(body)
    if not _experimental_known(tag):
        raise ValueError("Choose a model from the community catalog or one you imported.")
    if body.get("acknowledge_experimental") is not True:
        raise ValueError("Confirm that this model is experimental: it starts chat-only and may be unreliable.")
    if state.paused():
        raise RuntimeError(f"{ASSISTANT_NAME} is paused. Tap Resume first.")
    if tag not in _installed_community():
        raise ValueError("Install this model before using it.")
    state.save_settings({model_choice.COMMUNITY_SETTING: tag})
    return {"selected": tag, "experimental": True, "level": model_trust.level(tag)}


def _reconfirm_unsigned(body):
    """The owner re-confirms the trust and import records saved before they were protected (only while no protection
    key exists yet, never after a failed check). Confirmed on this PC only; the exact records are returned."""
    if body.get("confirmed") is not True:
        raise ValueError("Confirm that you recognise these earlier records.")
    done = {}
    if model_trust.integrity()["can_reconfirm"]:
        try:
            done["trust"] = model_trust.adopt_unsigned(confirmed_by_user=True)
        except model_trust.TrustError as error:
            raise ValueError(str(error)) from error
    if model_import.integrity()["can_reconfirm"]:
        try:
            done["imports"] = model_import.adopt_unsigned(confirmed=True)
        except model_import.ModelImportError as error:
            raise ValueError(str(error)) from error
    if not done:
        raise ValueError("There are no earlier records to re-confirm.")
    return {"reconfirmed": done, "trust_record": model_trust.integrity(), "imports_record": model_import.integrity()}


def _community_trust(body):
    if body.get("action") == "reconfirm_unsigned":
        return _reconfirm_unsigned(body)
    tag = _model(body)
    if not _experimental_known(tag):
        raise ValueError("Choose a model from the community catalog or one you imported.")
    action = body.get("action")
    if action == "revoke":
        return {"revoked": model_trust.revoke(tag), "level": model_trust.CHAT_ONLY}
    if action not in ("grant", "grant_read_only"):
        raise ValueError("Choose Grant or Revoke.")
    digest = _installed_community().get(tag)
    if not digest:
        raise ValueError("Install this model before enabling tools for it.")
    reviewed = body.get("digest")
    if not isinstance(reviewed, str) or not reviewed or reviewed != digest:
        raise ValueError("The model changed since you looked at it; review it again.")
    try:
        if action == "grant_read_only":
            model_trust.grant_read_only(tag, digest, confirmed_by_user=body.get("confirmed") is True,
                                        acknowledged_failures=body.get("acknowledged") is True)
        else:
            model_trust.grant(tag, digest, confirmed_by_user=body.get("confirmed") is True)
    except model_trust.TrustError as error:
        raise ValueError(str(error)) from error
    return {"level": model_trust.level(tag, digest)}


def _import(body):
    action = body.get("action")
    confirmed = body.get("confirmed") is True
    try:
        if action == "inspect_gguf":
            return model_import.inspect_gguf(body.get("path"))
        if action == "import_gguf":
            if state.paused():
                raise RuntimeError(f"{ASSISTANT_NAME} is paused. Tap Resume first.")
            return model_import.start_gguf_import(body.get("path"), body.get("name"), confirmed=confirmed)
        if action == "cancel":
            return model_import.cancel()
        if action == "register_ollama":
            if not confirmed:
                raise ValueError("Confirm before adding a model.")
            return model_import.register_ollama(body.get("model"))
        if action == "register_endpoint":
            if not confirmed:
                raise ValueError("Confirm before adding an endpoint.")
            return model_import.register_endpoint(body.get("url"), body.get("model"))
        if action == "remove":
            result = model_import.remove(_model(body), confirmed=confirmed, delete_weights=body.get("delete_weights") is True)
            if state.load_settings().get(model_choice.COMMUNITY_SETTING) == result["removed"]:
                state.save_settings({model_choice.COMMUNITY_SETTING: None})
            return result
    except model_import.ModelImportError as error:
        raise ValueError(str(error)) from error
    raise ValueError("Choose Inspect, Import, Cancel, Add or Remove.")


async def import_model(request):
    return await _mutation(request, "models.import", _import)


async def import_status(request):
    refused = _access_error(request)
    if refused is not None:
        return refused
    return JSONResponse({"job": model_import.status(), "imports": model_import.records()})


def _lab(body):
    action = body.get("action")
    if action == "cancel":
        return security_lab.cancel()
    if action not in ("run", "compare"):
        raise ValueError("Choose Run, Compare or Cancel.")
    other = _model({"model": body.get("other")}) if action == "compare" else None
    return security_lab.start(_model(body), other, body.get("suites"))


async def lab(request):
    return await _mutation(request, "models.lab", _lab)


async def lab_status(request):
    refused = _access_error(request)
    if refused is not None:
        return refused
    brief = {tag: {"digest": record.get("digest"), "speed": record.get("speed"),
                   "suites": {name: {key: value for key, value in suite.items() if key != "cases"}
                              for name, suite in (record.get("suites") or {}).items()}}
             for tag, record in security_lab.results().items() if isinstance(record, dict)}
    return JSONResponse({"job": security_lab.status(), "results": brief, "suites": list(security_lab.SUITES),
                         "gating": list(security_lab.GATING),
                         "platform_checks": list(security_lab.PLATFORM_SUITES)})


async def community_select(request):
    return await _mutation(request, "models.select", _community_select)


async def community_trust(request):
    return await _mutation(request, "models.trust", _community_trust)


def _brains_view():
    try:
        installed = brain_profiles.installed_tags(fresh=True)
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        installed = None
    view = brain_profiles.view(installed)
    view["installed"] = sorted(installed) if installed is not None else []
    view["ollama_ok"] = installed is not None
    return view


async def brains(request):
    # Like the Hub itself: signed in; a paired phone with the assistant grant may read. Changing needs this PC.
    if not web.authorized(request):
        return web.denied()
    return JSONResponse(await run_in_threadpool(_brains_view))


def _brains_change(body):
    action = body.get("action")
    profile = body.get("profile")
    if not isinstance(profile, str):
        raise ValueError("Choose a brain profile.")
    if action not in ("set", "activate", "reset"):
        raise ValueError("Choose Set, Activate or Reset.")
    try:
        installed = brain_profiles.installed_tags(fresh=True)
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
        raise ValueError("Couldn't read the local Ollama models.") from error
    try:
        if action == "set":
            if profile == "auto":
                raise brain_profiles.BrainProfileError("Auto is a router: choose Activate to use it.")
            brain_profiles.set_profile(profile, body.get("config"), installed=installed)
        elif action == "activate":
            brain_profiles.activate(profile, installed=installed)
        else:
            if profile == "auto":
                raise brain_profiles.BrainProfileError("Auto has nothing to reset.")
            brain_profiles.reset(profile)
    except brain_profiles.BrainProfileError as error:
        raise ValueError(str(error)) from error
    state.audit("brains", action, {"profile": profile})
    view = brain_profiles.view(installed)
    view["installed"] = sorted(installed)
    view["ollama_ok"] = True
    return view


async def brains_change(request):
    return await _mutation(request, "models.brains", _brains_change)


ROUTES = [
    Route("/api/v1/ai-hub/brains", web.needs("assistant", brains), methods=["GET"]),
    Route("/api/v1/ai-hub/brains", brains_change, methods=["POST"]),
    Route("/api/v1/ai-hub/community", web.needs("assistant", community), methods=["GET"]),
    Route("/api/v1/ai-hub/community/select", community_select, methods=["POST"]),
    Route("/api/v1/ai-hub/community/trust", community_trust, methods=["POST"]),
    Route("/api/v1/ai-hub/import", web.needs("assistant", import_status), methods=["GET"]),
    Route("/api/v1/ai-hub/import", import_model, methods=["POST"]),
    Route("/api/v1/ai-hub/lab", web.needs("assistant", lab_status), methods=["GET"]),
    Route("/api/v1/ai-hub/lab", lab, methods=["POST"]),
    Route("/api/v1/models/choice", web.needs("assistant", choices), methods=["GET"]),
    Route("/api/v1/models/choice", change_model, methods=["POST"]),
    Route("/api/v1/ai-hub", web.needs("assistant", hub), methods=["GET"]),
    Route("/api/v1/ai-hub/downloads", web.needs("assistant", downloads), methods=["GET"]),
    Route("/api/v1/ai-hub/downloads", change_download, methods=["POST"]),
    Route("/api/v1/ai-hub/models/delete", delete_model, methods=["POST"]),
    Route("/api/v1/ai-hub/benchmark", benchmark, methods=["POST"]),
]
