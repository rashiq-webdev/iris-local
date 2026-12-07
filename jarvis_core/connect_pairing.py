"""Pairing a new device with this PC (Jarvis Connect C2), without the call PIN.

The owner starts a pairing in Jarvis Desktop (this PC only, never while Jarvis is paused). That makes one pairing at a
time, valid for CODE_SECONDS:
- a 6-digit code to type into the phone, and
- a long random secret carried in the QR code (jarvis-connect://pair?...).

The phone redeems either one together with the public half of the key pair it made in its secure storage
(connect_identity); the PC pins that key on the new device. A pairing works once. Wrong guesses burn it after
MAX_TRIES, and after GLOBAL_FAILS failures in FAIL_WINDOW seconds all redeeming stops for that window, so the
6-digit code can't be brute-forced. Only hashes of the code and secret are kept, in memory.
"""
import hashlib
import hmac
import secrets
import threading
import time

from . import state
from .branding import ASSISTANT_NAME

CODE_SECONDS = 300
MAX_TRIES = 5
GLOBAL_FAILS = 20
FAIL_WINDOW = 600
_lock = threading.Lock()
_current = {}
_fails = []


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
        _current.update(code=_hash(code), secret=_hash(secret), until=now + CODE_SECONDS, tries=0)
    state.audit("connect_pairing", "started", {"seconds": CODE_SECONDS})
    return {"code": code, "secret": secret, "expires_in": CODE_SECONDS}


def cancel():
    with _lock:
        had = bool(_current)
        _current.clear()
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
            raise PairingError(f"No pairing is open. Start one in {ASSISTANT_NAME} Desktop > My devices.", 410)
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
