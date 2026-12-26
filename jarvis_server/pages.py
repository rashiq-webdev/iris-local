"""The HUD page, its service worker and manifest, sign-in with the PIN or the PC's local token

Moved out of voice_call_server.build_app() unchanged (Jarvis 2.0 milestone 3.7). Server state and helpers
are reached through `srv` (the voice_call_server module) at call time, so tests that patch server.X still
apply.
"""
import hmac
import secrets
import time

import anyio

from jarvis_core import login_guard, state
from jarvis_core.branding import ASSISTANT_NAME, ASSISTANT_NAME_TAMIL, PRODUCT_NAME
from starlette.responses import JSONResponse
from starlette.responses import HTMLResponse
from starlette.responses import Response
import voice_call_server as srv
from jarvis_server import web


SCRIPT_OPEN, SCRIPT_CLOSE = '<script type="module">', "</script>"


def render_brand(text):
    """voice_call.html carries @@ASSISTANT@@ (@@ASSISTANT_UPPER@@ in capitals, @@ASSISTANT_TA@@ for Tamil sample phrases) where it shows the assistant's
    name, so the name has one source (jarvis_core/branding.py). The wake phrase "Hey Iris" is written out: it is what
    the wake word models hear, not the name."""
    return (text.replace("@@ASSISTANT_TA@@", ASSISTANT_NAME_TAMIL).replace("@@ASSISTANT_UPPER@@", ASSISTANT_NAME.upper())
            .replace("@@ASSISTANT@@", ASSISTANT_NAME))


def _split_page():
    """voice_call.html stays one file to edit; it is served as the page and, separately, its module script
    (/hud.js), so the Content-Security-Policy needs no 'unsafe-inline' for scripts (security audit L3)."""
    html = render_brand(srv.PAGE.read_text(encoding="utf-8"))
    start = html.index(SCRIPT_OPEN)
    end = html.index(SCRIPT_CLOSE, start)
    script = html[start + len(SCRIPT_OPEN):end]
    tag = f'<script type="module" src="/hud.js?v={srv.page_build()}"></script>'
    return html[:start] + tag + html[end + len(SCRIPT_CLOSE):], script


async def page(request):
    return HTMLResponse(_split_page()[0], headers={
        "Content-Security-Policy": web.csp, "Cache-Control": "no-store", "X-Frame-Options": "DENY"})


async def page_script(request):
    return Response(_split_page()[1], media_type="text/javascript", headers={
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


async def service_worker(request):
    return Response(srv.SERVICE_WORKER.read_text(encoding="utf-8"), media_type="text/javascript",
                    headers={"Cache-Control": "no-store", "Service-Worker-Allowed": "/"})


async def manifest(request):
    return JSONResponse({
        "name": PRODUCT_NAME, "short_name": ASSISTANT_NAME, "start_url": "/", "scope": "/", "display": "standalone",
        "background_color": "#080f1d", "theme_color": "#080f1d", "orientation": "any",
        "icons": [{"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
                  {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
                  {"src": "/static/icons/icon-maskable-512.png", "sizes": "512x512", "type": "image/png",
                   "purpose": "maskable"}]}, media_type="application/manifest+json")


async def local_login(request):
    """Sign-in for the PC desktop window: a secret token readable only by this Windows account, sent in the body
    ({"token": ...}) by the window's own page, so it is never in an address, a history or a log."""
    if not web.helper_local(request) or web.cross_site(request):
        state.audit_capped("voice_call", "local_login_denied", {"reason": "not this PC's own window"})
        return JSONResponse({"error": "Local sign-in is only available on the PC itself."}, status_code=403)
    data = await web.json_body(request, web.SMALL_BODY)
    try:
        expected = srv.LOCAL_TOKEN.read_text(encoding="utf-8").strip()
    except OSError:
        expected = ""
    if not expected or not web.same_id(data.get("token", ""), expected):
        state.audit_capped("voice_call", "local_login_denied", {"reason": "wrong token"})
        return JSONResponse({"error": "Invalid local token."}, status_code=403)
    token = secrets.token_urlsafe(32)
    srv._sessions[token] = time.time() + srv.SESSION_SECONDS
    return web.set_session_cookie(request, JSONResponse({"ok": True}), token)


async def login(request):
    if not web.helper_local(request) and not web.remote_pin_allowed():
        state.audit_capped("voice_call", "login_denied", {"reason": "PIN sign-in from other devices is off"})
        return JSONResponse({"error": "Signing in with the PIN from another device is turned off. Pair this device instead: "
                                      f"on the PC, open {ASSISTANT_NAME} Desktop > My devices > Pair."}, status_code=403)
    data = await web.json_body(request)
    allowed_login = srv.settings().get("call_tailscale_login", "")
    if allowed_login and not web.helper_local(request) and request.headers.get("tailscale-user-login", "").casefold() != allowed_login.casefold():
        state.audit_capped("voice_call", "login_denied", {"reason": "tailscale login mismatch"})
        return JSONResponse({"error": "This Tailscale account is not allowed."}, status_code=403)
    guard, who = srv._login_guard, login_guard.caller_key(request.headers.get("tailscale-user-login", ""), web.helper_local(request))
    may_try, wait = await anyio.to_thread.run_sync(guard.attempt, who)  # counted before the PIN is compared
    if not may_try:
        state.audit_capped("voice_call", "login_denied", {"reason": "too many wrong PINs", "caller": who})
        how = (f"Wait {max(1, -(-wait // 60))} minutes, then try again." if wait else
               f"On the PC, open {ASSISTANT_NAME} Desktop > My devices > Pair to allow PIN sign-in again.")
        return JSONResponse({"error": f"Too many wrong PINs. {how}"}, status_code=429)
    if not web.same_id(data.get("pin", ""), srv.settings()["call_pin"]):  # same_id never raises on a non-ASCII PIN
        state.audit("voice_call", "login_denied", {"reason": "wrong PIN", "caller": who})
        locked = guard.wait_after(who)
        if locked:
            state.audit("voice_call", "login_locked", {"caller": who, "for": locked})
        return JSONResponse({"error": "Wrong PIN."}, status_code=403)
    await anyio.to_thread.run_sync(guard.succeeded, who)
    token = secrets.token_urlsafe(32)
    srv._sessions[token] = time.time() + srv.SESSION_SECONDS
    state.audit("voice_call", "connected", {"tailscale_login": request.headers.get("tailscale-user-login", "")})
    response = JSONResponse({"ok": True})
    return web.set_session_cookie(request, response, token)


async def status(request):
    if not web.authorized(request):
        return JSONResponse({"authorized": False})
    return JSONResponse({"authorized": True, "paused": state.paused(), "mode": state.load_settings()["mode"]})


async def hangup(request):
    # Hanging up ends the audio only; the conversation memory continues (it expires after 30 idle minutes).
    return JSONResponse({"ok": True})
