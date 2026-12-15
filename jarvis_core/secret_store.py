"""API keys in the operating system's credential vault: Windows Credential Manager (protected by the user's Windows
login), or on Linux the Secret Service (GNOME Keyring or KWallet) through the `keyring` package.

Keys never go into settings.json, logs, the audit trail or tool results. They are NEVER written to a plain file: on a
Linux machine with no vault (a headless server, WSL), set_secret raises SecretStoreUnavailable and get_secret finds nothing,
so features that need a key stay off instead of storing it unprotected.
"""
import sys
import time

if sys.platform == "win32":
    import win32cred
else:
    win32cred = None
    try:
        import keyring
        import keyring.errors
    except ImportError:  # pragma: no cover - keyring is a Linux dependency in pyproject.toml
        keyring = None

class SecretStoreUnavailable(RuntimeError):
    """No protected place to keep a secret on this machine."""


PREFIX = "iris/"
# The Credential Manager target names used before the 2026-12 rename. Read as a fallback and copied to PREFIX on first read
# (copied, not moved: an older copy of the app, or another checkout, may still read the old name); deleted together with the new one.
LEGACY_PREFIX = "local-jarvis/"

# has_secret() runs on every status poll; Credential Manager reads are ~ms. Answers are kept 10 s and dropped on any write here.
_PRESENT = {}
_PRESENT_TTL = 10.0


def set_secret(name, value):
    value = value.strip().lstrip("﻿").strip()  # Windows pipes can prepend a byte-order mark
    if not value or len(value) > 512 or any(ord(char) < 33 for char in value):
        raise ValueError("That doesn't look like an API key")
    _write(PREFIX + name, name, value)
    _PRESENT.pop(name, None)


def _vault():
    """The keyring backend, only when it is a real vault (not the fail or null backend)."""
    if keyring is None:
        raise SecretStoreUnavailable("The keyring package is not installed")
    backend = keyring.get_keyring()
    if getattr(backend, "priority", 0) < 1 or backend.__class__.__module__.startswith("keyring.backends.fail"):
        raise SecretStoreUnavailable("No secret vault (Secret Service) is available on this machine")
    return keyring


def _write(target, name, value):
    if win32cred is None:
        _vault().set_password("iris-local", target, value)
        return
    win32cred.CredWrite({"Type": win32cred.CRED_TYPE_GENERIC, "TargetName": target,
                         "UserName": name, "CredentialBlob": value,
                         "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE}, 0)


def _read(target):
    if win32cred is None:
        try:
            return _vault().get_password("iris-local", target)
        except Exception:  # noqa: BLE001 - no vault, locked vault or missing entry: nothing is returned
            return None
    try:
        credential = win32cred.CredRead(target, win32cred.CRED_TYPE_GENERIC)
    except Exception:  # noqa: BLE001 - pywintypes.error when missing
        return None
    blob = credential.get("CredentialBlob") or b""
    return blob.decode("utf-16-le") if isinstance(blob, bytes) else str(blob)


def get_secret(name):
    value = _read(PREFIX + name)
    if value is not None:
        return value
    value = _read(LEGACY_PREFIX + name)   # a key saved before the rename: keep it, and carry it over
    if value:
        try:
            _write(PREFIX + name, name, value)
        except Exception:  # noqa: BLE001 - the key is still returned; the copy is retried on the next read
            pass
    return value


def delete_secret(name):
    _PRESENT.pop(name, None)
    deleted = False
    for prefix in (PREFIX, LEGACY_PREFIX):
        try:
            if win32cred is None:
                _vault().delete_password("iris-local", prefix + name)
            else:
                win32cred.CredDelete(prefix + name, win32cred.CRED_TYPE_GENERIC)
            deleted = True
        except Exception:  # noqa: BLE001
            pass
    return deleted


def has_secret(name):
    now = time.monotonic()
    cached = _PRESENT.get(name)
    if cached and cached[1] > now:
        return cached[0]
    present = bool(get_secret(name))
    _PRESENT[name] = (present, now + _PRESENT_TTL)
    return present
