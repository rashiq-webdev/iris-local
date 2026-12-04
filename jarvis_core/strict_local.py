"""Strict local-only mode: the one place that decides whether anything may leave this PC for a cloud AI or speech
service (docs/intelligence/LOCAL_ONLY.md).

The setting `local_only_mode` (default off) is read fresh from the settings store on every check, so flipping it takes
effect for the very next call, including a cloud turn that is already running (the engines check again per call).

Rules: nothing falls back silently. A blocked attempt raises CloudNotAllowed with SENTENCE (plain words the user can
read or hear) and is audited as kind + provider name only, never content.
"""
from . import state

SENTENCE = "Local-only mode is on: this stays on your PC."

# Tools that hand the user's words to an external cloud coding agent (Claude Code, Codex). Refused in strict mode.
EXTERNAL_AI_TOOLS = frozenset({"claude_code_send", "claude_code_start", "open_claude_code_window"})
# Direct actions (permissions.ACTIONS) that do the same from a screen or phone.
EXTERNAL_AI_ACTIONS = frozenset({"claude.start", "claude.send", "codex.send"})


class CloudNotAllowed(RuntimeError):
    pass


def enabled(settings=None):
    """True when strict local-only mode is on. `settings` is an already loaded dict; otherwise the store is read."""
    if settings is None:
        try:
            settings = state.load_settings()
        except Exception:  # noqa: BLE001 - if the setting cannot be read, fail closed
            return True
    return bool(settings.get("local_only_mode"))


def audit_block(kind, provider=""):
    """Record a blocked cloud attempt. Never any content."""
    try:
        state.audit("local_only", "blocked", {"kind": str(kind)[:40], "provider": str(provider)[:40]})
    except Exception:  # noqa: BLE001 - auditing must never turn a block into a crash
        pass


def guard(kind, provider="", settings=None):
    """Raise CloudNotAllowed(SENTENCE) (audited) when strict mode is on; otherwise do nothing."""
    if enabled(settings):
        audit_block(kind, provider)
        raise CloudNotAllowed(SENTENCE)
