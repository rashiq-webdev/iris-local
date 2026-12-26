"""Device identity for Jarvis Connect (C2): a P-256 key pair each device makes in its own secure storage (the Android
Keystore), whose public key the PC pins at pairing.

A request signed with that key carries X-Jarvis-Sig2: "<unix seconds>.<nonce>.<SHA-256 of the body, hex>.<base64
signature>". The signature is ECDSA-SHA256 over message_v2 (method, path with query, time, nonce, body hash). A signature
is good for WINDOW seconds and each nonce works once, so a captured request can't be replayed. Signatures are required on
the local-network and VPN listeners (connect_lan, connect_vpn), where there is no Tailscale identity in front of the
server; over Tailscale they are optional.

The first form (X-Jarvis-Sig: "<unix seconds>.<nonce>.<base64 signature>" over `message`) does not cover the body. It is
accepted for one release, only from a device paired before v2, and only until that device has sent its first v2
signature (check_request); every use is audited. The phone app sends both headers, so it also works with an older PC. A
request with a v2 header is judged on that header alone: a bad one never falls back to v1.
TO REMOVE in the release after the first one with v2: HEADER, message, verify, the v1 branch of check_request, "sig" in
app_devices, and X-Jarvis-Sig in the Android app (docs/connect/SECURITY_REVIEW.md, "Request signatures").

Standard primitives from `cryptography` only; no custom crypto.
"""
import base64
import hashlib
import re
import threading
import time

WINDOW = 120  # seconds a signature stays valid (clock skew between phone and PC)
HEADER, HEADER_V2 = "x-jarvis-sig", "x-jarvis-sig2"
EMPTY_BODY = hashlib.sha256(b"").hexdigest()
MAX_BODY = 16 * 1024 * 1024  # the largest signed body held in memory to check it (an upload chunk is 8 MB)
_BODY_HASH = re.compile(r"^[0-9a-f]{64}$")
_NONCE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
_seen = {}  # (key fingerprint, nonce) -> when it can be forgotten
_seen_lock = threading.Lock()


def load(public_b64):
    """The public key from base64 SubjectPublicKeyInfo DER. ValueError unless it is an EC P-256 key."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import load_der_public_key

    try:
        raw = base64.b64decode(str(public_b64 or ""), validate=True)
        if not 60 <= len(raw) <= 200:
            raise ValueError("size")
        key = load_der_public_key(raw)
    except Exception as error:  # noqa: BLE001 - any parse failure is the same answer
        raise ValueError("Not a valid device key.") from error
    if not isinstance(key, ec.EllipticCurvePublicKey) or key.curve.name != "secp256r1":
        raise ValueError("The device key must be an EC P-256 key.")
    return key


def normalize(public_b64):
    """The canonical form to store (re-encoded DER), so the same key always compares equal."""
    from cryptography.hazmat.primitives import serialization

    der = load(public_b64).public_bytes(serialization.Encoding.DER,
                                        serialization.PublicFormat.SubjectPublicKeyInfo)
    return base64.b64encode(der).decode("ascii")


def fingerprint(public_b64):
    """A short SHA-256 fingerprint the owner can compare with the one the phone shows (e.g. 3F2A-91C0-...)."""
    digest = hashlib.sha256(base64.b64decode(public_b64)).hexdigest().upper()[:20]
    return "-".join(digest[i:i + 4] for i in range(0, 20, 4))


def message(method, path, stamp, nonce):
    return f"jarvis-connect-v1\n{stamp}\n{nonce}\n{method.upper()}\n{path}".encode("utf-8")


def message_v2(method, path, stamp, nonce, body_hash):
    return f"jarvis-connect-v2\n{stamp}\n{nonce}\n{method.upper()}\n{path}\n{body_hash}".encode("utf-8")


def path_of(scope):
    """The signed path: the raw path plus the query string, as the client sent it."""
    query = scope.get("query_string", b"").decode("latin-1")
    return scope.get("path", "") + (f"?{query}" if query else "")


def text_headers(raw):
    return {name.decode("latin-1").lower(): value.decode("latin-1") for name, value in raw or []}


def _remember(key_id, nonce, now):
    with _seen_lock:
        for item in [k for k, until in _seen.items() if until < now]:
            del _seen[item]
        if (key_id, nonce) in _seen:
            return False
        if len(_seen) > 50_000:  # a flood of signed requests: refuse rather than grow without limit
            return False
        _seen[(key_id, nonce)] = now + 2 * WINDOW
        return True


def verify(public_b64, method, path, header, now=None):
    """(True, "") when `header` is a fresh, unused v1 signature by this key over this request; else (False, why)."""
    parts = str(header or "").split(".")
    if len(parts) != 3:
        return False, "unsigned"
    stamp, nonce, signature = parts
    return _verify(public_b64, stamp, nonce, signature, message(method, path, stamp, nonce), now)


def verify_v2(public_b64, method, path, header, now=None):
    """(True, "", body hash) when `header` is a fresh, unused v2 signature by this key; else (False, why, ""). The caller
    must still compare the hash with the body it receives (signed_body)."""
    parts = str(header or "").split(".")
    if len(parts) != 4 or not _BODY_HASH.match(parts[2]):
        return False, "unsigned", ""
    stamp, nonce, body_hash, signature = parts
    good, why = _verify(public_b64, stamp, nonce, signature, message_v2(method, path, stamp, nonce, body_hash), now)
    return good, why, body_hash if good else ""


OLD_APP = "Update the Iris app on this phone."
_old_audited = {}  # device id -> when its v1 signature was last audited


def check_request(item, method, path, headers):
    """Whether a paired device signed this request with its pinned key: (True, "", body hash) or (False, why, ""). The body
    hash is None for a v1 signature, which says nothing about the body. `headers` maps lower-case names to text."""
    from . import app_devices, state

    public, device_id = item["public_key"], item["id"]
    if HEADER_V2 in headers:
        good, why, body_hash = verify_v2(public, method, path, headers[HEADER_V2])
        if good and item.get("sig") != 2:
            app_devices.signs_v2(device_id)  # from now on v1 is refused for this device
        return good, why, body_hash
    good, why = verify(public, method, path, headers.get(HEADER))
    if not good:
        return False, why, ""
    if item.get("sig") == 2:
        return False, OLD_APP, ""
    now = time.time()
    if now - _old_audited.get(device_id, 0) > 3600:
        _old_audited[device_id] = now
        state.audit("connect_identity", "old_signature", {"device": device_id, "path": path[:80]})
    return True, "", None


async def signed_body(scope, receive, body_hash):
    """Read the whole body and compare it with the signed hash, before anything acts on it. (receive for the app, None), or
    (None, (status, why))."""
    declared = dict(scope.get("headers") or []).get(b"content-length", b"0")
    if not declared.isdigit() or int(declared) > MAX_BODY:
        return None, (413, "The request is too large.")
    parts, size = [], 0
    while True:
        event = await receive()
        if event["type"] != "http.request":
            return None, (400, "The request ended early.")
        size += len(event.get("body", b""))
        if size > MAX_BODY:
            return None, (413, "The request is too large.")
        parts.append(event.get("body", b""))
        if not event.get("more_body"):
            break
    body = b"".join(parts)
    if hashlib.sha256(body).hexdigest() != body_hash:
        return None, (401, "The request body isn't the signed one.")
    given = False

    async def again():
        nonlocal given
        if given:
            return await receive()
        given = True
        return {"type": "http.request", "body": body, "more_body": False}

    return again, None


def _verify(public_b64, stamp, nonce, signature, signed, now=None):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec

    now = time.time() if now is None else now
    if not stamp.isdigit() or abs(now - int(stamp)) > WINDOW:
        return False, "expired"
    if not _NONCE.match(nonce):
        return False, "bad nonce"
    try:
        key = load(public_b64)
        key.verify(base64.b64decode(signature, validate=True), signed,
                   ec.ECDSA(hashes.SHA256()))
    except (ValueError, InvalidSignature):
        return False, "bad signature"
    if not _remember(fingerprint(public_b64), nonce, now):
        return False, "replayed"
    return True, ""
