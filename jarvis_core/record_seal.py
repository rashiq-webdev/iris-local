"""Integrity seal for the owner's trust records (model-trust.json, model-imports.json).

A record file that says "this model may use tools" is a consent record. Anything that can write the data folder (a
restored backup, a sync client, a stray script, a hand edit) must not be able to forge one. Each file carries an
HMAC-SHA256 over its own contents, keyed with a random key that lives in Windows Credential Manager (secret_store), one
key per file, never in a file. Verification fails closed:

  verified   the MAC matches: the records are used.
  empty      no file (or an empty one): nothing to trust, nothing to forge.
  legacy     a file written before sealing existed, and no key has ever been created for it. It is NOT used. The owner
             may re-confirm it (adopt) from the models screen, or re-grant from scratch.
  tampered   a MAC is missing although the key exists, the MAC does not match, the file cannot be parsed, or the key
             cannot be read. NOT used and never adoptable: the owner re-grants from scratch.

Unverified content is never copied into a sealed write: a write that follows an unverified read replaces the file with
the new records only, and keeps the old file next to it as `<name>.unverified.bak` for the owner to look at.

What this does not cover: code running as the same Windows user can read the key from Credential Manager and re-seal
(the key protects against writers of the data folder, not against the owner's own account being compromised), and a
validly sealed older copy of the file can be put back (replay: it would undo a revoke). Both are documented in
docs/security/SECURITY_REVIEW_PHASE6_MODELS.md.
"""

import hashlib
import hmac
import json
import secrets
from pathlib import Path

from . import secret_store

SEAL_VERSION = 1
VERIFIED_STATES = ("verified", "empty")


class SealError(RuntimeError):
    """The key could not be created or the sealed file could not be written."""


class Loaded:
    """The result of reading one sealed file. `data` is the parsed JSON object (without the MAC) only when the state is
    verified; every other state has data == {} so a caller that ignores the state still gets nothing."""

    def __init__(self, state, data=None, message="", legacy=None):
        self.state = state
        self.data = data if state in VERIFIED_STATES and isinstance(data, dict) else {}
        self.message = message
        self._legacy = legacy if isinstance(legacy, dict) else {}

    @property
    def verified(self):
        return self.state in VERIFIED_STATES

    @property
    def can_adopt(self):
        return self.state == "legacy"

    def legacy_view(self):
        """What an unsealed legacy file holds (for showing the owner what they would be re-confirming)."""
        return self._legacy


class Seal:
    def __init__(self, secret_name, label):
        self.secret_name = secret_name
        self.label = label

    # ------------------------------------------------------------ key
    def _key(self, create=False):
        value = secret_store.get_secret(self.secret_name)
        if value:
            return value
        if not create:
            return None
        value = secrets.token_hex(32)
        try:
            secret_store.set_secret(self.secret_name, value)
        except Exception as error:  # noqa: BLE001 - no key, no sealed write
            raise SealError("Jarvis could not store the key that protects its trust records in Credential Manager") from error
        stored = secret_store.get_secret(self.secret_name)
        if stored != value:
            raise SealError("Jarvis could not read back the key that protects its trust records")
        return value

    def _mac(self, key, payload):
        body = json.dumps(payload, ensure_ascii=True, allow_nan=False, sort_keys=True, separators=(",", ":"))
        return hmac.new(key.encode("utf-8"), (self.label + "\n" + body).encode("utf-8"), hashlib.sha256).hexdigest()

    # ------------------------------------------------------------ read
    def load(self, path) -> Loaded:
        try:
            text = Path(path).read_text(encoding="utf-8")
        except FileNotFoundError:
            return Loaded("empty")
        except (OSError, UnicodeError):
            return Loaded("tampered", message="the record file could not be read")
        if not text.strip():
            return Loaded("empty")
        try:
            saved = json.loads(text)
        except ValueError:
            return Loaded("tampered", message="the record file is damaged")
        if not isinstance(saved, dict):
            return Loaded("tampered", message="the record file is damaged")
        mac = saved.pop("mac", None)
        try:
            key = self._key()
        except Exception:  # noqa: BLE001 - Credential Manager unavailable: nothing can be verified
            key = None
        if mac is None:
            if key is None:
                # Written before sealing existed, and no key has ever been made: the one migration case.
                return Loaded("legacy", message="these records were saved before they were protected and cannot be verified",
                              legacy=saved)
            return Loaded("tampered", message="the protection on the record file was removed")
        if key is None:
            return Loaded("tampered", message="the key that protects the records is missing")
        try:
            good = isinstance(mac, str) and hmac.compare_digest(mac, self._mac(key, saved))
        except (TypeError, ValueError):
            good = False
        if not good:
            return Loaded("tampered", message="the record file does not match its protection")
        return Loaded("verified", saved)

    # ------------------------------------------------------------ write
    def write(self, path, payload, previous: Loaded | None = None):
        """Write `payload` sealed. Needs the key (created on the first sealed write); raises SealError without one."""
        from . import state

        path = Path(path)
        key = self._key(create=True)
        sealed = dict(payload, seal=SEAL_VERSION)
        sealed["mac"] = self._mac(key, {k: v for k, v in sealed.items() if k != "mac"})
        if previous is not None and not previous.verified and path.exists():
            try:  # the unverified file is kept for the owner, never merged
                path.replace(path.with_name(path.name + ".unverified.bak"))
            except OSError:
                pass
        state.atomic_write(path, json.dumps(sealed, ensure_ascii=False, allow_nan=False, indent=1))

    def adopt(self, path, payload):
        """Seal the owner-confirmed legacy content (only valid for a `legacy` read)."""
        key = self._key(create=True)
        sealed = dict(payload, seal=SEAL_VERSION)
        sealed["mac"] = self._mac(key, {k: v for k, v in sealed.items() if k != "mac"})
        from . import state

        state.atomic_write(Path(path), json.dumps(sealed, ensure_ascii=False, allow_nan=False, indent=1))
