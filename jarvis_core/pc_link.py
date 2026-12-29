"""Other PCs: this PC as a paired device of another PC that runs Iris (Iris Connect, PC to PC).

The other PC needs nothing new: to it, this PC is one more paired device (type "pc"), which starts with only the
"assistant" ability and can do what its owner switches on there (My devices). This module is the client half the phone app
has in PairingFlow.kt, DeviceIdentity.kt and LanClient.kt:

- its own EC P-256 key pair for each other PC, and the device key that PC gave it, both in the operating system's vault
  (secret_store), never in a file. Removing a PC deletes them;
- the certificate at a home address is pinned. Pairing first LOOKS at the certificate (the handshake ends, nothing is
  sent), the owner compares its check code with the one the other PC shows, and only then a proof bound to exactly that
  certificate is sent, never the code. From then on that certificate is the only one trusted there;
- a Tailscale name (*.ts.net) has a normal certificate, checked against the system store and the host name;
- every request is signed with the pinned key (connect_identity, version 2 only), built fresh here. Nothing that came
  from this PC's own app (session, cookie, headers) is ever passed on;
- where it connects: only private IPv4 addresses and *.ts.net names the owner typed, or that the paired PC told it over
  its authenticated connection. No redirects (the live screen's socket included), no proxies.

Only this PC's own screens use it (jarvis_server/other_pcs.py): never a phone, never a tool the assistant can call.
"""
import asyncio
import base64
import hashlib
import json
import re
import secrets
import shutil
import socket
import ssl
import threading
import time
import weakref
from datetime import datetime
from ipaddress import IPv4Address
from urllib.parse import urlencode

from . import connect_identity, connect_lan, connect_pairing, state
from .branding import ASSISTANT_NAME

MAX_PCS = 10
MAX_ROUTES = 6
LOOK_SECONDS = 600     # how long a certificate that was looked at may be used for pairing
CONNECT_SECONDS = 5
REPLY_MAX = 4 * 1024 * 1024  # the largest JSON or preview answer read into memory
_TS_NAME = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.ts\.net")
_ID = re.compile(r"[0-9a-f]{12}")
_lock = threading.RLock()  # also for reading: on Windows a file that is being read can't be replaced
_looks = {}   # (host, port) -> (certificate DER, until)
_good = {}    # PC id -> the route that answered last
_clients = weakref.WeakKeyDictionary()  # event loop -> {route key: httpx client}: connections are reused, a tap must not wait for TLS


class LinkError(Exception):
    """One sentence for the owner, and the HTTP status this PC's own app gets. `code` names the cases a screen acts on."""

    def __init__(self, message, status=502, code=""):
        super().__init__(message)
        self.status, self.code = status, code


class _Vault:
    """The operating system's credential vault. The names carry this install's id: the vault belongs to the Windows account, so
    two Iris data folders on one account must not read each other's keys. Tests replace `vault` and never touch the real one."""

    @staticmethod
    def _name(pc_id, what):
        return f"other-pc/{connect_lan.install_id()}/{pc_id}/{what}"

    def get(self, pc_id, what):
        from . import secret_store

        return secret_store.get_secret(self._name(pc_id, what))

    def put(self, pc_id, what, value):
        from . import secret_store

        secret_store.set_secret(self._name(pc_id, what), value)

    def drop(self, pc_id):
        from . import secret_store

        for what in ("identity", "device-key"):
            secret_store.delete_secret(self._name(pc_id, what))


vault = _Vault()


# ------------------------------------------------------------------------------------------------ saved PCs
def _file():
    return state.ROOT / "other-pcs.json"


def _load():
    try:
        with _lock:
            data = json.loads(_file().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return []
    except OSError:  # there, but not readable just now: never treated as "none saved", which the next save would make true
        raise LinkError("The list of your other PCs couldn't be read. Try again.", 500) from None
    return [item for item in data if isinstance(item, dict) and _ID.fullmatch(str(item.get("id", "")))
            and isinstance(item.get("routes"), list)] if isinstance(data, list) else []


def _save(items):
    for wait in (0.05, 0.2, 0.5, None):
        try:
            return state.atomic_write(_file(), json.dumps(items, indent=1))
        except PermissionError:  # a virus scanner or a backup has it open for a moment
            if wait is None:
                raise LinkError("The list of your other PCs couldn't be saved. Try again.", 500) from None
            time.sleep(wait)


def _public(item):
    return {"id": item["id"], "name": item["name"], "added": item.get("added", ""),
            "addresses": [_label(route) for route in item["routes"]]}


def pcs():
    """The saved PCs, for this PC's own app (no keys, no certificates). Asks nobody."""
    return [_public(item) for item in _load()]


def _item(pc_id):
    for item in _load():
        if item["id"] == pc_id:
            return item
    raise LinkError("That PC isn't saved here any more.", 404)


def rename(pc_id, name):
    name = _clean_name(name)
    if not name:
        raise LinkError("Give the PC a name.", 400)
    with _lock:
        items = _load()
        for item in items:
            if item["id"] == pc_id:
                item["name"] = name
                _save(items)
                return _public(item)
    raise LinkError("That PC isn't saved here any more.", 404)


def _forget(pc_id):
    with _lock:
        items = _load()
        kept = [item for item in items if item["id"] != pc_id]
        if len(kept) == len(items):
            raise LinkError("That PC isn't saved here any more.", 404)
        _save(kept)
    _good.pop(pc_id, None)
    vault.drop(pc_id)
    state.audit("other_pc", "removed", {"id": pc_id})


def _clean_name(name):
    return " ".join("".join(ch if ch.isprintable() else " " for ch in str(name or "")).split())[:60]


# ------------------------------------------------------------------------------------------------ addresses
def parse_address(text):
    """The route for an address the owner typed: {"host", "port", "mode"}. mode "pinned" (a home address: the certificate the
    owner compares) or "ca" (a Tailscale name: a normal certificate). LinkError for anything else. (A *.ts.net name can be
    published to the internet by its owner; its certificate is checked against the name either way.)"""
    raw = str(text or "").strip().rstrip("/")
    if raw.lower().startswith("https://"):
        raw = raw[8:]
    found = re.fullmatch(r"([A-Za-z0-9.-]{1,253})(?::(\d{1,5}))?", raw)
    if not found:
        raise LinkError("Type the address the other PC shows, for example 192.168.1.20:8766.", 400)
    host, port = found.group(1).lower(), int(found.group(2) or 0)
    if port > 65535 or (found.group(2) and port == 0):
        raise LinkError("That port isn't valid.", 400)
    if _TS_NAME.fullmatch(host):
        return {"host": host, "port": port or 443, "mode": "ca"}
    try:
        IPv4Address(host)
    except ValueError:
        raise LinkError("Use the other PC's home address (like 192.168.1.20:8766) or its Tailscale name (ending in "
                        ".ts.net).", 400) from None
    if not connect_lan.private_address(host):
        raise LinkError("That isn't an address on your home network. Over Tailscale, use the other PC's name (ending in .ts.net) "
                        "instead of its number.", 400)
    return {"host": host, "port": port or connect_lan.DEFAULT_PORT, "mode": "pinned"}


def _label(route):
    standard = 443 if route["mode"] == "ca" else 0
    return route["host"] if route["port"] == standard else f"{route['host']}:{route['port']}"


def _key(route):
    return f"{route['mode']}|{route['host']}|{route['port']}|{route.get('fingerprint', '')}"


# ------------------------------------------------------------------------------------------------ certificates
def _peer_certificate(host, port):
    """The certificate a server shows (DER). The handshake is all that happens: no request, no key, no code is sent."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    with socket.create_connection((host, port), timeout=CONNECT_SECONDS) as raw:
        with context.wrap_socket(raw) as tls:
            return tls.getpeercert(True)


def _digest(der):
    return hashlib.sha256(der).hexdigest().upper()


def _pinned_context(der):
    """Trusts exactly this (self-signed) certificate: another one fails in the handshake, before anything is sent."""
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False  # the pin replaces the name
    context.verify_mode = ssl.CERT_REQUIRED
    context.load_verify_locations(cadata=ssl.DER_cert_to_PEM_cert(der))
    return context


def _system_context():
    context = ssl.create_default_context()
    try:
        import certifi

        context.load_verify_locations(certifi.where())  # Windows fetches many authorities only on first use (phone_addresses._probe)
    except (ImportError, OSError):
        pass
    return context


def _context(route):
    if route["mode"] == "ca":
        return _system_context()
    der = base64.b64decode(route["cert"]) if route.get("cert") else _peer_certificate(route["host"], route["port"])
    if _digest(der) != route["fingerprint"]:
        raise ssl.SSLCertVerificationError("another certificate")
    return _pinned_context(der)


def _own_fingerprint():
    return connect_lan.fingerprint()


def look(address):
    """Step one of connecting at a home address: whose certificate is there? Returns the check code the owner compares with the
    one the other PC shows. For a Tailscale name there is nothing to compare."""
    route = parse_address(address)
    if route["mode"] == "ca":
        return {"address": _label(route), "compare": False, "fingerprint": "", "check_code": ""}
    try:
        der = _peer_certificate(route["host"], route["port"])
    except ssl.SSLError:
        raise LinkError(f"Something answers at that address, but it isn't {ASSISTANT_NAME}. Check the number.", 502) from None
    except OSError:
        raise LinkError(UNREACHABLE_HOME, 502, "unreachable") from None
    fingerprint = _digest(der)
    if fingerprint == _own_fingerprint():
        raise LinkError("That is this PC. Type the other PC's address.", 400)
    now = time.monotonic()
    for old in [k for k, (_, until) in list(_looks.items()) if until < now]:
        _looks.pop(old, None)
    _looks[(route["host"], route["port"])] = (der, now + LOOK_SECONDS)
    return {"address": _label(route), "compare": True, "fingerprint": fingerprint,
            "check_code": connect_pairing.check_code(fingerprint)}


UNREACHABLE_HOME = (f"Nothing answered there. On the other PC, open {ASSISTANT_NAME}, go to My devices, then Privacy & network, and turn on "
                    "Local network connection. Both PCs must be on the same home network.")


# ------------------------------------------------------------------------------------------------ signed requests
def _new_identity():
    """(secret text for the vault, public key as the other PC pins it)."""
    from cryptography.hazmat.primitives.asymmetric import ec

    private = ec.generate_private_key(ec.SECP256R1())
    number = private.private_numbers().private_value.to_bytes(32, "big")
    return base64.b64encode(number).decode("ascii"), _public_key(private)


def _public_key(private):
    from cryptography.hazmat.primitives import serialization

    return base64.b64encode(private.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).decode("ascii")


def _private_key(text):
    from cryptography.hazmat.primitives.asymmetric import ec

    return ec.derive_private_key(int.from_bytes(base64.b64decode(text), "big"), ec.SECP256R1())


def signature(private, method, path, body=b""):
    """The X-Jarvis-Sig2 header for exactly this method, path (with its query as sent) and body."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec

    stamp, nonce, body_hash = str(int(time.time())), secrets.token_urlsafe(18), hashlib.sha256(body).hexdigest()
    signed = private.sign(connect_identity.message_v2(method, path, stamp, nonce, body_hash), ec.ECDSA(hashes.SHA256()))
    return f"{stamp}.{nonce}.{body_hash}.{base64.b64encode(signed).decode('ascii')}"


def _credentials(pc_id):
    identity, device_key = vault.get(pc_id, "identity"), vault.get(pc_id, "device-key")
    if not identity or not device_key:
        raise LinkError("This PC has lost its key for the other PC. Remove it here and there, then connect again with a new code.", 409, "no_key")
    return _private_key(identity), device_key


NOT_PAIRED = "The other PC doesn't know this PC any more. Remove it here, then connect again with a new code."
WRONG_PC = ("Another computer answered at that address, so nothing was sent. If the other PC was set up again, remove it here and "
            "connect again.")
NO_ANSWER = f"The other PC doesn't answer. Is it on, awake and running {ASSISTANT_NAME}?"


def _routes(item):
    """The addresses to try, the one that worked last first."""
    routes, good = list(item["routes"]), _good.get(item["id"])
    return sorted(routes, key=lambda route: _key(route) != good)


async def _client(route):
    import httpx

    pool = _clients.setdefault(asyncio.get_running_loop(), {})
    key = _key(route)
    if key not in pool:
        context = await asyncio.to_thread(_context, route)
        if key not in pool:  # another request may have made it while this one looked
            pool[key] = httpx.AsyncClient(
                verify=context, trust_env=False, headers={"Accept-Encoding": "identity"}, follow_redirects=False, base_url=f"https://{route['host']}:{route['port']}",
                timeout=httpx.Timeout(30, connect=CONNECT_SECONDS), limits=httpx.Limits(max_connections=8, keepalive_expiry=60))
    pool[key].cookies.clear()  # a cookie is refused on the other side, and is never ours to keep
    return pool[key]


def _is_certificate_problem(error):
    seen = error
    while seen is not None:
        if isinstance(seen, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(seen):
            return True
        seen = seen.__cause__ or seen.__context__
    return False


async def _first_answer(item, attempt):
    """Run `attempt(route)` at each address until one connects. Only a connection that never opened moves on to the next one, so
    nothing is ever sent twice."""
    import httpx

    wrong = False
    for route in _routes(item):
        try:
            result = await attempt(route)
        except (httpx.ConnectError, httpx.ConnectTimeout, OSError, TimeoutError) as error:
            wrong = wrong or _is_certificate_problem(error)
            continue
        _good[item["id"]] = _key(route)
        return result
    _good.pop(item["id"], None)
    raise LinkError(WRONG_PC, 502, "wrong_pc") if wrong else LinkError(NO_ANSWER, 502, "unreachable")


async def send(pc_id, method, path, body=b"", content_type="", timeout=30.0):
    """One signed request to a paired PC. The answer is open (stream): the caller reads or closes it."""
    import httpx

    item = await asyncio.to_thread(_item, pc_id)
    private, device_key = await asyncio.to_thread(_credentials, pc_id)

    async def attempt(route):
        client = await _client(route)
        headers = {"X-Jarvis-Device": device_key, **({"Content-Type": content_type} if content_type else {})}
        request = client.build_request(method, path, content=body or None, headers=headers,
                                       timeout=httpx.Timeout(timeout, connect=CONNECT_SECONDS))
        request.headers["X-Jarvis-Sig2"] = signature(private, method, request.url.raw_path.decode("ascii"), body)
        return await client.send(request, stream=True)

    try:
        return await _first_answer(item, attempt)
    except httpx.HTTPError:
        raise LinkError("The connection to the other PC broke off. Try again.", 502, "unreachable") from None


def _still_on():
    """Emergency stop also ends what is already running."""
    if state.paused():
        raise LinkError(f"{ASSISTANT_NAME} is paused.", 409, "paused")


def _plain(response):
    """Only an answer that isn't compressed: a few hundred bytes could unpack to more than this PC's memory."""
    if response.headers.get("content-encoding", "identity").strip().lower() not in ("", "identity"):
        raise LinkError("The other PC's answer wasn't understood.", 502)


async def _read(response, limit=REPLY_MAX):
    import httpx

    data = bytearray()
    try:
        _plain(response)
        async for piece in response.aiter_raw():
            data += piece
            if len(data) > limit:
                raise LinkError("The other PC's answer is too large.", 502)
    except httpx.HTTPError:
        raise LinkError("The connection to the other PC broke off. Try again.", 502, "unreachable") from None
    finally:
        await response.aclose()
    return bytes(data)


def _json(raw):
    try:
        data = json.loads(raw)
    except ValueError:
        data = None
    return data if isinstance(data, dict) else {}


def problem(status, raw):
    """The LinkError for an answer that isn't a success: the other PC's own sentence where it has one."""
    why = str(_json(raw).get("error", ""))[:300]
    if status == 401:
        if why == "expired":
            return LinkError("The clocks of the two PCs are more than two minutes apart. Set both to the right time.", 409, "clock")
        return LinkError(NOT_PAIRED, 409, "not_paired" if "Unknown device" in why else "refused")
    if status == 403 and ("isn't paired" in why or "Unknown device" in why):
        return LinkError(NOT_PAIRED, 409, "not_paired")
    if status == 403 and "isn't allowed to" in why:
        return LinkError(f"The other PC doesn't allow this yet. On it, open My devices, choose this PC and switch it on. ({why})", 403,
                         "not_allowed")
    if 300 <= status < 400:
        return LinkError("The other PC's answer wasn't understood.", 502)
    return LinkError(f"The other PC says: {why}" if why else f"The other PC refused it ({status}).",
                     status if status in (400, 403, 404, 409, 413, 415, 423, 429, 507) else 502)


async def call(pc_id, method, path, data=None, *, body=b"", content_type="", timeout=30.0, raw=False):
    """A signed request answered in memory: the JSON object, or (content type, bytes) with raw=True. LinkError when refused."""
    if data is not None:
        body, content_type = json.dumps(data).encode("utf-8"), "application/json"
    response = await send(pc_id, method, path, body, content_type, timeout)
    answer = await _read(response)
    if not 200 <= response.status_code < 300:
        raise problem(response.status_code, answer)
    return (response.headers.get("content-type", ""), answer) if raw else _json(answer)


# ------------------------------------------------------------------------------------------------ pairing
async def pair(address, code, name="", fingerprint=""):
    """Pair this PC with the PC at `address` using the 6 digits it shows. At a home address `fingerprint` must be the certificate
    `look` saw and the owner compared."""
    import httpx

    route = parse_address(address)
    code = re.sub(r"\D", "", str(code or ""))
    if len(code) != 6:
        raise LinkError("The code has 6 digits.", 400)
    if len(_load()) >= MAX_PCS:
        raise LinkError(f"{MAX_PCS} PCs are already saved. Remove one first.", 409)
    if route["mode"] == "pinned":
        der, until = _looks.get((route["host"], route["port"]), (b"", 0))
        if not der or until < time.monotonic() or _digest(der) != str(fingerprint).upper():
            raise LinkError("Check the address again first, then compare the codes.", 409, "look_again")
        route.update(fingerprint=_digest(der), cert=base64.b64encode(der).decode("ascii"))
    else:
        from . import remote_access

        mine = (await asyncio.to_thread(remote_access.status)).get("address") or ""
        if mine.removeprefix("https://").rstrip("/").lower() == route["host"]:
            raise LinkError("That is this PC. Type the other PC's name.", 400)
    identity, public = _new_identity()
    # The name the other PC lists this one under: it is the owner's own PC, told over a checked connection.
    about = {"name": _clean_name(socket.gethostname()) or "PC", "type": "pc", "public_key": public}
    try:
        client = await _client(route)
        if route["mode"] == "pinned":
            begun = await _pair_post(client, "/connect/pair/begin", {})
            nonce = str(begun.get("nonce", ""))[:60]
            proof = connect_pairing.proof_for("code", code, route["fingerprint"], nonce, base64.b64decode(public))
            paired = await _pair_post(client, "/connect/pair", {**about, "kind": "code", "proof": proof, "nonce": nonce})
        else:
            paired = await _pair_post(client, "/connect/pair", {**about, "code": code})
    except (httpx.HTTPError, OSError) as error:
        if _is_certificate_problem(error):
            raise LinkError("The certificate at that address isn't the one you compared, so nothing was sent.", 502, "wrong_pc") from None
        raise LinkError(UNREACHABLE_HOME if route["mode"] == "pinned" else NO_ANSWER, 502, "unreachable") from None
    device_key, device_id = str(paired.get("device_key", "")), str(paired.get("id", ""))
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,200}", device_key):
        raise LinkError("The other PC's answer wasn't understood.", 502)
    item = {"id": secrets.token_hex(6), "name": _clean_name(name) or f"PC at {route['host'].split('.ts.net')[0]}",
            "added": datetime.now(state.IST).isoformat(timespec="seconds"), "device_id": device_id[:20], "routes": [route]}

    def keep():
        why = "This PC has no protected place to keep the key"
        try:
            vault.put(item["id"], "identity", identity)
            vault.put(item["id"], "device-key", device_key)
            why = "This PC couldn't write its list of PCs"
            with _lock:
                _save([*_load(), item])
        except Exception as error:  # noqa: BLE001 - no vault (a headless Linux PC): never fall back to a file
            vault.drop(item["id"])
            raise LinkError(f"{why}, so the other PC wasn't saved. Remove this PC there in My devices.", 500) from error

    await asyncio.to_thread(keep)
    state.audit("other_pc", "paired", {"id": item["id"], "how": route["mode"]})
    return _public(item)


async def _pair_post(client, path, data):
    response = await client.send(client.build_request("POST", path, json=data), stream=True)
    raw = await _read(response, 65536)
    if response.status_code == 200:
        return _json(raw)
    answer = _json(raw)
    if answer.get("reason") == "account":
        raise LinkError("The two PCs use different Tailscale accounts. Sign in to Tailscale with the same account on both, then try "
                        "again.", 403)
    if response.status_code == 410:
        raise LinkError("The other PC isn't waiting for a new device. On it, open My devices, then Pair, press Pair a new device, and use the "
                        "code it shows.", 409)
    if response.status_code == 403 and "Private" in str(answer.get("error", "")):
        raise LinkError("The other PC treats its network as public, so it doesn't answer there. On it, open Windows Settings, Network, "
                        "and set your home network to Private.", 409)
    if response.status_code == 403:
        raise LinkError("That code isn't right. After 5 wrong tries the other PC needs to make a new one.", 403, "wrong_code")
    raise LinkError(f"The other PC says: {str(answer.get('error', ''))[:300]}" if answer.get("error")
                    else f"The other PC refused it ({response.status_code}).", 502)


async def remove(pc_id):
    """Forget a PC. It is told first, so this PC disappears from its list too; when it can't be reached, that is said."""
    item = await asyncio.to_thread(_item, pc_id)
    told = False
    if item.get("device_id"):
        try:
            await call(pc_id, "POST", "/app/devices/revoke", {"id": item["device_id"]}, timeout=8)
            told = True
        except LinkError as error:
            told = error.code == "not_paired"  # it had already removed this PC
    await asyncio.to_thread(_forget, pc_id)
    return {"ok": True, "told": told}


# ------------------------------------------------------------------------------------------------ what the other PC says about itself
def _learned_routes(item, told):
    """The addresses the paired PC listed, kept to what this PC accepts: private IPv4 addresses with a certificate, *.ts.net names."""
    known = {route["fingerprint"]: route.get("cert", "") for route in item["routes"] if route.get("fingerprint")}
    routes = []
    for entry in told if isinstance(told, list) else []:
        if not isinstance(entry, dict):
            continue
        try:
            route = parse_address(entry.get("address"))
        except LinkError:
            continue
        if route["mode"] != entry.get("mode"):
            continue
        if route["mode"] == "pinned":
            fingerprint = str(entry.get("fingerprint", "")).upper()
            if not re.fullmatch(r"[0-9A-F]{64}", fingerprint):
                continue
            route["fingerprint"] = fingerprint
            if known.get(fingerprint):
                route["cert"] = known[fingerprint]
        routes.append(route)
    routes.sort(key=lambda route: route["mode"] != "pinned")  # at home first: faster
    have = {(route["host"], route["port"]) for route in routes}
    routes += [route for route in item["routes"] if (route["host"], route["port"]) not in have]  # what the owner typed stays
    return routes[:MAX_ROUTES]


async def info(pc_id):
    """Is it there, over which way, and what does it allow this PC to do."""
    began = time.monotonic()
    reply = await call(pc_id, "GET", "/app/connect-info", timeout=15)
    took = round((time.monotonic() - began) * 1000)

    def learn():
        with _lock:
            items = _load()
            for item in items:
                if item["id"] == pc_id:
                    routes = _learned_routes(item, reply.get("addresses"))
                    if routes != item["routes"]:
                        item["routes"] = routes
                        _save(items)
                    return _public(item)
        raise LinkError("That PC isn't saved here any more.", 404)

    item = await asyncio.to_thread(learn)
    grants = [str(grant)[:40] for grant in reply.get("grants") or [] if isinstance(grant, str)][:60]
    return {**item, "online": True, "way": "tailscale" if str(_good.get(pc_id, "")).startswith("ca|") else "home", "ms": took,
            "grants": grants}


def find(seconds=2.5):
    """PCs that announce Iris on the home network right now: [{"address", "saved"}]. A hint only: the certificate decides."""
    try:
        from zeroconf import ServiceBrowser, Zeroconf
    except ImportError:
        return []
    names, mine = set(), f"Jarvis-{connect_lan.install_id()}."

    class Listener:
        def add_service(self, _zc, _kind, name):
            names.add(name)

        update_service = add_service

        def remove_service(self, _zc, _kind, name):
            names.discard(name)

    try:
        zc = Zeroconf()
    except OSError:
        return []
    out = []
    try:
        ServiceBrowser(zc, connect_lan.SERVICE, Listener())
        time.sleep(seconds)
        saved = {(route["host"], route["port"]) for item in _load() for route in item["routes"]}
        for name in sorted(names)[:20]:
            service = None if name.startswith(mine) else zc.get_service_info(connect_lan.SERVICE, name, timeout=1000)
            for host in service.parsed_addresses() if service else []:
                if connect_lan.private_address(host) and ":" not in host:
                    out.append({"address": f"{host}:{service.port}", "saved": (host, service.port) in saved})
    finally:
        zc.close()
    return out


# ------------------------------------------------------------------------------------------------ live screen
async def open_screen(pc_id, quality=""):
    """A signed WebSocket to the other PC's live screen (/screen/ws, the tile stream). LinkError when it can't be opened."""
    from websockets.asyncio.client import connect
    from websockets.exceptions import InvalidStatus, WebSocketException

    class Straight(connect):
        """The library follows redirects by itself, with our key in the headers. Never here."""

        def process_redirect(self, exc):
            return exc

    item = await asyncio.to_thread(_item, pc_id)
    private, device_key = await asyncio.to_thread(_credentials, pc_id)
    path = "/screen/ws" + (f"?{urlencode({'q': quality})}" if quality in ("low", "high") else "")

    async def attempt(route):
        context = await asyncio.to_thread(_context, route)
        return await Straight(f"wss://{route['host']}:{route['port']}{path}", ssl=context, proxy=None, compression=None,
                              open_timeout=10, max_size=16 * 1024 * 1024,
                              additional_headers={"X-Jarvis-Device": device_key, "X-Jarvis-Sig2": signature(private, "GET", path)})

    try:
        return await _first_answer(item, attempt)
    except InvalidStatus as error:
        raise problem(error.response.status_code, bytes(error.response.body or b"")) from None
    except WebSocketException:
        raise LinkError("The other PC's live screen didn't open. Try again.", 502) from None


# ------------------------------------------------------------------------------------------------ files
def query(**values):
    return urlencode({key: str(value) for key, value in values.items()})


def _place(name):
    """A free name in this PC's Downloads folder for a file from the other PC. The other PC's name is only a suggestion."""
    from . import connect_files, tools_files

    folder = tools_files.known_folder("downloads")
    folder.mkdir(parents=True, exist_ok=True)
    try:
        name = connect_files.check_name(str(name))
    except ValueError:
        name = "file from the other PC"
    stem, dot, extension = name.rpartition(".")
    if not dot:
        stem, extension = name, ""
    for number in range(1, 1000):
        target = folder / (name if number == 1 else f"{stem} ({number}){dot}{extension}")
        try:
            with open(target, "xb"):  # reserves the name: two downloads at once never share it
                return target
        except FileExistsError:
            continue
    raise LinkError("There are too many files with that name in Downloads.", 409)


SPARE = 1024 ** 3  # free space a copy always leaves on this PC


async def download(pc_id, share, path):
    """Copy one file from the other PC's shared folder into this PC's Downloads: {"name", "size"}."""
    import httpx

    response = await send(pc_id, "GET", "/api/v1/connect/files/download?" + query(share=share, path=path), timeout=60)
    if response.status_code != 200:
        raise problem(response.status_code, await _read(response, 65536))
    target, done = None, False
    try:
        _plain(response)
        length = response.headers.get("content-length", "")
        if not re.fullmatch(r"[0-9]{1,15}", length):
            raise LinkError("The other PC didn't say how large the file is, so it wasn't copied.", 502)
        expected, size = int(length), 0
        target = await asyncio.to_thread(_place, str(path).replace("\\", "/").rsplit("/", 1)[-1])
        if shutil.disk_usage(target.parent).free < expected + SPARE:
            raise LinkError("There isn't enough free space on this PC for that file.", 507)
        await asyncio.to_thread(_mark_from_network, target)  # first, so that even an unfinished copy carries it
        with open(target, "r+b") as out:  # "wb" would take the mark away again
            async for piece in response.aiter_raw(1024 * 1024):
                _still_on()
                size += len(piece)
                if size > expected:
                    break
                await asyncio.to_thread(out.write, piece)
        if size != expected:
            raise LinkError("The copy stopped partway, so it was thrown away. Try again.", 502)
        done = True
    except httpx.HTTPError:
        raise LinkError("The connection broke off partway, so the copy was thrown away. Try again.", 502, "unreachable") from None
    except OSError as error:
        raise LinkError(f"Couldn't save it in Downloads: {error.strerror or error}"[:200], 507) from None
    finally:
        await response.aclose()
        if target is not None and not done:
            target.unlink(missing_ok=True)
    state.audit("other_pc", "file_received", {"id": pc_id, "bytes": size})
    return {"name": target.name, "size": size}


def _mark_from_network(path):
    """Windows' own "came from another computer" mark, so a program copied over is checked before it runs."""
    import sys

    if sys.platform == "win32":
        try:
            with open(f"{path}:Zone.Identifier", "w", encoding="ascii") as mark:
                mark.write("[ZoneTransfer]\nZoneId=3\n")
        except OSError:
            pass  # a drive without this feature (FAT, exFAT)


UPLOAD_PIECE = 4 * 1024 * 1024  # each piece is signed whole; the other side takes at most 8 MB


async def upload(pc_id, share, folder, name, size, pieces):
    """Send one file (an async stream of bytes) into a writable shared folder of the other PC."""
    about = {"share": share, "dir": folder, "name": name, "size": size}
    for _ in range(2):
        begun = await call(pc_id, "POST", "/api/v1/connect/files/upload", about)
        upload_id = str(begun.get("id", ""))
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", upload_id):
            raise LinkError("The other PC's answer wasn't understood.", 502)
        if not begun.get("offset"):
            break
        # It offers to carry on an unfinished one with the same name and size. That may have been another file: start clean.
        await call(pc_id, "POST", f"/api/v1/connect/files/upload/{upload_id}/cancel", {})
    else:
        raise LinkError("The other PC still holds an unfinished copy of that file. Try again in a moment.", 409)
    base, offset, waiting, finished = f"/api/v1/connect/files/upload/{upload_id}", 0, bytearray(), False

    async def put(piece):
        nonlocal offset
        _still_on()
        reply = await call(pc_id, "POST", f"{base}/chunk?offset={offset}", body=piece, content_type="application/octet-stream", timeout=120)
        offset += len(piece)
        if reply.get("offset") != offset:
            raise LinkError("The other PC didn't get the whole file. Try again.", 502)

    try:
        async for piece in pieces:
            waiting += piece
            if offset + len(waiting) > size:
                raise LinkError("The file changed while it was being sent. Try again.", 409)
            while len(waiting) >= UPLOAD_PIECE:
                await put(bytes(waiting[:UPLOAD_PIECE]))
                del waiting[:UPLOAD_PIECE]
        if waiting:
            await put(bytes(waiting))
        if offset != size:
            raise LinkError("The file didn't arrive whole. Try again.", 409)
        result = await call(pc_id, "POST", f"{base}/finish", {"conflict": "rename"}, timeout=120)
        finished = True
    finally:
        if not finished:
            try:
                await asyncio.shield(call(pc_id, "POST", f"{base}/cancel", {}, timeout=8))
            except (LinkError, asyncio.CancelledError):
                pass  # the other PC clears unfinished uploads by itself
    state.audit("other_pc", "file_sent", {"id": pc_id, "bytes": size})
    return {"ok": True, "name": str(result.get("name", name))[:200]}


# ------------------------------------------------------------------------------------------------ clipboard
async def clipboard(pc_id, action):
    """"take": the other PC's copied text to this PC's clipboard. "send": this PC's to the other one. Both sides hold back text
    that looks like a password (connect_clipboard)."""
    from . import connect_clipboard

    try:
        if action == "take":
            found = await call(pc_id, "GET", "/api/v1/connect/clipboard/pc")
            text = found.get("text")
            if isinstance(text, str) and text:
                await asyncio.to_thread(connect_clipboard.write_pc, text)
        else:
            found = await asyncio.to_thread(connect_clipboard.read_pc)
            text = found.get("text")
            if text:
                await call(pc_id, "POST", "/api/v1/connect/clipboard/pc", {"text": text})
    except LinkError:
        raise
    except Exception as error:  # noqa: BLE001 - pywin32 raises its own error type
        raise LinkError(f"Couldn't use this PC's clipboard: {getattr(error, 'strerror', None) or error}"[:200], 409) from None
    if text:
        state.audit("other_pc", "clipboard", {"id": pc_id, "action": action, "length": len(text)})
        return {"ok": True, "length": len(text)}
    if found.get("held"):
        raise LinkError(f"Not copied: {str(found['held'])[:200]}.", 409, "held")
    raise LinkError("Nothing is copied there." if action == "take" else "Nothing is copied on this PC.", 409, "empty")
