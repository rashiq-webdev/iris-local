"""The Android app: pairing, devices, notifications feed, phone brain relay, wake-word training

Moved out of voice_call_server.build_app() unchanged (Jarvis 2.0 milestone 3.7). Server state and helpers
are reached through `srv` (the voice_call_server module) at call time, so tests that patch server.X still
apply.
"""
import anyio
import json
import re
import subprocess
import sys
import time
from jarvis_core import state
from jarvis_core.branding import ASSISTANT_NAME
from pathlib import Path
from starlette.responses import JSONResponse
from starlette.responses import Response
import voice_call_server as srv
from jarvis_server import web


async def app_register(request):
    """The app, signed in with the PIN, asks for its long-lived device key."""
    if web.transport(request) == "vpn":  # pairing is Tailscale / home network only (the VPN listener closes it too)
        return JSONResponse({"error": "Pair over Tailscale or the home network."}, status_code=403)
    if not web.authorized(request) or request.headers.get("x-jarvis-device"):
        return web.denied()
    from jarvis_core import app_devices

    data = await web.json_body(request)
    try:
        name = str(data.get("name", "Android"))[:60]
        if data.get("public_key"):  # Connect C2: the app sends the public half of its Keystore key; pin it now
            from jarvis_core import connect_identity

            token, _ = app_devices.register(name, kind="phone",
                                            public_key=connect_identity.normalize(str(data["public_key"])[:400]))
        else:
            token = app_devices.register(name)
    except ValueError as error:
        return JSONResponse({"error": str(error)}, status_code=409)
    srv.record_step("done", "Android app connected")
    return JSONResponse({"device_key": token, "days": app_devices.KEY_DAYS})


async def app_login(request):
    """The app's window signs in with its device key (web sign-ins end when the server restarts)."""
    from starlette.responses import RedirectResponse

    from jarvis_core import app_devices

    device = app_devices.device(request.headers.get("x-jarvis-device", ""))
    if device is None:
        return JSONResponse({"error": "Unknown or expired device key. Sign in with the PIN again."},
                            status_code=401)
    if web.transport(request) == "vpn":
        # Over the VPN the device key alone isn't enough: the request must carry a fresh signature by the key pinned
        # for this device (the listener checked it; checked again here), and the session it opens works only over
        # the VPN. A page (not a redirect): the web view would repeat this request's headers, with its now stale
        # signature, on a redirect; a fresh navigation sends only the cookie.
        if not web.device_ok(request, request.headers.get("x-jarvis-device", "")):
            return JSONResponse({"error": "Signed device requests only."}, status_code=401)
        from starlette.responses import HTMLResponse

        page = HTMLResponse('<!doctype html><meta charset="utf-8"><title>' + ASSISTANT_NAME + '</title>'
                            '<meta http-equiv="refresh" content="0;url=/?app=1"><a href="/?app=1">Continue</a>',
                            headers={"Cache-Control": "no-store"})
        return web.new_session_cookie(request, page, device["id"])
    return web.new_session_cookie(request, RedirectResponse("/?app=1", status_code=303), device["id"])


async def app_devices_list(request):
    """Paired devices, for Settings (name, last seen, expiry)."""
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import app_devices

    return JSONResponse({"devices": app_devices.devices(), "max": app_devices.max_devices()})


async def app_devices_revoke(request):
    """Remove one paired device: its key and every web session it opened stop working at once."""
    if not web.authorized(request):
        return web.denied()
    refused = await web.check(request, "devices.revoke")
    if refused:
        return refused
    from jarvis_core import app_devices

    device_id = str((await web.json_body(request)).get("id", ""))[:20]
    removed = app_devices.revoke(device_id)
    if removed:
        srv._sessions.drop_device(device_id)
        srv.record_step("done", "removed a paired device")
    return JSONResponse({"ok": removed}, status_code=200 if removed else 404)


async def app_status(request):
    """A paired device says how it is (battery, charging, OS, model, app version, network): shown in My Devices."""
    if not web.authorized(request) or not request.headers.get("x-jarvis-device"):
        return web.denied()
    refused = await web.check(request, "device.status")
    if refused:
        return refused
    from jarvis_core import app_devices

    phone = app_devices.device(request.headers.get("x-jarvis-device", ""))
    if not phone:
        return web.denied()
    data = await web.json_body(request)
    status = app_devices.report(phone["id"], data if isinstance(data, dict) else {})
    from jarvis_core import connect_continuity

    connect_continuity.battery_check(phone["id"], phone.get("name", "Phone"), status)  # a toast when it runs low (C9)
    return JSONResponse({"ok": True, "status": status})

async def app_calls(request):
    """The phone's call state ({"state": "ringing"|"offhook"|"idle"}) or how a command from the PC went
    ({"command", "result"}). No number, no name. The device's "calls" grant (C10)."""
    if not web.authorized(request) or not request.headers.get("x-jarvis-device"):
        return web.denied()
    refused = await web.check(request, "device.calls")
    if refused:
        return refused
    from jarvis_core import connect_calls

    data = await web.json_body(request)
    who = web.caller(request)
    try:
        if "state" in data:
            connect_calls.report_state(who.device, data.get("state"))
        if "result" in data:
            connect_calls.report_result(who.device, data.get("command", ""), data.get("result"))
    except ValueError as error:
        return JSONResponse({"error": str(error)}, status_code=400)
    return JSONResponse({"ok": True})


async def outbox_download(request):
    """A file the owner sent from the PC to one phone (Connect C9): the token in the address is the permission
    (one device, 10 minutes, so Android's download manager never stores the device key). Stops if paused."""
    from starlette.responses import StreamingResponse
    from urllib.parse import quote

    from jarvis_core import app_devices, connect_continuity

    item = connect_continuity.outbox_get(request.path_params["token"])
    if item is None:
        return JSONResponse({"error": "That download has expired. Send it again from the PC."}, status_code=404)
    if state.paused():
        return JSONResponse({"error": f"{ASSISTANT_NAME} is paused."}, status_code=409)
    if not app_devices.allowed(item["device"], "continuity"):
        return JSONResponse({"error": "That phone may no longer receive files."}, status_code=403)
    path = item["path"]
    import os

    size = os.path.getsize(path)

    async def body():
        checked = 0.0
        handle = await anyio.to_thread.run_sync(lambda: open(path, "rb"))  # noqa: SIM115
        try:
            while True:
                if time.monotonic() - checked > 2:
                    checked = time.monotonic()
                    if state.paused() or not app_devices.allowed(item["device"], "continuity"):
                        return
                block = await anyio.to_thread.run_sync(handle.read, 256 * 1024)
                if not block:
                    break
                yield block
        finally:
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(handle.close)

    plain = "".join(ch if 32 <= ord(ch) < 127 and ch not in '"\\' else "_" for ch in item["name"])
    state.audit("connect_continuity", "file_sent", {"device": item["device"], "size": size})
    return StreamingResponse(body(), media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(item['name'])}",
        "Content-Length": str(size), "X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"})


def _pair_refusal(request):
    """Who may even try to pair: never over the VPN listener (it closes pairing too), and over Tailscale only the owner's
    login when one is set. None when allowed."""
    if web.transport(request) == "vpn":  # pairing is Tailscale / home network only (the VPN listener closes it too)
        return JSONResponse({"error": "Pair over Tailscale or the home network."}, status_code=403)
    allowed = srv.settings().get("call_tailscale_login", "")
    login = request.headers.get("tailscale-user-login", "")
    if allowed and web.transport(request) == "tailscale" and login.casefold() != allowed.casefold():
        return web.denied()
    return None


async def connect_pair_begin(request):
    """Step one of pairing at the home-network address: a one-time nonce for the proof (connect_pairing.begin). Nothing
    derived from the code or secret is returned, only that a pairing is open (or not)."""
    from jarvis_core import connect_lan, connect_pairing

    refused = _pair_refusal(request)
    if refused:
        return refused
    if web.transport(request) != "lan":
        return JSONResponse({"error": "Pair with the code at this address."}, status_code=400)
    try:
        reply = connect_pairing.begin()
    except connect_pairing.PairingError as error:
        return JSONResponse({"error": str(error)}, status_code=error.status)
    return JSONResponse({"ok": True, **reply, "label": connect_pairing.PROOF_LABEL,
                         "fingerprint_check": connect_pairing.check_code(connect_lan.fingerprint())})


async def connect_pair(request):
    """A new device redeems a pairing code or QR secret with its public key (Jarvis Connect C2). No sign-in: the
    code is the proof. Single use, attempt-capped and rate-limited (connect_pairing).

    Over Tailscale (a certificate the phone checks) the code or secret is sent as before. On the home-network
    listener (self-signed) it is refused in that form: the phone sends a proof bound to this listener's certificate
    instead, so a relay in the middle, or a downgraded phone, never gets the code."""
    from jarvis_core import connect_lan, connect_pairing

    refused = _pair_refusal(request)
    if refused:
        return refused
    try:
        data = await web.json_body(request)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return JSONResponse({"error": "Send JSON."}, status_code=400)
    on_lan = web.transport(request) == "lan"
    try:
        if data.get("proof") is not None or on_lan:
            if not on_lan or not data.get("proof"):
                return JSONResponse({"error": "At this address pairing needs the protected form: update the app."},
                                    status_code=400)
            listener = await anyio.to_thread.run_sync(connect_lan.fingerprint)
            paired = await anyio.to_thread.run_sync(lambda: connect_pairing.redeem_proof(
                kind=str(data.get("kind", ""))[:10], proof=str(data.get("proof", ""))[:80],
                nonce=str(data.get("nonce", ""))[:60], listener_fingerprint=listener,
                name=str(data.get("name", "") or "Android")[:60], device_type=str(data.get("type", "phone")),
                public_key=str(data.get("public_key", ""))[:400]))
        else:
            paired = await anyio.to_thread.run_sync(lambda: connect_pairing.redeem(
                code=str(data.get("code", ""))[:12], secret=str(data.get("secret", ""))[:100],
                name=str(data.get("name", "") or "Android")[:60], kind=str(data.get("type", "phone")),
                public_key=str(data.get("public_key", ""))[:400]))
    except connect_pairing.PairingError as error:
        return JSONResponse({"error": str(error)}, status_code=error.status)
    srv.record_step("done", "Device paired")
    return JSONResponse({"ok": True, **paired})


async def app_identity(request):
    """A device paired the old way offers its public key; the owner accepts it in Jarvis Desktop > My devices."""
    if not web.authorized(request) or not request.headers.get("x-jarvis-device"):
        return web.denied()
    refused = await web.check(request, "device.identity")
    if refused:
        return refused
    from jarvis_core import app_devices

    phone = app_devices.device(request.headers.get("x-jarvis-device", ""))
    if not phone:
        return web.denied()
    data = await web.json_body(request)
    try:
        result = app_devices.offer_key(phone["id"], str((data or {}).get("public_key", ""))[:400])
    except (ValueError, LookupError) as error:
        return JSONResponse({"error": str(error)}, status_code=400)
    return JSONResponse({"ok": True, "identity": result})


def net_generation(lan=None, vpn=None):
    """A short fingerprint of how this PC can be reached on the network right now: the home-network listener (certificate,
    port, addresses) and the private-VPN name. It changes when the PC's address or listener changes and stays the same across
    a plain restart, so a paired phone that sees a different value re-learns its route at once instead of waiting for its
    next scheduled sync. Told only to a paired device over its authenticated connection (connect-info, the events feed);
    it is a hash, not the addresses."""
    import hashlib

    from jarvis_core import connect_lan, connect_vpn

    lan = lan if lan is not None else connect_lan.status()
    vpn = vpn if vpn is not None else connect_vpn.status()
    usable = lan.get("running") and lan.get("fingerprint") and lan.get("addresses")
    material = {"lan": [lan.get("fingerprint"), lan.get("port"), sorted(lan.get("addresses") or [])] if usable else None,
                "vpn": [vpn.get("domain"), vpn.get("port")] if vpn.get("running") and vpn.get("domain") else None}
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode()).hexdigest()[:16]


_NET_GEN = {"at": 0.0, "value": ""}


def net_generation_cached(max_age=30.0):
    """The feed asks every ~25 s per phone: reading the certificate and the address list that often is wasted, so the value
    is reused for 30 s (connect-info always recomputes it and refreshes this)."""
    now = time.monotonic()
    if not _NET_GEN["value"] or now - _NET_GEN["at"] > max_age:
        _NET_GEN.update(value=net_generation(), at=now)
    return _NET_GEN["value"]


async def app_connect_info(request):
    """For the paired app, over its authenticated connection: how to reach this PC on the home network (certificate
    fingerprint to pin, port, addresses) and the state of its own security key (Jarvis Connect C2)."""
    if not web.authorized(request) or not request.headers.get("x-jarvis-device"):
        return web.denied()
    from jarvis_core import app_devices, connect_lan, connect_vpn

    phone = app_devices.device(request.headers.get("x-jarvis-device", ""))
    if not phone:
        return web.denied()
    lan = await anyio.to_thread.run_sync(connect_lan.status)
    usable = lan["running"] and lan["fingerprint"] and lan["addresses"]
    from jarvis_core import strict_local

    # The phone keeps the last explicit true/false it hears here (LocalOnly.kt) and fails closed when it cannot ask.
    # "grants": this device's own PC permissions, so the app can grey out what the PC would refuse (the PC still
    # decides on every call; the list only informs the phone's own screen and grants nothing).
    reply = {"identity": app_devices.identity(phone)["state"], "local_only_mode": strict_local.enabled(),
             "lan": {"fingerprint": lan["fingerprint"], "port": lan["port"],
                     "addresses": lan["addresses"]} if usable else None,
             "grants": sorted(app_devices.grants_of(phone))}
    vpn = await anyio.to_thread.run_sync(connect_vpn.status)
    if vpn["running"] and vpn["domain"]:
        # Told to the paired phone over its authenticated connection, so it can keep its pairing when the owner
        # switches its PC address to this one (and back); never from a link or a QR code.
        reply["vpn"] = {"domain": vpn["domain"], "port": vpn["port"]}
    from jarvis_core import phone_addresses

    # Every address this PC can be reached at, with how to trust its certificate: lets the phone keep its pairing when the
    # owner switches the PC address among them, and pin the home-network certificate. Same authenticated connection.
    reply["addresses"] = await anyio.to_thread.run_sync(phone_addresses.known_for_phone)
    reply["net_gen"] = net_generation(lan, vpn)  # the baseline the phone compares against (see net_generation)
    _NET_GEN.update(value=reply["net_gen"], at=time.monotonic())
    return JSONResponse(reply)


async def app_events(request):
    """The app's feed: Jarvis's alerts and approval requests (the "assistant" grant) and, for a phone that shares its
    notifications, commands such as dismissing one (the "notifications" grant, Connect C6)."""
    if not web.authorized(request):
        return web.denied()
    from jarvis_core import app_devices, connect_notifications

    from jarvis_core import connect_clipboard, device_commands

    who = web.caller(request)
    alerts = not who.device or app_devices.allowed(who.device, "assistant")
    commands = bool(who.device) and any(app_devices.allowed(who.device, grant)
                                        for grant in device_commands.grants())  # each kind re-checked in take()
    clips = bool(who.device) and app_devices.allowed(who.device, "clipboard")
    if not alerts and not commands and not clips:
        return web.capability_refused(request, "assistant")
    try:
        since = int(request.query_params.get("since", "-1"))
    except ValueError:
        since = -1
    ready = (lambda: (commands and device_commands.has(who.device))
             or (clips and connect_clipboard.has_pending(who.device))) if (commands or clips) else None
    result = await anyio.to_thread.run_sync(lambda: app_devices.wait(since, 25.0, ready),
                                            limiter=web.long_poll_limiter())
    if not alerts:
        result["events"] = []
    if who.device:  # a paired phone: a changed value tells it to re-learn its route now (net_generation)
        try:
            result["net_gen"] = await anyio.to_thread.run_sync(net_generation_cached)
        except Exception:  # noqa: BLE001 - never breaks the feed
            pass
    result["approvals"] = srv.claude_approvals() if alerts else []  # Claude/Codex requests waiting for a tap
    result["commands"] = ((device_commands.take(who.device) if commands else [])  # each kind's grant re-checked
                          + (connect_clipboard.take_pending(who.device) if clips else []))
    return JSONResponse(result)


async def app_notifications(request):
    """The phone's notifications (Connect C6): {"posted": [{key, package, app, title, text, hidden}], "removed":
    [keys]}. Kept in memory only, never logged; needs the device's "notifications" grant; dropped while paused."""
    if not web.authorized(request) or not request.headers.get("x-jarvis-device"):
        return web.denied()
    refused = await web.check(request, "device.notifications")
    if refused:
        return refused
    from jarvis_core import connect_notifications

    who = web.caller(request)
    try:
        data = await web.json_body(request)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return JSONResponse({"error": "Send JSON."}, status_code=400)
    if state.paused():
        return JSONResponse({"ok": True, "stored": 0, "dropped": len(data.get("posted") or []), "paused": True})
    posted, removed = data.get("posted") or [], data.get("removed") or []
    if not isinstance(posted, list) or not isinstance(removed, list):
        return JSONResponse({"error": "posted and removed must be lists."}, status_code=400)
    result = await anyio.to_thread.run_sync(lambda: connect_notifications.receive(who.device, posted, removed))
    return JSONResponse({"ok": True, **result})


async def app_download(request):
    if not web.authorized(request):
        return web.denied()
    apk = state.ROOT / "app" / "jarvis.apk"
    if not apk.is_file():
        return JSONResponse({"error": "The app hasn't been built yet."}, status_code=404)
    from starlette.responses import FileResponse

    return FileResponse(str(apk), media_type="application/vnd.android.package-archive", filename="Jarvis.apk")


async def brain_relay(request):
    """The phone brain's Claude requests (PhoneBrain.kt), answered with this PC's Claude access (a local
    Anthropic-compatible proxy if one is set, or the stored key), so no key is kept on the phone. Only the paired
    phone app (device key), only the phone brain's models, no streaming. Works while this PC is on."""
    if not web.authorized(request) or not request.headers.get("x-jarvis-device"):
        return web.denied()
    refused = web.capability_refused(request, "assistant")  # Jarvis Connect C1: device grants
    if refused:
        return refused
    from jarvis_core import strict_local

    if strict_local.enabled():  # strict local-only mode: this relay forwards to a cloud LLM (or a proxy to one)
        strict_local.audit_block("phone_relay", "claude")
        return JSONResponse({"type": "error", "error": {"type": "permission_error", "message": strict_local.SENTENCE},
                             "local_only_mode": True}, status_code=403)
    if state.paused():  # emergency stop wins (v2 M8)
        return JSONResponse({"error": f"{ASSISTANT_NAME} is paused. Tap Resume first."}, status_code=409)
    import httpx

    from jarvis_core import runtime
    from jarvis_core.secret_store import get_secret

    body = await request.body()
    if len(body) > 4_000_000:
        return JSONResponse({"type": "error", "error": {"type": "invalid_request_error",
                                                        "message": "Request too large"}}, status_code=413)
    try:
        data = json.loads(body)
    except ValueError:
        return JSONResponse({"type": "error", "error": {"type": "invalid_request_error", "message": "Bad JSON"}},
                            status_code=400)
    if data.get("model") not in ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5") or data.get("stream"):
        return JSONResponse({"type": "error", "error": {"type": "invalid_request_error",
                                                        "message": "Model not allowed for the phone brain"}},
                            status_code=400)
    # Only what the phone brain sends (v2 2.12, M4): the PC's Claude access isn't a general-purpose proxy.
    extra = sorted(set(data) - srv.RELAY_FIELDS) if isinstance(data, dict) else ["(not an object)"]
    tokens = data.get("max_tokens")
    if extra or not isinstance(tokens, int) or not 0 < tokens <= srv.RELAY_MAX_TOKENS:
        return JSONResponse({"type": "error", "error": {"type": "invalid_request_error",
                                                        "message": "Not allowed through the phone relay: "
                                                        + (", ".join(extra) or "max_tokens")}},
                            status_code=400)
    from jarvis_core import app_devices

    phone = app_devices.device(request.headers.get("x-jarvis-device", "")) or {"id": "?"}
    now = time.monotonic()
    recent = [stamp for stamp in srv._relay_calls.get(phone["id"], []) if now - stamp < srv.RELAY_WINDOW]
    if len(recent) >= srv.RELAY_LIMIT:
        return JSONResponse({"type": "error", "error": {"type": "rate_limit_error",
                                                        "message": "Too many phone brain requests; wait a minute"}},
                            status_code=429)
    srv._relay_calls[phone["id"]] = recent + [now]
    key = get_secret("anthropic")
    if not key:
        return JSONResponse({"type": "error", "error": {"type": "authentication_error",
                                                        "message": "Claude isn't set up on the PC"}}, status_code=503)
    base = runtime.claude_base_url(state.load_settings())
    headers = {"content-type": "application/json", "anthropic-version": "2023-06-01"}
    if base:  # the local proxy takes the stored token as a bearer token
        headers["authorization"] = f"Bearer {key}"
    else:
        headers["x-api-key"] = key
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(180, connect=5), trust_env=False) as client:
            reply = await client.post(f"{base or 'https://api.anthropic.com'}/v1/messages", content=body,
                                      headers=headers)
    except httpx.HTTPError as error:
        return JSONResponse({"type": "error", "error": {"type": "api_error",
                                                        "message": f"The PC couldn't reach Claude: {error}"[:300]}},
                            status_code=502)
    state.audit("phone_brain", "relayed", {"model": data.get("model"), "status": reply.status_code,
                                           "device": phone["id"]})
    return Response(reply.content, status_code=reply.status_code, media_type="application/json")


async def wake_samples(request):
    """The user's own "Hey Jarvis" recordings from the phone (a zip of wake-NN / other-NN / room-NN .wav files):
    saved, then the personal model is trained in the background (scripts/train_wakeword.py)."""
    if not web.authorized(request) or not request.headers.get("x-jarvis-device"):
        return web.denied()
    refused = await web.check(request, "phone.wake_samples")
    if refused:
        return refused
    if state.paused():  # emergency stop wins (v2 M8)
        return JSONResponse({"error": f"{ASSISTANT_NAME} is paused. Tap Resume first."}, status_code=409)
    import io
    import zipfile

    body = await request.body()
    if len(body) > 40_000_000:
        return JSONResponse({"error": "Too large."}, status_code=413)
    if srv._wake_training.get("process") is not None and srv._wake_training["process"].poll() is None:
        return JSONResponse({"error": "Your \"Hey Jarvis\" model is still being trained."}, status_code=409)
    sets = sorted(p for p in (state.ROOT / "wake-training").glob("2*") if p.is_dir())
    if request.query_params.get("add") != "1" and len(sets) >= srv.WAKE_SETS_KEPT:
        import shutil  # keep the newest sets only (each is up to 40 MB): v2 2.12, L8

        for old in sets[:len(sets) - srv.WAKE_SETS_KEPT + 1]:
            shutil.rmtree(old, ignore_errors=True)
    folder = state.ROOT / "wake-training" / time.strftime("%Y%m%d-%H%M%S")
    if request.query_params.get("add") == "1":
        # More recordings (normal room sound, false wakes) for the latest set of "Hey Jarvis" recordings.
        sets = sorted(p for p in (state.ROOT / "wake-training").glob("2*") if any(p.glob("wake-*.wav")))
        if not sets:
            return JSONResponse({"error": "Teach your \"Hey Jarvis\" first."}, status_code=409)
        folder = sets[-1]
    saved = 0
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            for info in archive.infolist():
                name = info.filename
                if not re.fullmatch(r"(wake|other|room|falsewake)-\d{2}\.wav", name) or info.file_size > 2_000_000:
                    continue  # only the expected recordings, never paths
                folder.mkdir(parents=True, exist_ok=True)
                target = folder / name
                if target.exists() and name.startswith(("room-", "falsewake-")):
                    # Added recordings keep the earlier ones (the phone numbers its pieces the same each time):
                    # the next free number instead.
                    kind = name.split("-")[0]
                    first = 50 if kind == "room" else 0  # room-50+ are the long "normal sounds" pieces
                    free = [n for n in range(first, 100) if not (folder / f"{kind}-{n:02d}.wav").exists()]
                    if not free:
                        continue
                    target = folder / f"{kind}-{free[0]:02d}.wav"
                target.write_bytes(archive.read(info))
                saved += 1
    except zipfile.BadZipFile:
        return JSONResponse({"error": "Not a zip."}, status_code=400)
    if saved < (3 if request.query_params.get("add") == "1" else 10):
        return JSONResponse({"error": "Too few recordings."}, status_code=400)
    with (folder / f"training-{time.strftime('%H%M%S')}.log").open("w", encoding="utf-8") as log:
        srv._wake_training["process"] = subprocess.Popen(
            [sys.executable, str(Path(srv.__file__).resolve().parent / "scripts" / "train_wakeword.py"), str(folder)],
            stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
    state.audit("wake_word", "training_started", {"recordings": saved})
    srv.record_step("running", "training your own \"Hey Jarvis\"", f"{saved} recordings")
    return JSONResponse({"ok": True, "recordings": saved})


async def wake_model(request):
    """The user's trained "Hey Jarvis" model for the phone (404 until trained)."""
    if not web.authorized(request) or not request.headers.get("x-jarvis-device"):
        return web.denied()
    path = state.ROOT / "wake-personal.json"
    if not path.is_file():
        return JSONResponse({"error": "Not trained yet."}, status_code=404)
    return Response(path.read_bytes(), media_type="application/json", headers={"Cache-Control": "no-store"})


async def app_google_key(request):
    """The PC's Google (Gemini) key, once, for the phone brain when the PC is off (the user's choice,
    2026-11-26). Only to the paired phone app (device key), over Tailscale; the app keeps it encrypted."""
    if not web.authorized(request) or not request.headers.get("x-jarvis-device"):
        return web.denied()
    refused = await web.check(request, "phone.google_key")
    if refused:
        return refused
    from jarvis_core import strict_local

    if strict_local.enabled():  # the phone would use this key to call Gemini directly: it never leaves the PC
        strict_local.audit_block("phone_google_key", "gemini")
        return JSONResponse({"error": strict_local.SENTENCE, "local_only_mode": True}, status_code=403)
    if state.paused():  # emergency stop wins (v2 M8)
        return JSONResponse({"error": f"{ASSISTANT_NAME} is paused. Tap Resume first."}, status_code=409)
    from jarvis_core.secret_store import get_secret

    key = get_secret("google")
    if not key:
        return JSONResponse({"error": "No Google key is stored on the PC."}, status_code=404)
    from jarvis_core import app_devices

    phone = app_devices.device(request.headers.get("x-jarvis-device", "")) or {}
    state.audit("phone_brain", "google_key_sent", {"device": phone.get("id", "?"), "name": phone.get("name", "")})
    return JSONResponse({"key": key}, headers={"Cache-Control": "no-store"})
