"""Sign-in and request checks shared by every route: who is asking, and is it allowed

Moved out of voice_call_server.build_app() unchanged (Jarvis 2.0 milestone 3.7). Server state and helpers
are reached through `srv` (the voice_call_server module) at call time, so tests that patch server.X still
apply.
"""
import json
import secrets
import time
from jarvis_core import state
from starlette.responses import JSONResponse
from starlette.responses import Response
import voice_call_server as srv
from jarvis_core.branding import ASSISTANT_NAME

_long_polls = None


def long_poll_limiter():
    """Threads for long-polls (the phone's /app/events, the helpers' /helper/poll), apart from anyio's shared pool:
    each waits up to 25 s on a thread, and enough of them must never take the threads chat and every other request
    need (security audit L9). Made on first use, inside the event loop."""
    import anyio

    global _long_polls
    if _long_polls is None:
        _long_polls = anyio.CapacityLimiter(32)
    return _long_polls


def cross_site(request):
    """A browser request made by another site's page (v2 2.12, L1): it would carry the sign-in cookie, so a page
    on any other origin (even another port on this PC) could act as the user. Browsers say where a request comes
    from (Origin, Sec-Fetch-Site); the app's native calls send neither."""
    from urllib.parse import urlsplit

    fetch_site = request.headers.get("sec-fetch-site", "")
    if fetch_site:  # set by the browser itself, unaffected by the tailscale serve proxy
        return fetch_site not in ("same-origin", "none")
    origin = request.headers.get("origin", "")
    if not origin:
        return False  # not from a page (the app's native calls, curl, the CLI)
    hosts = {request.headers.get(name, "").casefold() for name in ("host", "x-forwarded-host")} - {""}
    return urlsplit(origin).netloc.casefold() not in hosts


def request_device(request):
    """The paired device's id for the audit ("" for a browser or the PC's own HUD)."""
    from jarvis_core import app_devices

    found = app_devices.device(request.headers.get("x-jarvis-device", "")) if request.headers.get(
        "x-jarvis-device") else None
    return found["id"] if found else ""


def bearer(request):
    """The desktop app's session token (Authorization: Bearer ...), accepted only from this PC itself."""
    header = request.headers.get("authorization", "")
    if not header.casefold().startswith("bearer ") or not helper_local(request):
        return ""
    return header[7:].strip()


def session_token(request):
    """The caller's session: the web cookie, or the desktop app's bearer token."""
    return request.cookies.get("jarvis_call", "") or bearer(request)


UNPAIRED_DEVICE = "!unpaired"  # never a real device id (those are hex), so no grant is ever found for it


def caller(request):
    """Who sent this request, for the permission check (v2 3.3): Jarvis Desktop, the paired phone app, or a web page
    (the HUD on this PC, or the call page over Tailscale)."""
    from jarvis_core.permissions import Caller

    if bearer(request):
        return Caller("desktop", "", True)
    if request.headers.get("x-jarvis-device"):
        found = request_device(request)
        # A device key that names no paired device is never "a phone with no device id" (that would skip every grant
        # check): it is an unpaired caller. Its device id is a name no registry holds, so every `app_devices.allowed(...)`
        # grant check on it is False wherever a route does its own, and permissions.authorize, capability_refused and
        # needs_device refuse it outright (phase 6 review #4).
        return Caller("phone", found or UNPAIRED_DEVICE, False, unpaired=not found)
    entry = session_entry(request)
    if entry and entry.get("device"):  # the phone app's own web view: a session it opened with its device key
        return Caller("phone", entry["device"], False)
    return Caller("web", "", helper_local(request))


def capability_refused(request, capability):
    """For routes that aren't direct actions (viewing the screen, talking to the assistant): a paired device needs
    its grant (Jarvis Connect C1), and a browser signed in with the PIN from another device needs it in its own set. None to go ahead, or the refusal."""
    from jarvis_core import permissions

    who = caller(request)
    if who.unpaired:  # a device key that resolves to no paired device (removed, or never paired): refuse, never fall through
        state.audit("direct_action", "refused", {"action": capability, "channel": who.channel, "why": "unknown device"})
        return JSONResponse({"error": f"This device isn't paired with {ASSISTANT_NAME} any more."}, status_code=403)
    if permissions.remote_web(who) and not authorized(request):
        return denied()  # nobody signed in: say so, not "a browser signed in with the PIN isn't allowed"
    if not permissions.granted(who, capability):
        state.audit("direct_action", "refused", {"action": capability, "channel": who.channel, "device": who.device,
                                                  "why": "not granted"})
        return JSONResponse({"error": permissions.not_granted(who, capability)}, status_code=403)
    return None


def needs(capability, handler):
    """A read route a paired device may only use with its grant (Jarvis Connect C1); the desktop app and pages on
    this PC are unaffected. Wraps the handler in the route table so no read route is missed."""

    async def guarded(request):
        refused = capability_refused(request, capability)
        if refused is not None:
            return refused
        return await handler(request)

    guarded.__name__, guarded.__doc__ = handler.__name__, handler.__doc__
    guarded.capability = capability
    return guarded


DEVICE_ONLY = (f"Files and Privacy Mode work only from the paired {ASSISTANT_NAME} app or {ASSISTANT_NAME} Desktop on this PC (a browser "
               "signed in with the PIN has no device permissions).")


def needs_device(capability, handler, gate_only=False):
    """Routes for per-device abilities (files, Privacy Mode; Connect C5): signed in, and either a paired device
    (whose grant is checked here, or by the route's own permission check when gate_only) or Jarvis on this PC. A
    PIN browser session has no device, so no grants, so nothing here."""

    async def guarded(request):
        if not authorized(request):
            return denied()
        who = caller(request)
        if who.unpaired or not (who.device or who.this_pc):
            return JSONResponse({"error": DEVICE_ONLY}, status_code=403)
        if not gate_only:
            refused = capability_refused(request, capability)
            if refused is not None:
                return refused
        return await handler(request)

    guarded.__name__, guarded.__doc__ = handler.__name__, handler.__doc__
    guarded.capability = capability
    return guarded


SMALL_BODY = 65536  # the largest body a permission check reads: rules never see more, and a bigger one is refused (413)
HANDLER_BODY = 1048576  # the largest JSON body a handler reads through json_body


class BodyError(ValueError):
    """A request body that cannot be used as a JSON object: `status` is the HTTP answer (413 too large, 415 not JSON,
    400 malformed or not an object). A ValueError, so handlers that already catch ValueError around their body read still do."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


async def body_error_response(request, error):
    """The answer for a BodyError nobody caught (registered as the app's exception handler)."""
    return JSONResponse({"error": str(error)}, status_code=error.status)


def _is_json_type(content_type):
    mime = content_type.split(";")[0].strip().casefold()
    return mime == "application/json" or mime.endswith("+json")


async def json_body(request, limit=HANDLER_BODY):
    """The request body as a JSON object: ONE bounded reader for the permission check and the handlers, so both see the
    same data. Never "treated as empty" when it cannot be read:
    - a body with a declared non-JSON Content-Type (no type at all is accepted): BodyError 415;
    - larger than `limit` bytes, declared or streamed (chunked bodies too): BodyError 413;
    - not valid JSON, or JSON that is not an object: BodyError 400.
    Only a request with no body at all gives {}. The body is read once and cached on the request."""
    cached = request.scope.get("jarvis_json_body")
    if cached is not None:
        size, data = cached
        if size > limit:
            raise BodyError(f"The request is larger than {limit} bytes.", 413)
        return data
    declared = request.headers.get("content-length", "")
    if declared and not declared.isdigit():
        raise BodyError("The request has a bad Content-Length.", 400)
    try:
        raw = await read_limited(request, limit)
    except BodyTooLarge as error:
        raise BodyError(str(error), 413) from None
    if not raw.strip():
        return {}
    content_type = request.headers.get("content-type", "")
    if content_type and not _is_json_type(content_type):
        raise BodyError("Send the request as application/json.", 415)
    try:
        data = json.loads(raw)
    except ValueError:  # includes UnicodeDecodeError
        raise BodyError("The request body is not valid JSON.", 400) from None
    if not isinstance(data, dict):
        raise BodyError("The request body must be a JSON object.", 400)
    request.scope["jarvis_json_body"] = (len(raw), data)
    return data


async def check(request, action, extra=None, *, quiet=False, raw=False):
    """The permission check for a direct action (jarvis_core/permissions.py): None to go ahead, or the refusal. `quiet`: do not
    audit the "allowed" answer (for actions that repeat many times a second; a refusal is always audited). `raw`: the body is
    file bytes, never a request (upload chunks), so it is not read here.

    A rule that reads the request (confirmed, on, action...) is judged on the real body, read by json_body (the same reader the
    handlers use) up to SMALL_BODY bytes. A body it cannot read for the rule (not JSON: 415, too large or chunked past the
    limit: 413, malformed or not an object: 400) is refused here; it is never "no data", which used to pick the weaker branch
    of a rule (phase 6 review #1, #5). A rule that reads nothing never touches the body (a zip of wake-word samples)."""
    from jarvis_core import permissions

    data = {}
    if getattr(request, "method", "") in ("POST", "PUT", "PATCH", "DELETE") and not raw and permissions.ACTIONS[action].reads_data():
        try:
            data = await json_body(request, SMALL_BODY)
        except BodyError as error:
            state.audit("direct_action", "refused", {"action": action, "channel": caller(request).channel,
                                                      "why": f"unreadable body ({error.status})"})
            return JSONResponse({"error": str(error)}, status_code=error.status)
    reason = permissions.authorize(action, {**data, **(extra or {})}, caller(request), **({"quiet": True} if quiet else {}))
    return JSONResponse({"error": reason[0]}, status_code=reason[1]) if reason else None


def transport(request):
    """Which connection a request came over: "lan" (set only by the local-network listener, connect_lan) or "vpn"
    (set only by the VPN listener, connect_vpn), both in the ASGI scope and never taken from a header; "tailscale"
    (Tailscale Serve adds its login header) or "local"."""
    marked = request.scope.get("jarvis_transport")
    if marked in ("lan", "vpn"):
        return marked
    return "tailscale" if request.headers.get("tailscale-user-login") else "local"


def session_entry(request):
    """The web session this request's cookie names, only if it may be used on this connection: a session made over
    the VPN works only over the VPN (and has a device), and a session made anywhere else never works over the VPN."""
    entry = srv._sessions.entry(request.cookies.get("jarvis_call", ""))
    if not entry:
        return None
    on_vpn = transport(request) == "vpn"
    if (entry.get("via") == "vpn") != on_vpn:
        return None
    if on_vpn and not entry.get("device"):
        return None
    return entry


def device_ok(request, key):
    """Whether this device key belongs to a paired device, checked once per request (Jarvis Connect C2).

    On the local network and the VPN the request must also be signed with the device's pinned key
    (connect_identity): there is no Tailscale identity in front of the server there. Notes the device's presence
    and connection."""
    cached = request.scope.get("jarvis_device_ok")
    if cached is not None:
        return cached
    from jarvis_core import app_devices, connect_identity

    ok = app_devices.check(key)  # the decision (and the seam tests use); details below
    item = app_devices.device(key) if ok else None
    via = transport(request)
    if ok and via in ("lan", "vpn"):
        # The listeners' guards normally did this already and checked the body (jarvis_device_ok). Here the body has not
        # been read, so a signature over a body is not good enough.
        good, why, body_hash = (connect_identity.check_request(item, request.scope.get("method", "GET"),
                                                               connect_identity.path_of(request.scope),
                                                               connect_identity.text_headers(request.scope.get("headers")))
                                if (item or {}).get("public_key") else (False, "no pinned key", ""))
        if good and body_hash not in (None, connect_identity.EMPTY_BODY):
            good, why = False, "the body was not checked"
        if not good:
            state.audit("connect_lan" if via == "lan" else "connect_vpn", "refused",
                        {"device": (item or {}).get("id", ""), "why": why})
            ok = False
    if ok and item:
        app_devices.mark_seen(item["id"], via)
    request.scope["jarvis_device_ok"] = ok
    return ok


def authorized(request):
    token = bearer(request)
    if token:  # the desktop app on this PC (v2 6.1): no cookie, so no cross-site risk; same session store
        entry = srv._sessions.entry(token)
        return bool(entry and entry.get("exp", 0) > time.time() and entry.get("device") == "desktop")
    allowed_login = srv.settings().get("call_tailscale_login", "")
    login = request.headers.get("tailscale-user-login", "")
    if (allowed_login and transport(request) not in ("lan", "vpn") and not helper_local(request)
            and login.casefold() != allowed_login.casefold()):
        return False  # on the local network and the VPN a signed device request stands in for the Tailscale login; a page
        # opened on this PC itself has none (a forwarded request without a login, a tagged device, is refused)
    if request.scope.get("type") == "websocket" or request.method not in ("GET", "HEAD", "OPTIONS"):
        if not request.headers.get("x-jarvis-device") and cross_site(request):
            state.audit("voice_call", "cross_site_refused", {"origin": request.headers.get("origin", "")[:100]})
            return False
    device = request.headers.get("x-jarvis-device", "")
    if device:  # the Android app's background service
        return device_ok(request, device)
    if transport(request) == "lan":
        return False  # the local-network listener only serves paired devices with their key
    entry = session_entry(request)  # a cookie works only over the connection that made it (VPN vs not)
    if not entry or entry.get("exp", 0) <= time.time():
        return False
    if entry.get("device"):
        from jarvis_core import app_devices

        return app_devices.exists(entry["device"])  # removed device: its web sessions end too
    return helper_local(request) or remote_pin_allowed()  # decided now, so sessions made before the switch end too


def remote_pin_allowed():
    """Whether the call PIN may sign a browser in from another device (changed only from this PC)."""
    return state.load_settings().get("remote_pin_sign_in") is True


def denied():
    return JSONResponse({"error": "Not signed in."}, status_code=401)


# Scripts only from this server (security audit L3: the HUD's script used to be inline, which needed
# 'unsafe-inline' and so let any injected <script> run). Inline styles stay allowed: they can't run code.
csp = ("default-src 'self'; script-src 'self'; style-src 'unsafe-inline'; "
       "media-src blob: data:; img-src 'self' blob: data:; connect-src 'self'; worker-src 'self'; "
       "manifest-src 'self'; frame-ancestors 'none'")


def set_session_cookie(request, response, token):
    """Set the session cookie for HTTPS and Tailscale Serve requests."""
    secure = (request.url.scheme == "https"
              or bool(request.headers.get("tailscale-user-login") or request.headers.get("x-forwarded-for")))
    response.set_cookie("jarvis_call", token, max_age=srv.SESSION_SECONDS, httponly=True, samesite="strict",
                        secure=secure)
    return response


def new_session_cookie(request, response, device=""):
    via = "vpn" if transport(request) == "vpn" else ""  # recorded: a VPN session works only over the VPN
    if via and not device:
        raise ValueError("A VPN session belongs to a paired device.")
    token = secrets.token_urlsafe(32)
    srv._sessions.add(token, time.time() + srv.SESSION_SECONDS, device, via)
    return set_session_cookie(request, response, token)


class BodyTooLarge(ValueError):
    pass


async def read_limited(request, limit):
    """The request body, read in pieces and refused past `limit` bytes (also without a Content-Length), so a caller
    can't make the server hold an unbounded body in memory (security review 2026-11-28)."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise BodyTooLarge(f"The request is larger than {limit} bytes.")
    body = bytearray()
    async for piece in request.stream():
        body += piece
        if len(body) > limit:
            raise BodyTooLarge(f"The request is larger than {limit} bytes.")
    request._body = bytes(body)  # noqa: SLF001 - Starlette's cache: later request.json()/body() (web.check) reuse it
    return request._body


def same_id(given, expected):
    """Constant-time comparison of an approval id that never raises (non-ASCII ids made compare_digest raise)."""
    import hmac

    return hmac.compare_digest(str(given).encode("utf-8"), str(expected).encode("utf-8"))


def helper_local(request):
    """Helpers are only on this PC: never through Tailscale."""
    if request.headers.get("x-forwarded-for") or request.headers.get("tailscale-user-login"):
        return False
    if request.headers.get("host", "").split(":")[0].lower().endswith(".ts.net"):
        return False  # asked for by its tailnet name: it came through Tailscale Serve, whatever else it says
    return request.client is not None and request.client.host in ("127.0.0.1", "::1")


def helper_reply(data, token, nonce):
    """A reply the helper can trust: signed with its account's secret (v2 2.2)."""
    from jarvis_core import sessions

    body = json.dumps(data).encode("utf-8")
    return Response(body, media_type="application/json",
                    headers={"X-Jarvis-Server-Sig": sessions.reply_signature(token, nonce, body)})


async def helper_checked(request):
    """(user, token, nonce, data) for a request signed by that account's helper, else None."""
    from jarvis_core import sessions

    if not helper_local(request):
        return None
    body = await request.body()
    checked = sessions.verify_request(request.headers, body)
    if checked is None:
        state.audit("session_helper", "refused", {"user": request.headers.get("x-jarvis-helper-user", "")[:64],
                                                  "why": "bad or missing signature"})
        return None
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        return None
    return (*checked, data if isinstance(data, dict) else {})
