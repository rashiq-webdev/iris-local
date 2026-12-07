"""Companion personalization: routes, the real data sources for briefings and monitoring, and the background tick.

Routes (all under /api/v1/companion/, see docs/companion/PERSONALIZATION.md):
  GET  prefs?device=             one owner's preferences (+ `enabled`; export=1 gives the whole export)
  POST prefs                     {device?, prefs:{...}} or {device?, import:{...}}
  GET  memory?device=            the kept memory entries
  POST memory/edit               {device?, kind, key, value, source?, id?}
  POST memory/delete             {device?, id} | {device?, all:true, confirmed:true} | {device?, everything:true, confirmed:true}
  GET  memory/export?device=     the memory as a JSON download
  GET  rules?device=  POST rules {device?, action: add|change|remove, rule | id, ...}
  POST briefing/preview          {device?, slot: morning|evening|custom, sections?}   plain text, nothing is published
  GET  personal/overview         this PC only: every phone with its companion preferences (for the Companion dashboard)
  GET/POST personal/feature      the on/off switch of the Companion on this PC (this PC only)
  GET  personal/history?device=, POST personal/history/clear   the event store's history (this PC only; needs companion_events)

Who: this PC (Jarvis Desktop, the HUD at the PC) names any `device` (or "pc" for its own); a paired phone gets its OWN data whatever it
sends (naming another device is refused); anything else (a browser over Tailscale, a phone that did not identify itself) is refused.
Off by default (setting companion_enabled): reads say so, writes and previews are refused, deletes still work, the tick does nothing.
"""
import json
import re
import threading
from datetime import datetime, timedelta

import anyio
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from jarvis_core import companion_briefing as briefing
from jarvis_core import companion_memory as memory
from jarvis_core import companion_prefs as prefs
from jarvis_core import companion_rules as rules
from jarvis_core import state
from jarvis_core.branding import ASSISTANT_NAME
from jarvis_server import web

BODY_LIMIT = 65536
A = "assistant"
OFF = f"The Companion is off. Turn it on in {ASSISTANT_NAME} Desktop > Companion."


# ---------------------------------------------------------------- request plumbing
def _error(message, status=400, **extra):
    return JSONResponse({"error": message, **extra}, status_code=status, headers={"Cache-Control": "no-store"})


async def _body(request):
    """(dict, None) for a JSON object body, or (None, error response). Read once with a size limit; web.check reuses the cached
    bytes, so the permission rules and the handler judge the same data. Anything that is not an object is refused."""
    try:
        data = await web.json_body(request, BODY_LIMIT)
    except web.BodyError as error:
        return None, _error(str(error), error.status)
    for flag in ("all", "everything", "confirmed"):
        if flag in data and not isinstance(data[flag], bool):
            return None, _error(f"{flag} must be true or false.")
    return data, None


def scope(request, requested):
    """(owner, by_pc, error response). Who the request may act as: see the module docstring."""
    who = web.caller(request)
    requested = requested if isinstance(requested, str) else ""
    if who.this_pc or who.channel == "desktop":
        if requested in ("", prefs.PC):
            return prefs.PC, False, None
        if not prefs.DEVICE_ID.match(requested):
            return None, False, _error("That isn't a device id.")
        return prefs.phone_owner(requested), True, None
    if who.channel == "phone" and who.device:
        if requested and requested not in (who.device,):
            state.audit("companion", "refused", {"why": "other device", "device": who.device[:20]})
            return None, False, _error("A phone can only use its own Companion data.", 403)
        return prefs.phone_owner(who.device), False, None
    return None, False, _error("Companion data is only available to this PC and to a paired phone.", 403)


def _is_pc(request):
    who = web.caller(request)
    return who.this_pc or who.channel == "desktop"


def _enabled_or_refuse():
    return None if prefs.enabled() else _error(OFF, 409, enabled=False)


async def _run(fn, *args):
    return await anyio.to_thread.run_sync(fn, *args)


# ---------------------------------------------------------------- the real sources
def _task_rows():
    from jarvis_core import tasks

    return [{"kind": row.get("kind", ""), "state": row.get("state", "")}
            for row in tasks.listing(states=["queued", "running", "waiting_approval"], limit=50) if row]


def _reminder_rows(now):
    import reminders

    end = now + timedelta(hours=briefing.REMINDER_WINDOW_HOURS)
    rows = []
    for item in reminders.list_reminders(state.ROOT):
        if item["delivered"] or item["paused"]:
            continue
        try:
            due = datetime.fromisoformat(item["due"])
        except ValueError:
            continue
        if now <= due <= end:
            rows.append({"message": item["message"], "due": item["due"]})
    return rows


def _dev_rows():
    from jarvis_core import tools_terminal

    return [{"name": row["name"], "state": "running" if row["running"] else "finished"}
            for row in tools_terminal.list_processes()["managed_processes"]]


def _agent_rows():
    import voice_call_server as srv
    from jarvis_core import tools_misc

    claude = [{"project": row.get("project", ""), "state": row.get("state", "")} for row in tools_misc.claude_code_sessions()]
    codex = [{"project": row.get("project") or row.get("folder", ""), "state": row.get("state", "")}
             for row in (srv.CODEX.get("rows") or [])]
    return {"claude": claude, "codex": codex}


def _pc_status():
    import reminders
    import shutil
    from pathlib import Path

    percent, charging = reminders._battery_percent()  # noqa: SLF001 - the existing battery probe
    return {"battery_percent": percent, "charging": bool(charging),
            "disk_free_gb": shutil.disk_usage(Path.home().anchor).free / 2**30}


def _approval_rows():
    import voice_call_server as srv

    return [{"agent": row.get("agent", ""), "project": row.get("project", "")} for row in srv.claude_approvals()]


def _download_rows(since):
    from jarvis_core import model_downloads

    rows = []
    for record in model_downloads.history(limit=20):
        try:
            when = datetime.fromisoformat(str(record.get("time")))
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=since.tzinfo)
        if when >= since:
            rows.append({"name": record.get("name") or record.get("model", ""), "outcome": record.get("outcome", "")})
    return rows


def _notification_rows(device):
    from jarvis_core import connect_notifications

    items = connect_notifications.listing().get(device) or []  # only THIS device's own, never another's
    return [{"app": item.get("app") or item.get("package", "")} for item in items if not item.get("hidden")]


def real_sources():
    from jarvis_core import app_devices

    return briefing.Sources(tasks=_task_rows, reminders=_reminder_rows, development=_dev_rows, claude_codex=_agent_rows, pc=_pc_status,
                            approvals=_approval_rows, downloads=_download_rows, notifications=_notification_rows,
                            allowed=app_devices.allowed)


def _probe(metric):
    """One measured number for a monitoring rule, or None when unknown (including 'not meaningful right now')."""
    import voice_call_server as srv

    if metric == "pc_battery_percent":
        import reminders

        percent, charging = reminders._battery_percent()  # noqa: SLF001
        return None if percent is None or charging else percent  # on the charger the battery is not draining: no verdict
    if metric == "pc_disk_free_gb":
        import shutil
        from pathlib import Path

        return shutil.disk_usage(Path.home().anchor).free / 2**30
    if metric == "pending_approvals":
        return len(srv.claude_approvals())
    if metric == "failed_tasks_1h":
        import time

        from jarvis_core import tasks

        cutoff = time.time() - 3600
        return sum(1 for row in tasks.listing(states=["failed"], limit=50) if row and (row.get("updated") or 0) >= cutoff)
    if metric == "claude_needs_you":
        from jarvis_core import tools_misc

        return sum(1 for row in tools_misc.claude_code_sessions() if row.get("state") == "needs_you")
    if metric == "codex_needs_you":
        return sum(1 for row in (srv.CODEX.get("rows") or []) if row.get("state") == "needs_you")
    return None


def local_llm(text):
    """The LOCAL model already chosen as the everyday brain, asked to reword a briefing. Never a cloud model, never a fallback to one.
    Short timeout; any failure means the plain text is used."""
    import urllib.request

    from jarvis_core import model_choice, models

    settings = state.load_settings()
    prompt = ("Reword this short status briefing in a warm, brief tone. Keep every fact and number exactly as written, "
              "add nothing, and reply with the briefing only.\n\n" + text)
    body = json.dumps({"model": model_choice.everyday_model(settings), "prompt": prompt, "stream": False, "keep_alive": "5m",
                       "options": {"num_predict": 400, "temperature": 0.2}}).encode()
    request = urllib.request.Request(models.ENDPOINT + "/api/generate", data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=20) as reply:
        return str(json.loads(reply.read()).get("response", ""))


# ---------------------------------------------------------------- events adapter
def publish_event(kind, title, body, *, category, priority=1, device="", private=False, dedupe_key=None, actions=()):
    """companion_events.publish when that module exists on this build; otherwise nothing is delivered (and it says so)."""
    try:
        from jarvis_core import companion_events
    except ImportError:
        return False
    companion_events.publish(kind, title, body, category=category, priority=priority, device=device, private=private,
                             dedupe_key=dedupe_key, actions=tuple(actions))
    return True


# ---------------------------------------------------------------- the tick
_tick_lock = threading.Lock()


def deliver_briefing(owner, slot_id, sections, label, document_prefs, sources, now, publish, llm):
    """Build one briefing and publish it as a `briefing` event for that phone only. Returns the result dict."""
    result = briefing.build(owner, document_prefs, sections, sources, now,
                            slot="morning" if slot_id == "morning" else "evening" if slot_id == "evening" else "custom")
    text = result["text"]
    if document_prefs.get("briefings", {}).get("polish") is True:
        text = briefing.polish(text, llm)
    publish("briefing", f"{label.capitalize()} briefing" if slot_id in ("morning", "evening") else label, text,
            category="briefing", priority=1, device=prefs.device_of(owner), private=result["private"],
            dedupe_key=f"briefing:{prefs.device_of(owner)}:{slot_id}:{now.strftime('%Y-%m-%d')}", actions=())
    return result


def tick(now=None, *, sources=None, probe=None, publish=None, llm=None, exists=None):
    """Called by the server's existing 30-second background loop. Does nothing while the Companion is off. For each paired phone that
    has data: publishes scheduled briefings that are due and the monitoring rules that just became true. All dependencies can be
    replaced (tests). Never raises."""
    try:
        if not prefs.enabled():
            return {"enabled": False}
        if not prefs.folder().is_dir():
            return {"enabled": True, "briefings": 0, "alerts": 0}
        if not _tick_lock.acquire(blocking=False):
            return {"enabled": True, "busy": True}
        try:
            return _tick(now or datetime.now(state.IST), sources, probe or _probe, publish or publish_event, llm or local_llm, exists)
        finally:
            _tick_lock.release()
    except Exception as error:  # noqa: BLE001 - never stop the loop
        state.audit("companion", "tick_error", {"error": type(error).__name__})
        return {"enabled": True, "error": True}


def _tick(now, sources, probe, publish, llm, exists):
    if exists is None:
        from jarvis_core import app_devices

        exists = app_devices.exists
    sent = alerts = 0
    cache = {}

    def measure(metric):
        if metric not in cache:
            try:
                cache[metric] = probe(metric)
            except Exception:  # noqa: BLE001 - an unreadable probe is unknown, not false
                cache[metric] = None
        return cache[metric]

    real = sources
    for owner in prefs.owners():
        if not owner.startswith("phone:") or not exists(prefs.device_of(owner)):
            continue  # this PC's own document is data only; a removed phone gets nothing
        document = prefs.load(owner)
        data = document["prefs"]
        fired = {key[9:]: value for key, value in document["state"].items() if key.startswith("briefing:")}
        for slot_id, sections, label in briefing.due(data, now, fired):
            if prefs.in_quiet_hours(data, now):
                outcome = "quiet_hours"
            else:
                real = real or real_sources()
                deliver_briefing(owner, slot_id, sections, label, data, real, now, publish, llm)
                outcome = "sent"
                sent += 1
            _mark(owner, "briefing:" + slot_id, now.strftime("%Y-%m-%d"))
            state.audit("companion_briefing", outcome, {"slot": "custom" if slot_id.startswith("custom") else slot_id,
                                                        "device": prefs.device_of(owner)[:20]})
        if any(isinstance(rule, dict) and rule.get("enabled") for rule in document["rules"]):
            device = prefs.device_of(owner)

            def announce(rule, text, device=device):
                publish("monitoring", f"{ASSISTANT_NAME} alert", text, category="custom", priority=2, device=device, private=False,
                        dedupe_key=f"rule:{device}:{rule['id']}", actions=())

            probes = {metric: measure(metric) for metric in {r.get("metric") for r in document["rules"] if isinstance(r, dict)}
                      if metric in rules.METRICS}
            n = rules.evaluate(owner, probes, announce)
            alerts += n
            if n:
                state.audit("companion_rules", "fired", {"count": n, "device": device[:20]})
    return {"enabled": True, "briefings": sent, "alerts": alerts}


def _mark(owner, key, value):
    with prefs._lock:  # noqa: SLF001
        document = prefs.load(owner)
        document["state"][key] = value
        prefs.save(document)


# ---------------------------------------------------------------- handlers: preferences
async def prefs_get(request):
    if not web.authorized(request):
        return web.denied()
    owner, _, refused = scope(request, request.query_params.get("device", ""))
    if refused:
        return refused
    if request.query_params.get("export") == "1":
        data = await _run(prefs.export, owner)
        state.audit("companion_prefs", "export", {"owner": prefs.owner_kind(owner), "device": prefs.device_of(owner)[:20]})
    else:
        data = {"version": prefs.SCHEMA_VERSION, "prefs": await _run(prefs.get, owner)}
    return JSONResponse({"enabled": prefs.enabled(), "owner": owner, **data, "vocabulary": _vocabulary()},
                        headers={"Cache-Control": "no-store"})


async def prefs_set(request):
    if not web.authorized(request):
        return web.denied()
    data, bad = await _body(request)
    if bad:
        return bad
    refused = await web.check(request, "companion.prefs")
    if refused:
        return refused
    owner, by_pc, refused = scope(request, data.get("device", ""))
    if refused:
        return refused
    off = _enabled_or_refuse()
    if off:
        return off
    try:
        if "import" in data:
            updated, ignored = await _run(lambda: prefs.import_prefs(owner, data["import"], by_pc_for_phone=by_pc and owner != prefs.PC))
        else:
            updated, ignored = await _run(lambda: prefs.update(owner, data.get("prefs"), by_pc_for_phone=by_pc and owner != prefs.PC))
    except (prefs.Invalid, ValueError) as error:
        return _error(str(error))
    return JSONResponse({"ok": True, "prefs": updated, "ignored": ignored}, headers={"Cache-Control": "no-store"})


def _vocabulary():
    return {"update_categories": list(prefs.UPDATE_CATEGORIES), "sources": list(prefs.SOURCES), "sections": list(prefs.SECTIONS),
            "frequencies": list(prefs.FREQUENCIES), "personalities": list(prefs.PERSONALITIES), "languages": list(prefs.LANGUAGES),
            "priorities": list(prefs.PRIORITIES), "metrics": rules.vocabulary(), "memory_kinds": list(memory.KINDS),
            "pc_may_set": sorted(prefs.PC_MAY_SET)}


# ---------------------------------------------------------------- handlers: memory
async def memory_get(request):
    if not web.authorized(request):
        return web.denied()
    owner, _, refused = scope(request, request.query_params.get("device", ""))
    if refused:
        return refused
    return JSONResponse({"enabled": prefs.enabled(), "owner": owner, "entries": await _run(memory.listing, owner),
                         "max": memory.MAX_ENTRIES}, headers={"Cache-Control": "no-store"})


async def memory_edit(request):
    if not web.authorized(request):
        return web.denied()
    data, bad = await _body(request)
    if bad:
        return bad
    refused = await web.check(request, "companion.memory")
    if refused:
        return refused
    owner, by_pc, refused = scope(request, data.get("device", ""))
    if refused:
        return refused
    if by_pc and owner != prefs.PC:
        return _error("Only the phone can add to its own memory.", 403)
    off = _enabled_or_refuse()
    if off:
        return off
    try:
        entry = await _run(lambda: memory.edit(owner, kind=data.get("kind"), key=data.get("key"), value=data.get("value"),
                                               source=data.get("source", "user_setting"), entry_id=data.get("id")))
    except memory.Refused as error:
        return _error(str(error))
    except LookupError as error:
        return _error(str(error), 404)
    return JSONResponse({"ok": True, "entry": entry})


async def memory_delete(request):
    if not web.authorized(request):
        return web.denied()
    data, bad = await _body(request)
    if bad:
        return bad
    refused = await web.check(request, "companion.memory.delete")
    if refused:
        return refused
    owner, _, refused = scope(request, data.get("device", ""))
    if refused:
        return refused
    if data.get("everything") is True:
        return JSONResponse({"ok": True, "deleted": 1 if await _run(memory.forget_everything, owner) else 0, "everything": True})
    if data.get("all") is True:
        return JSONResponse({"ok": True, "deleted": await _run(memory.delete_all, owner)})
    try:
        gone = await _run(memory.delete_one, owner, data.get("id"))
    except memory.Refused as error:
        return _error(str(error))
    return JSONResponse({"ok": True, "deleted": gone})


async def memory_export(request):
    if not web.authorized(request):
        return web.denied()
    owner, _, refused = scope(request, request.query_params.get("device", ""))
    if refused:
        return refused
    data = await _run(memory.export, owner)
    return Response(memory.dumps(data), media_type="application/json",
                    headers={"Cache-Control": "no-store", "Content-Disposition": 'attachment; filename="jarvis-companion-memory.json"'})


# ---------------------------------------------------------------- handlers: rules, briefing
async def rules_get(request):
    if not web.authorized(request):
        return web.denied()
    owner, _, refused = scope(request, request.query_params.get("device", ""))
    if refused:
        return refused
    return JSONResponse({"enabled": prefs.enabled(), "rules": await _run(rules.listing, owner), "vocabulary": rules.vocabulary(),
                         "max": rules.MAX_RULES}, headers={"Cache-Control": "no-store"})


async def rules_change(request):
    if not web.authorized(request):
        return web.denied()
    data, bad = await _body(request)
    if bad:
        return bad
    refused = await web.check(request, "companion.rules")
    if refused:
        return refused
    owner, _, refused = scope(request, data.get("device", ""))
    if refused:
        return refused
    action = data.get("action")
    if action == "remove":
        try:
            return JSONResponse({"ok": True, "removed": await _run(rules.remove, owner, data.get("id"))})
        except rules.Invalid as error:
            return _error(str(error))
    off = _enabled_or_refuse()
    if off:
        return off
    try:
        if action == "add":
            return JSONResponse({"ok": True, "rule": await _run(rules.add, owner, data.get("rule"))})
        if action == "change":
            return JSONResponse({"ok": True, "rule": await _run(rules.change, owner, data.get("id"), data.get("rule") or {})})
    except rules.Invalid as error:
        return _error(str(error))
    except LookupError as error:
        return _error(str(error), 404)
    return _error("action must be add, change or remove.")


async def briefing_preview(request):
    if not web.authorized(request):
        return web.denied()
    data, bad = await _body(request)
    if bad:
        return bad
    refused = await web.check(request, "companion.briefing")
    if refused:
        return refused
    owner, _, refused = scope(request, data.get("device", ""))
    if refused:
        return refused
    off = _enabled_or_refuse()
    if off:
        return off
    slot = data.get("slot", "morning")
    if slot not in ("morning", "evening", "custom"):
        return _error("slot must be morning, evening or custom.")
    document = prefs.get(owner)
    sections = data.get("sections")
    if sections is None:
        sections = (document["briefings"].get(slot) or {}).get("sections") if slot != "custom" else list(prefs.SECTIONS)
    if not isinstance(sections, list) or any(item not in prefs.SECTIONS for item in sections):
        return _error("sections must be a list of: " + ", ".join(prefs.SECTIONS) + ".")
    now = datetime.now(state.IST)
    result = await _run(briefing.build, owner, document, sections, real_sources(), now)
    text = result["text"]
    if document["briefings"].get("polish") is True:
        text = await _run(briefing.polish, text, local_llm)
    return JSONResponse({"ok": True, "text": text, "spoken": result["spoken"], "sections": [
        {"id": item["id"], "title": item["title"], "lines": item["lines"], "private": item["private"]} for item in result["sections"]],
        "skipped": result["skipped"], "private": result["private"], "published": False}, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- handlers: this PC's dashboard
def _need_pc(request):
    return None if _is_pc(request) else _error(f"Only {ASSISTANT_NAME} Desktop on this PC can do this.", 403)


async def feature_get(request):
    if not web.authorized(request):
        return web.denied()
    refused = _need_pc(request)
    if refused:
        return refused
    return JSONResponse({"enabled": prefs.enabled()}, headers={"Cache-Control": "no-store"})


async def feature_set(request):
    if not web.authorized(request):
        return web.denied()
    data, bad = await _body(request)
    if bad:
        return bad
    if not isinstance(data.get("on"), bool):
        return _error("on must be true or false.")
    refused = await web.check(request, "companion.feature")
    if refused:
        return refused
    await _run(lambda: state.save_settings({"companion_enabled": data["on"]}))
    state.audit("companion", "enabled" if data["on"] else "disabled", {})
    return JSONResponse({"enabled": prefs.enabled()})


def _device_summary(item):
    owner = prefs.phone_owner(item["id"])
    document = prefs.load(owner)
    return {"id": item["id"], "name": item["name"], "type": item.get("type", "phone"), "online": item.get("online", False),
            "paired": True, "grants": item.get("grants", []), "prefs": document["prefs"], "memory_count": len(document["memory"]),
            "rules": [dict(rule) for rule in document["rules"] if isinstance(rule, dict)], "stored": prefs._path(owner).exists()}  # noqa: SLF001


def _overview():
    from jarvis_core import app_devices

    devices = [_device_summary(item) for item in app_devices.devices() if item.get("type", "phone") in ("phone", "tablet")]
    known = {item["id"] for item in devices}
    for owner in prefs.owners():
        device = prefs.device_of(owner)
        if device and device not in known:  # a removed phone's leftover data: the PC can still see and delete it
            document = prefs.load(owner)
            devices.append({"id": device, "name": "Removed device", "type": "phone", "online": False, "paired": False, "grants": [],
                            "prefs": document["prefs"], "memory_count": len(document["memory"]),
                            "rules": [dict(rule) for rule in document["rules"] if isinstance(rule, dict)], "stored": True})
    return {"enabled": prefs.enabled(), "devices": devices, "vocabulary": _vocabulary()}


async def overview(request):
    if not web.authorized(request):
        return web.denied()
    refused = _need_pc(request)
    if refused:
        return refused
    return JSONResponse(await _run(_overview), headers={"Cache-Control": "no-store"})


def _events_api(name):
    try:
        from jarvis_core import companion_events
    except ImportError:
        return None
    return getattr(companion_events, name, None)


async def history_get(request):
    if not web.authorized(request):
        return web.denied()
    refused = _need_pc(request)
    if refused:
        return refused
    device = request.query_params.get("device", "")
    if device and not prefs.DEVICE_ID.match(device):
        return _error("That isn't a device id.")
    read = _events_api("history") or _events_api("listing")
    if read is None:
        return JSONResponse({"supported": False, "events": []})
    try:
        events = await _run(lambda: read(device) if device else read())
    except TypeError:
        events = await _run(read)
    return JSONResponse({"supported": True, "events": list(events)[:200]}, headers={"Cache-Control": "no-store"})


async def history_clear(request):
    if not web.authorized(request):
        return web.denied()
    data, bad = await _body(request)
    if bad:
        return bad
    refused = await web.check(request, "companion.history.clear")
    if refused:
        return refused
    device = data.get("device", "")
    if device and (not isinstance(device, str) or not prefs.DEVICE_ID.match(device)):
        return _error("That isn't a device id.")
    clear = _events_api("clear")
    if clear is None:
        return JSONResponse({"ok": False, "supported": False})
    await _run(lambda: clear(device) if device else clear())
    state.audit("companion", "history_cleared", {"device": str(device)[:20]})
    return JSONResponse({"ok": True, "supported": True})


def _guarded(handler):
    return web.needs(A, handler)


ROUTES = [
    Route("/api/v1/companion/prefs", _guarded(prefs_get), methods=["GET"]),
    Route("/api/v1/companion/prefs", prefs_set, methods=["POST"]),
    Route("/api/v1/companion/memory", _guarded(memory_get), methods=["GET"]),
    Route("/api/v1/companion/memory/edit", memory_edit, methods=["POST"]),
    Route("/api/v1/companion/memory/delete", memory_delete, methods=["POST"]),
    Route("/api/v1/companion/memory/export", _guarded(memory_export), methods=["GET"]),
    Route("/api/v1/companion/rules", _guarded(rules_get), methods=["GET"]),
    Route("/api/v1/companion/rules", rules_change, methods=["POST"]),
    Route("/api/v1/companion/briefing/preview", briefing_preview, methods=["POST"]),
    Route("/api/v1/companion/personal/overview", _guarded(overview), methods=["GET"]),
    Route("/api/v1/companion/personal/feature", _guarded(feature_get), methods=["GET"]),
    Route("/api/v1/companion/personal/feature", feature_set, methods=["POST"]),
    Route("/api/v1/companion/personal/history", _guarded(history_get), methods=["GET"]),
    Route("/api/v1/companion/personal/history/clear", history_clear, methods=["POST"]),
]
