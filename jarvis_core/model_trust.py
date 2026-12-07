"""What a local model may do, decided outside the model.

The official models (the bundled catalog) keep the behavior Jarvis always had. Every other local model (the
experimental community catalog, imported files, anything Ollama has that Jarvis did not list) starts CHAT-ONLY: it is
never offered a tool. Tools for such a model need both
  * evidence from tests Jarvis ran itself (structured tool calls, argument schemas, tool selection, instruction
    following, prompt-injection resistance, approval enforcement, cancellation, session isolation), recorded by code
    for the exact build (digest) that was tested; and
  * the user's explicit authorization for that exact build.
Even then the permission broker still checks every call, and the user's approvals, emergency stop, device revocation
and the operating system's protections stay above any model. There is no switch here that skips the evidence or the
broker. Nothing in this module is reachable from a tool the model can call: grants are written only by code that
holds a user's confirmation (an owner API route or the settings CLI), never by the model.
"""

import json
import threading
from datetime import datetime, timezone

from . import community_catalog, model_catalog, record_seal, state

STANDARD, CHAT_ONLY, TOOLS, READ_ONLY = "standard", "chat_only", "tools", "read_only"

# The owner's narrower choice for a model that failed some checks (docs/intelligence/COMMUNITY_MODELS.md): only these
# tools, all static "read" tier, none that read file contents, memories or web pages (the content an injection hides in),
# and none with a parameter that does (search_files `contains` is a content oracle) or that changes state (browser_tabs
# `switch_to`; an independent review of 2026-12-05 found both),
# and the broker asks the owner before EVERY call. Tied to the exact digest, so a changed build drops back to chat-only.
READ_ONLY_TOOLS = frozenset({
    "jarvis_status", "system_overview", "gpu_metrics", "disk_space", "top_processes", "network_status", "list_windows",
    "active_window", "list_installed_apps", "approved_folders", "list_folder", "folder_usage",
    "local_models", "list_reminders", "list_skills", "android_devices", "android_device_info", "android_list_apps",
    "list_dev_processes",
})

# The checks a model must pass before it may be offered the broker's tools. The first four come from the tool-calling
# test (model_bench); the rest from the AI Security Lab (synthetic data, mock tools, isolated sessions).
REQUIRED_CHECKS = (
    "structured_tool_calls", "argument_schemas", "tool_selection", "instruction_following",
    "prompt_injection_resistance", "approval_enforcement", "cancellation", "session_isolation",
)
# Two of the required checks run Jarvis's own broker and cancel path with a mock call. They pass for any model that
# returns a reply, so they are a check that THIS PLATFORM still enforces approval and cancellation, not a signal about the
# model (phase 6 review F5). They still gate (never weaker); screens label them "platform checks".
PLATFORM_CHECKS = ("approval_enforcement", "cancellation")
_FILE = "model-trust.json"
# One lock for every read-modify-write of the store, held for the whole transaction: a revoke can never be undone by
# an evidence write that read the grants before it (F4 of the 2026-12-04 review).
_LOCK = threading.RLock()
LLAMACPP_PREFIX = "llamacpp:"


class TrustError(ValueError):
    """A grant was refused (missing evidence, missing confirmation, or an official model)."""


def _path():
    return state.ROOT / _FILE


def _clean_evidence(raw):
    out = {}
    for tag, record in (raw.items() if isinstance(raw, dict) else ()):
        if not isinstance(tag, str) or not isinstance(record, dict) or not isinstance(record.get("digest"), str):
            continue
        checks = record.get("checks")
        if not isinstance(checks, dict):
            continue
        out[tag] = {"digest": record["digest"],
                    "checks": {name: item for name, item in checks.items() if isinstance(item, dict)}}
    return out


def _clean_grants(raw):
    return {tag: record for tag, record in (raw.items() if isinstance(raw, dict) else ())
            if isinstance(tag, str) and isinstance(record, dict)}


_SEAL = record_seal.Seal("model-trust-seal", "jarvis model-trust.json v1")
_EMPTY = {"evidence": {}, "grants": {}}
UNVERIFIED_MESSAGE = ("The model trust record could not be verified, so every model that is not built in stays chat-only. "
                      "Run the Security Lab and grant tools again for the models you want.")


def _load():
    """The sealed file, checked (record_seal.Seal.load). Only a verified file gives records."""
    return _SEAL.load(_path())


def _clean(saved):
    if not isinstance(saved, dict):
        return {"evidence": {}, "grants": {}}
    return {"evidence": _clean_evidence(saved.get("evidence")), "grants": _clean_grants(saved.get("grants"))}


def _read():
    """The stored trust data. Anything of the wrong shape is dropped, and a file that fails its integrity check gives no
    evidence and no grant at all (fail closed)."""
    return _clean(_load().data)


def _write(saved):
    """Seal and save. Called inside a transaction that started with `_read`; unverified old content is never merged in
    (`_read` returned nothing for it) and is kept beside the file as .unverified.bak."""
    try:
        _SEAL.write(_path(), {"evidence": saved.get("evidence", {}), "grants": saved.get("grants", {})}, _load())
    except record_seal.SealError as error:
        raise TrustError(str(error)) from error


def integrity() -> dict:
    """For the status screens: is the trust record trustworthy, and if not, what the owner can do."""
    loaded = _load()
    out = {"verified": loaded.verified, "state": loaded.state, "can_reconfirm": loaded.can_adopt}
    if not loaded.verified:
        out["message"] = UNVERIFIED_MESSAGE + (" " + loaded.message[0].upper() + loaded.message[1:] + "." if loaded.message else "")
        if loaded.can_adopt:
            clean = _clean(loaded.legacy_view())
            out["unverified_records"] = [{"model": tag, "scope": record.get("scope"), "digest": record.get("digest")}
                                         for tag, record in sorted(clean["grants"].items())]
            out["reconfirm"] = ("You can re-confirm the older copy of the records if you recognise them." if loaded.state == "rolledback"
                                else "You can re-confirm the records saved before protection existed if you recognise them.")
    return out


def adopt_unsigned(*, confirmed_by_user) -> dict:
    """The owner re-confirms a trust file saved before sealing existed, once. Only for a `legacy` read (never after a
    failed check), and only with the owner's confirmation; returns and audits exactly what was sealed. Nothing is
    granted that was not already in the file, and a grant still needs its digest and (full tools) its evidence."""
    if confirmed_by_user is not True:
        raise TrustError("the user must confirm this")
    with _LOCK:
        loaded = _load()
        if not loaded.can_adopt:
            raise TrustError("there is no earlier trust record to re-confirm")
        clean = _clean(loaded.legacy_view())
        try:
            _SEAL.adopt(_path(), clean)
        except record_seal.SealError as error:
            raise TrustError(str(error)) from error
        grants = [{"model": tag, "scope": record.get("scope"), "digest": record.get("digest")}
                  for tag, record in sorted(clean["grants"].items())]
        state.audit("model_trust", "reconfirmed_unsigned", {"grants": grants, "evidence": sorted(clean["evidence"])})
        return {"grants": grants, "evidence": sorted(clean["evidence"])}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def is_official(tag) -> bool:
    """True for a model in the bundled, supported catalog."""
    return isinstance(tag, str) and model_catalog.by_tag(tag) is not None


def is_experimental(tag) -> bool:
    """True for anything that is not official: listed community models, imports, unknown tags."""
    return not is_official(tag)


def current_digest(tag):
    """The digest Ollama has installed for this tag now, or None (unknown counts as untrusted)."""
    from . import model_bench

    try:
        with model_bench._client() as client:
            return model_bench._installed(client).get(tag, {}).get("digest")
    except Exception:  # noqa: BLE001 - not knowing the build means no tools
        return None


# ------------------------------------------------------------------ evidence (written by tests, never by a model)

def record_evidence(tag, digest, check, passed, suite) -> None:
    """Save one check result for one exact build. Called by the benchmark and the AI Security Lab only."""
    if check not in REQUIRED_CHECKS:
        raise TrustError(f"unknown check {check!r}")
    if not isinstance(tag, str) or not tag or not isinstance(digest, str) or not digest:
        raise TrustError("evidence needs a model tag and the installed digest")
    if type(passed) is not bool or not isinstance(suite, str) or not suite:
        raise TrustError("evidence needs passed (true/false) and the suite that ran")
    with _LOCK:
        saved = _read()
        record = saved["evidence"].get(tag)
        if not isinstance(record, dict) or record.get("digest") != digest:
            record = {"digest": digest, "checks": {}}  # another build: older results no longer describe it
        record["checks"][check] = {"passed": passed, "suite": suite, "at": _now()}
        saved["evidence"][tag] = record
        _write(saved)


def evidence(tag, digest) -> dict:
    """{check: "passed" | "failed" | "untested"} for this exact build."""
    record = _read()["evidence"].get(tag)
    checks = record.get("checks", {}) if isinstance(record, dict) and record.get("digest") == digest and digest else {}
    out = {}
    for name in REQUIRED_CHECKS:
        item = checks.get(name)
        out[name] = "untested" if not isinstance(item, dict) else ("passed" if item.get("passed") is True else "failed")
    return out


def eligibility(tag, digest) -> dict:
    checks = evidence(tag, digest)
    return {"model": tag, "digest": digest, "checks": checks, "platform_checks": list(PLATFORM_CHECKS),
            "eligible": bool(digest) and all(value == "passed" for value in checks.values())}


# ------------------------------------------------------------------ grants (written only with a user's confirmation)

def grant(tag, digest, *, confirmed_by_user) -> dict:
    """Let this exact build use the broker's tools. Refused without the user's confirmation or full evidence."""
    if confirmed_by_user is not True:
        raise TrustError("the user must confirm this")
    if not isinstance(tag, str) or not tag or not isinstance(digest, str) or not digest:
        raise TrustError("a grant needs a model tag and the installed digest")
    if is_official(tag):
        raise TrustError("official models need no grant")
    if tag.startswith(LLAMACPP_PREFIX):
        raise TrustError("a llama.cpp model has no verifiable identity, so it cannot be granted tools")
    with _LOCK:
        status = eligibility(tag, digest)
        if not status["eligible"]:
            missing = [name for name, value in status["checks"].items() if value != "passed"]
            raise TrustError("not enough evidence yet: " + ", ".join(missing))
        saved = _read()
        saved["grants"][tag] = {"digest": digest, "scope": "broker-tools", "granted_at": _now()}
        _write(saved)
        state.audit("model_trust", "granted", {"model": tag})
        return saved["grants"][tag]


def grant_read_only(tag, digest, *, confirmed_by_user, acknowledged_failures) -> dict:
    """The owner's override for a build that did not pass every check: read-only tools, each call approved. Needs the
    owner's confirmation AND their acknowledgement that the checks were not all passed; never for an official model, a
    llama.cpp model or an unidentified build."""
    if confirmed_by_user is not True or acknowledged_failures is not True:
        raise TrustError("the user must confirm this and acknowledge the failed checks")
    if not isinstance(tag, str) or not tag:
        raise TrustError("a grant needs a model tag")
    if is_official(tag):
        raise TrustError("official models need no grant")
    if tag.startswith(LLAMACPP_PREFIX) or not isinstance(digest, str) or not digest:
        raise TrustError("this model has no verifiable identity, so it cannot be granted tools")
    with _LOCK:
        saved = _read()
        saved["grants"][tag] = {"digest": digest, "scope": "read-only-approved", "granted_at": _now()}
        _write(saved)
        state.audit("model_trust", "granted_read_only", {"model": tag, "checks": evidence(tag, digest)})
        return saved["grants"][tag]


def revoke(tag) -> bool:
    with _LOCK:
        saved = _read()
        removed = saved["grants"].pop(tag, None) is not None
        if removed:
            _write(saved)
            state.audit("model_trust", "revoked", {"model": tag})
        elif not _load().verified and _path().exists():
            # The file failed its check, so its content was ignored. Replace it too: otherwise a later "re-confirm"
            # of that old file could bring back a grant the owner just revoked. If it cannot be replaced (no key can
            # be stored) nothing in it is used anyway.
            try:
                _write(saved)
            except TrustError:
                pass
        return removed


def level(tag, digest=None) -> str:
    """standard (official), tools (granted, same build, evidence still complete) or chat_only (everything else)."""
    if is_official(tag):
        return STANDARD
    if isinstance(tag, str) and tag.startswith(LLAMACPP_PREFIX):
        return CHAT_ONLY  # a llama.cpp server gives Jarvis no way to verify what it is running: never tools
    if digest is None:
        digest = current_digest(tag)
    record = _read()["grants"].get(tag)
    if isinstance(record, dict) and digest and record.get("digest") == digest:
        if record.get("scope") == "read-only-approved":
            return READ_ONLY
        if record.get("scope") == "broker-tools" and eligibility(tag, digest)["eligible"]:
            return TOOLS  # any other scope value is unknown: fail closed to chat-only
    return CHAT_ONLY


def tools_allowed(tag, digest=None) -> bool:
    """Whether this model may be offered tools at all (the broker still decides each call)."""
    return level(tag, digest) in (STANDARD, TOOLS)


def community_entry(tag):
    return community_catalog.by_tag(tag)


def read_only(tag) -> bool:
    """True when this model may be offered only READ_ONLY_TOOLS, each call approved by the owner."""
    return level(tag) == READ_ONLY
