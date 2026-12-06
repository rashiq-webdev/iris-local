"""API keys in Windows Credential Manager (protected by the user's Windows login).

Keys never go into settings.json, logs, the audit trail or tool results.
"""
import time

import win32cred

PREFIX = "local-jarvis/"

# has_secret() runs on every status poll; Credential Manager reads are ~ms. Answers are kept 10 s and dropped on any write here.
_PRESENT = {}
_PRESENT_TTL = 10.0


def set_secret(name, value):
    value = value.strip().lstrip("﻿").strip()  # Windows pipes can prepend a byte-order mark
    if not value or len(value) > 512 or any(ord(char) < 33 for char in value):
        raise ValueError("That doesn't look like an API key")
    win32cred.CredWrite({"Type": win32cred.CRED_TYPE_GENERIC, "TargetName": PREFIX + name,
                         "UserName": name, "CredentialBlob": value,
                         "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE}, 0)
    _PRESENT.pop(name, None)


def get_secret(name):
    try:
        credential = win32cred.CredRead(PREFIX + name, win32cred.CRED_TYPE_GENERIC)
    except Exception:  # noqa: BLE001 - pywintypes.error when missing
        return None
    blob = credential.get("CredentialBlob") or b""
    return blob.decode("utf-16-le") if isinstance(blob, bytes) else str(blob)


def delete_secret(name):
    _PRESENT.pop(name, None)
    try:
        win32cred.CredDelete(PREFIX + name, win32cred.CRED_TYPE_GENERIC)
        return True
    except Exception:  # noqa: BLE001
        return False


def has_secret(name):
    now = time.monotonic()
    cached = _PRESENT.get(name)
    if cached and cached[1] > now:
        return cached[0]
    present = bool(get_secret(name))
    _PRESENT[name] = (present, now + _PRESENT_TTL)
    return present
