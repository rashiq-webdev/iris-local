"""Device identity for Jarvis Connect (C2): a P-256 key pair each device makes in its own secure storage (the Android
Keystore), whose public key the PC pins at pairing.

A request signed with that key carries X-Jarvis-Sig: "<unix seconds>.<nonce>.<base64 signature>". The signature is
ECDSA-SHA256 over MESSAGE (method, path with query, time, nonce). A signature is good for WINDOW seconds and each
nonce works once, so a captured request can't be replayed. Signatures are required on the local-network listener
(connect_lan), where there is no Tailscale identity in front of the server; over Tailscale they are optional.

Standard primitives from `cryptography` only; no custom crypto.
"""
import base64
import hashlib
import re
import threading
import time

WINDOW = 120  # seconds a signature stays valid (clock skew between phone and PC)
HEADER = "x-jarvis-sig"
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


def path_of(scope):
    """The signed path: the raw path plus the query string, as the client sent it."""
    query = scope.get("query_string", b"").decode("latin-1")
    return scope.get("path", "") + (f"?{query}" if query else "")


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
    """(True, "") when `header` is a fresh, unused signature by this key over this request; else (False, why)."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec

    now = time.time() if now is None else now
    parts = str(header or "").split(".")
    if len(parts) != 3:
        return False, "unsigned"
    stamp, nonce, signature = parts
    if not stamp.isdigit() or abs(now - int(stamp)) > WINDOW:
        return False, "expired"
    if not _NONCE.match(nonce):
        return False, "bad nonce"
    try:
        key = load(public_b64)
        key.verify(base64.b64decode(signature, validate=True), message(method, path, stamp, nonce),
                   ec.ECDSA(hashes.SHA256()))
    except (ValueError, InvalidSignature):
        return False, "bad signature"
    if not _remember(fingerprint(public_b64), nonce, now):
        return False, "replayed"
    return True, ""
