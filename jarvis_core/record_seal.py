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
  rolledback the MAC is valid but the file is OLDER than the newest one this PC wrote (replay of an earlier sealed copy,
             for example a restored backup). NOT used. The owner may re-confirm what it holds (the same path as `legacy`).

Rollback protection: every sealed write raises a generation number (`gen`, inside the sealed payload so it cannot be
edited) and records the same number in the Credential Manager entry that holds the key (the value is `<key>:<gen>`; an
older entry holding only the key counts as generation 0). A file whose generation is below the credential's is a
replay. A file ahead of the credential (a crash between the two stores) is accepted and the credential catches up. A
file sealed before generations existed (no `gen`) is accepted exactly once, while the credential has no generation, and is
re-sealed as generation 1 at once; after that a generation-less copy is a replay.

Unverified content is never copied into a sealed write: a write that follows an unverified read replaces the file with
the new records only, and keeps the old file next to it as `<name>.unverified.bak` for the owner to look at.

What this does not cover: code running as the same Windows user can read the key and generation from Credential Manager
and re-seal (the key protects against writers of the data folder, not against the owner's own account being compromised),
and anything that can also delete or rewrite the credential. Documented in docs/security/PHASE6_CLOSURE.md.
"""

import hashlib
import hmac
import json
import secrets
import threading
from pathlib import Path

from . import secret_store
from .branding import ASSISTANT_NAME

SEAL_VERSION = 1
VERIFIED_STATES = ("verified", "empty")
ADOPTABLE_STATES = ("legacy", "rolledback")
_LOCK = threading.RLock()


class SealError(RuntimeError):
    """The key could not be created or the sealed file could not be written."""


class Loaded:
    """The result of reading one sealed file. `data` is the parsed JSON object (without the MAC) only when the state is
    verified; every other state has data == {} so a caller that ignores the state still gets nothing."""

    def __init__(self, state, data=None, message="", legacy=None, generation=0):
        self.state = state
        self.generation = generation
        self.data = data if state in VERIFIED_STATES and isinstance(data, dict) else {}
        self.message = message
        self._legacy = legacy if isinstance(legacy, dict) else {}

    @property
    def verified(self):
        return self.state in VERIFIED_STATES

    @property
    def can_adopt(self):
        return self.state in ADOPTABLE_STATES

    def legacy_view(self):
        """What an unsealed (legacy) or rolled-back file holds (for showing the owner what they would be re-confirming)."""
        return self._legacy


class Seal:
    def __init__(self, secret_name, label):
        self.secret_name = secret_name
        self.label = label

    # ------------------------------------------------------------ key
    def _credential(self):
        """(key, generation) from the credential, or (None, 0). The value is `<key>:<gen>`; a bare key is generation 0."""
        value = secret_store.get_secret(self.secret_name)
        if not value:
            return None, 0
        key, _, gen = value.partition(":")
        try:
            generation = int(gen) if gen else 0
        except ValueError:
            return None, 0
        return (key or None), max(generation, 0)

    def _store(self, key, generation):
        value = "%s:%d" % (key, generation)
        try:
            secret_store.set_secret(self.secret_name, value)
        except Exception as error:  # noqa: BLE001 - no key, no sealed write
            raise SealError(f"{ASSISTANT_NAME} could not store the key that protects its trust records in Credential Manager") from error
        if secret_store.get_secret(self.secret_name) != value:
            raise SealError(f"{ASSISTANT_NAME} could not read back the key that protects its trust records")

    def _key(self, create=False):
        key, generation = self._credential()
        if key:
            return key
        if not create:
            return None
        key = secrets.token_hex(32)
        self._store(key, generation)
        return key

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
            key, cred_gen = self._credential()
        except Exception:  # noqa: BLE001 - Credential Manager unavailable: nothing can be verified
            key, cred_gen = None, 0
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
        gen = saved.pop("gen", None)  # covered by the MAC above, so it is what this PC wrote
        if gen is not None and (not isinstance(gen, int) or isinstance(gen, bool) or gen < 1):
            return Loaded("tampered", message="the record file does not match its protection")
        if gen is None and cred_gen == 0:
            # Sealed by a Jarvis that had no generations: accepted this once, and re-sealed as generation 1 now.
            self._migrate(path, saved, key)
            return Loaded("verified", saved, generation=1)
        if gen is None or gen < cred_gen:
            return Loaded("rolledback", message=f"this is an older copy of the record file than the last one {ASSISTANT_NAME} saved",
                          legacy=saved, generation=gen or 0)
        if gen > cred_gen:  # a crash between the two stores: the file is the newest, the credential catches up
            try:
                self._store(key, gen)
            except Exception:  # noqa: BLE001 - still verified; the next write sets it again
                pass
        return Loaded("verified", saved, generation=gen)

    def _migrate(self, path, payload, key):
        with _LOCK:
            try:
                self._seal_to(Path(path), payload, key, 1)
            except Exception:  # noqa: BLE001 - read-only folder or store: the file stays accepted until a write works
                pass

    def _seal_to(self, path, payload, key, generation):
        """Raise the credential to `generation`, then write the file; if the file cannot be written the credential goes
        back, so a failed write never leaves the credential ahead of the file (which would read as a replay)."""
        from . import state

        _, before = self._credential()
        sealed = dict(payload, seal=SEAL_VERSION, gen=generation)
        sealed["mac"] = self._mac(key, {k: v for k, v in sealed.items() if k != "mac"})
        self._store(key, generation)
        try:
            state.atomic_write(path, json.dumps(sealed, ensure_ascii=False, allow_nan=False, indent=1))
        except BaseException:
            try:
                self._store(key, before)
            except Exception:  # noqa: BLE001
                pass
            raise

    # ------------------------------------------------------------ write
    def write(self, path, payload, previous: Loaded | None = None):
        """Write `payload` sealed as the next generation. Needs the key (created on the first sealed write); raises
        SealError without one."""
        path = Path(path)
        with _LOCK:
            key = self._key(create=True)
            _, cred_gen = self._credential()
            known = previous.generation if previous is not None and previous.verified else 0
            if previous is not None and not previous.verified and path.exists():
                try:  # the unverified file is kept for the owner, never merged
                    path.replace(path.with_name(path.name + ".unverified.bak"))
                except OSError:
                    pass
            self._seal_to(path, payload, key, max(cred_gen, known) + 1)

    def adopt(self, path, payload):
        """Seal the owner-confirmed content (only valid for a `legacy` or `rolledback` read) as the next generation."""
        with _LOCK:
            key = self._key(create=True)
            _, cred_gen = self._credential()
            self._seal_to(Path(path), payload, key, cred_gen + 1)
