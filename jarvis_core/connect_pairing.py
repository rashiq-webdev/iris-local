"""Pairing a new device with this PC (Jarvis Connect C2), without the call PIN.

The owner starts a pairing in Jarvis Desktop (this PC only, never while Jarvis is paused). That makes one pairing at a
time, valid for CODE_SECONDS:
- a 6-digit code to type into the phone, and
- a long random secret carried in the QR code (jarvis-connect://pair?...).

The phone redeems either one together with the public half of the key pair it made in its secure storage
(connect_identity); the PC pins that key on the new device. A pairing works once. Wrong guesses burn it after
MAX_TRIES, and after GLOBAL_FAILS failures in FAIL_WINDOW seconds all redeeming stops for that window, so the
6-digit code can't be brute-forced. Only hashes of the code and secret are kept, in memory.

Pairing at an address whose certificate the phone cannot check (the home-network listener's self-signed one): the
phone never sends the code. It asks for a one-time nonce (begin), then sends a proof (HMAC-SHA256, keyed with the
stored sha256 of the code or QR secret) over the listener certificate fingerprint it saw, the nonce, and its public key
(redeem_proof). A relay in the middle presents a different certificate, so its proof fails here. What the proof does
NOT do: stop an active attacker who sits on the connection, drops the phone's request and guesses the 6 digits offline
from the proof. No PAKE library is installed, and a PIN-keyed value on an unauthenticated channel is guessable offline,
so the phone must also anchor the certificate out of band: the QR code carries its fingerprint, or the owner compares
the fingerprint the phone shows with the one the PC shows (docs/security/PAIRING_ANY_ADDRESS.md).
"""
import hashlib
import hmac
import re
import secrets
import sys
import threading
import time

from . import state
from .branding import ASSISTANT_NAME

# A Linux PC may run the server without the desktop app.
NOT_OPEN = f"No pairing is open. Start one on the PC: {ASSISTANT_NAME} Desktop > My devices" + (
    ", or run iris.py pair." if sys.platform.startswith("linux") else ".")
CODE_SECONDS = 300
MAX_TRIES = 5
GLOBAL_FAILS = 20
FAIL_WINDOW = 600
_lock = threading.Lock()
_current = {}
_fails = []
_nonces = {}  # nonce -> expiry (unix seconds); single use
NONCE_SECONDS = 60
MAX_NONCES = 40
PROOF_LABEL = "iris-pair-v2"


class PairingError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _hash(value):
    return hashlib.sha256(str(value).encode("utf-8")).hexdigest()


def start(now=None):
    """A new pairing (replacing any open one, whose code and link stop working): {"code", "secret", "expires_in"}.
    Shown once to the owner."""
    now = time.time() if now is None else now
    code = f"{secrets.randbelow(10 ** 6):06d}"
    secret = secrets.token_urlsafe(24)
    with _lock:
        _current.clear()
        _nonces.clear()
        _current.update(code=_hash(code), secret=_hash(secret), until=now + CODE_SECONDS, tries=0)
    state.audit("connect_pairing", "started", {"seconds": CODE_SECONDS})
    return {"code": code, "secret": secret, "expires_in": CODE_SECONDS}


def cancel():
    with _lock:
        had = bool(_current)
        _current.clear()
        _nonces.clear()
    if had:
        state.audit("connect_pairing", "cancelled", {})
    return had


def seconds_left(now=None):
    now = time.time() if now is None else now
    with _lock:
        return max(0, int(_current["until"] - now)) if _current and _current["until"] > now else 0


def _failed(now, why):
    _fails.append(now)
    _current["tries"] = _current.get("tries", 0) + 1
    burned = _current.get("tries", 0) >= MAX_TRIES
    if burned:
        _current.clear()
    state.audit("connect_pairing", "failed", {"why": why, "burned": burned})


def check_code(fingerprint):
    """The certificate check code (the first 20 hex digits of the SHA-256, in groups of four) both screens show."""
    digits = "".join(ch for ch in str(fingerprint or "").upper() if ch in "0123456789ABCDEF")[:20]
    return "-".join(digits[i:i + 4] for i in range(0, len(digits), 4))


def link(secret="", addresses=(), fingerprint="", pc=""):
    """The text of a pairing QR code (jarvis-connect://pair?...). With only a secret (no home-network listener) it is
    exactly the v=1 link older apps read. With addresses it is v=2: `a=host:port` for each (private IPv4 only), `fp=` the
    SHA-256 of the listener certificate those addresses share, and `s=` the secret when a pairing is open. A link
    without a secret just tells the app where to pair and what certificate to expect; the code is still typed."""
    from urllib.parse import urlencode

    pairs = []
    hosts = []
    for address in addresses:
        text = str(address).removeprefix("https://")
        if fingerprint and ":" not in text:
            text += ":443"  # a pinned address always spells its port out (the app refuses it otherwise)
        hosts.append(text)
    v2 = bool(hosts)
    pairs.append(("v", 2 if v2 else 1))
    if secret:
        pairs.append(("s", secret))
    if pc:
        pairs.append(("pc", str(pc)[:40]))
    if v2:
        if fingerprint:
            pairs.append(("fp", fingerprint.upper()))
        pairs.extend(("a", host) for host in hosts[:4])
    return "jarvis-connect://pair?" + urlencode(pairs)


def begin(now=None):
    """A one-time nonce for a proof. PairingError when no pairing is open (no oracle for anyone scanning) or when too
    many nonces are waiting. Nothing derived from the code is ever returned."""
    now = time.time() if now is None else now
    with _lock:
        for old in [n for n, until in _nonces.items() if until <= now]:
            del _nonces[old]
        if not _current or _current["until"] <= now:
            _current.clear()
            raise PairingError(NOT_OPEN, 410)
        if len(_nonces) >= MAX_NONCES:
            raise PairingError("Too many pairing attempts at once. Wait a minute.", 429)
        nonce = secrets.token_urlsafe(18)
        _nonces[nonce] = now + NONCE_SECONDS
    return {"nonce": nonce, "expires_in": NONCE_SECONDS}


def proof_message(kind, listener_fingerprint, nonce, public_key_der):
    """What the phone and the PC both MAC: label, which credential, the listener certificate (SHA-256 hex, upper case),
    the nonce and the SHA-256 of the phone's public key (DER)."""
    return "\n".join((PROOF_LABEL, kind, str(listener_fingerprint).upper(), nonce,
                      hashlib.sha256(public_key_der).hexdigest())).encode("utf-8")


def proof_for(kind, credential, listener_fingerprint, nonce, public_key_der):
    """The proof the phone computes from the code or secret it holds (reference implementation, used by the tests and
    mirrored in the Android app: key = sha256(credential) as 32 raw bytes)."""
    key = hashlib.sha256(str(credential).encode("utf-8")).digest()
    return hmac.new(key, proof_message(kind, listener_fingerprint, nonce, public_key_der), hashlib.sha256).hexdigest()


def redeem_proof(*, kind="", proof="", nonce="", listener_fingerprint="", name="", device_type="phone",
                 public_key="", now=None):
    """Pair a device by proof (see the module docstring). Same single use, try limit and global limit as redeem."""
    import base64

    from . import app_devices, connect_identity

    now = time.time() if now is None else now
    if kind not in ("code", "secret") or not isinstance(proof, str) or not re.fullmatch(r"[0-9a-f]{64}", proof):
        raise PairingError("That pairing request isn't valid.", 400)
    if not listener_fingerprint:
        raise PairingError("This connection can't pair with a proof.", 400)
    try:
        public_key = connect_identity.normalize(public_key)
    except ValueError as error:
        raise PairingError(str(error)) from None
    if device_type not in app_devices.TYPES:
        raise PairingError(f"type must be one of {', '.join(app_devices.TYPES)}")
    with _lock:
        _fails[:] = [t for t in _fails if now - t < FAIL_WINDOW]
        if len(_fails) >= GLOBAL_FAILS:
            _current.clear()
            _nonces.clear()
            state.audit("connect_pairing", "refused", {"why": "too many failures"})
            raise PairingError("Too many wrong pairing codes. Wait 10 minutes, then start a new pairing at the PC.", 429)
        if not _current or _current["until"] <= now:
            _current.clear()
            raise PairingError(NOT_OPEN, 410)
        until = _nonces.pop(str(nonce), 0)  # used up whatever the proof says
        if until <= now:
            raise PairingError("That pairing attempt expired. Try again.", 403)
        expected = hmac.new(bytes.fromhex(_current["code" if kind == "code" else "secret"]),
                            proof_message(kind, listener_fingerprint, nonce, base64.b64decode(public_key)),
                            hashlib.sha256).hexdigest()
        if not hmac.compare_digest(proof, expected):
            _failed(now, "wrong proof (" + kind + ")")
            raise PairingError("That pairing code isn't right, or this isn't your PC's certificate.", 403)
        _current.clear()  # single use, whatever happens next
        _nonces.clear()
    try:
        token, device_id = app_devices.register(name, kind=device_type, public_key=public_key)
    except ValueError as error:
        raise PairingError(str(error), 409) from None
    state.audit("connect_pairing", "paired", {"id": device_id, "type": device_type, "via": "proof",
                                              "key": connect_identity.fingerprint(public_key)})
    return {"device_key": token, "id": device_id, "days": app_devices.KEY_DAYS}


def redeem(*, code="", secret="", name="", kind="phone", public_key="", now=None):
    """Pair the device: its new device key (shown to it once) and its id. PairingError on any refusal."""
    from . import app_devices, connect_identity

    now = time.time() if now is None else now
    try:
        public_key = connect_identity.normalize(public_key)
    except ValueError as error:
        raise PairingError(str(error)) from None
    if kind not in app_devices.TYPES:
        raise PairingError(f"type must be one of {', '.join(app_devices.TYPES)}")
    with _lock:
        _fails[:] = [t for t in _fails if now - t < FAIL_WINDOW]
        if len(_fails) >= GLOBAL_FAILS:
            _current.clear()
            state.audit("connect_pairing", "refused", {"why": "too many failures"})
            raise PairingError("Too many wrong pairing codes. Wait 10 minutes, then start a new pairing at the PC.", 429)
        if not _current or _current["until"] <= now:
            _current.clear()
            raise PairingError(NOT_OPEN, 410)
        given = _hash(secret) if secret else _hash(code) if code else ""
        expected = _current["secret"] if secret else _current["code"]
        if not given or not hmac.compare_digest(given, expected):
            _failed(now, "wrong secret" if secret else "wrong code")
            raise PairingError("That pairing code isn't right.", 403)
        _current.clear()  # single use, whatever happens next
    try:
        token, device_id = app_devices.register(name, kind=kind, public_key=public_key)
    except ValueError as error:
        raise PairingError(str(error), 409) from None
    state.audit("connect_pairing", "paired", {"id": device_id, "type": kind,
                                              "key": connect_identity.fingerprint(public_key)})
    return {"device_key": token, "id": device_id, "days": app_devices.KEY_DAYS}
