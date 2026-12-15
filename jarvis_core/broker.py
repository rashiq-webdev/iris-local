"""Central permission broker enforced outside the language model.

Every model tool call passes through Broker.before_tool_call (OpenJarvis's
governance hook) before the executor runs it. The broker validates the actual
arguments, applies the current mode and the risk tier the tool computes from
those arguments, and asks a trusted confirmer when required. The model never
sees or controls the confirmer, and no tool can change mode, roots or grants.
"""
import ctypes
import json
import sys
import threading

from . import state
from .tooling import validate
from .branding import ASSISTANT_NAME

# phone: requests from the PIN-protected call page. Approval needs a tap on that page showing the exact action;
# the spoken words themselves never approve anything.
CHANNELS = ("terminal", "dashboard", "json", "voice", "unattended", "phone")


def terminal_confirm(summary):
    if not (sys.stdin.isatty() and sys.stderr.isatty()):
        return False
    print(f"\n{ASSISTANT_NAME} approval required\n{summary}\nType YES to allow: ", end="", file=sys.stderr, flush=True)
    return input().strip() == "YES"


DIALOG_MAX = 3000  # characters a Windows message box shows reliably


class _UnattendedTaintDenial(str):
    """A detailed caller-facing reason that requires redaction in the approval audit."""


def _audit_host(value):
    from urllib.parse import urlsplit

    try:
        return urlsplit(str(value)).hostname or ""
    except ValueError:
        return ""


def audit_args(name, args):
    """Tool arguments as written to the audit log: a link sent to a phone keeps only its host (a reset or download
    token in the path or query must not live on in the log)."""
    if name == "connect_send_link" and isinstance(args, dict) and "url" in args:
        return {**args, "url": _audit_host(args["url"])}
    return args


def dialog_confirm(summary):
    """Native Windows message box owned by the Jarvis process. Defaults to No."""
    if sys.platform != "win32":
        return False  # no native approval box off Windows: the answer is No (approve from the phone or the terminal)
    flags = 0x4 | 0x30 | 0x100 | 0x40000 | 0x10000  # YESNO | WARNING | DEFBUTTON2 | TOPMOST | SETFOREGROUND
    text = f"{summary}\n\nAllow {ASSISTANT_NAME} to do this?"
    if len(text) > DIALOG_MAX:  # never approve what the owner can't see in full
        return False
    return ctypes.windll.user32.MessageBoxW(None, text, f"{ASSISTANT_NAME} approval", flags) == 6


class Broker:
    def __init__(self, tools, channel, *, confirmer=None, mode=None, cancel=None, grants=None):
        if channel not in CHANNELS:
            raise ValueError("Unknown entry point")
        self.tools = {tool.name: tool for tool in tools}
        self.channel = channel
        self._live_grants = False  # True when the grants came from the settings file: a revoke then reaches this request
        if mode and grants is not None:  # fully specified by the caller (the AI Security Lab): read no real settings
            self.mode, self.grants = mode, set(grants)
        else:
            settings = state.load_settings()
            self.mode = mode or settings["mode"]
            self.grants = set(grants if grants is not None else settings["grants"])
            self._live_grants = grants is None
        if confirmer is None:
            confirmer = {"terminal": terminal_confirm, "dashboard": dialog_confirm}.get(channel)
        self.confirmer = confirmer
        self.last_denial = ""
        self.always_confirm = False  # a read-only-granted model: the owner approves every call, whatever its tier
        self.observer = None  # optional callable(event, tool_name, details) for live activity views
        self._approved = []
        self._lock = threading.Lock()
        self.cancel = cancel  # this request's state.CancelToken (Stop ends only this request)
        self.request_text = ""  # the user's own words for this request (destinations they gave are allowed)
        self.tainted = set()  # untrusted tools whose output this request has read (v2 2.10, see taint.py)
        self.seen_urls = set()  # links exactly as they appeared in that output

    def decide(self, name, args):
        """Return (allowed, reason). Runs confirmation when needed."""
        tool = self.tools.get(name)
        if tool is None:
            return False, "unknown tool"
        if state.paused():
            return False, f"{ASSISTANT_NAME} is paused by emergency stop"
        if state.turn_cancelled():
            return False, "you stopped this request"
        from . import strict_local

        if name in strict_local.EXTERNAL_AI_TOOLS and strict_local.enabled():
            strict_local.audit_block("external_ai_tool", name)
            return False, strict_local.SENTENCE + " Sending this to Claude Code or Codex would leave it"
        try:
            validate(tool, args)
            assessment = tool.assess(args)
        except (ValueError, OSError, LookupError) as error:
            return False, str(error)
        risk = assessment.risk
        from . import taint

        why = taint.needs_approval(name, args, self.request_text, self.tainted, self.seen_urls)
        if why:  # data could leave the PC because of something Jarvis read: ask, whatever the tool's tier
            if risk in ("read", "routine"):
                risk = "consequential"
            assessment = type(assessment)(risk, assessment.summary + "\n\nAsked because: " + why, None)
            state.audit("untrusted_gate", "ask", {"tool": name, "sources": sorted(self.tainted)})
            if self.channel == "unattended":
                return False, _UnattendedTaintDenial(
                    f"blocked: {why} (untrusted content can't send data out unattended)")
        if self.always_confirm:  # whatever the tier; a standing grant does not stand in for this call-by-call tap
            if risk in ("read", "routine"):
                risk = "consequential"
            assessment = type(assessment)(risk, assessment.summary + "\n\nAsked because: this model has "
                                          "read-only access that you approve call by call", None)
        from . import permissions

        grants = self.grants
        if self._live_grants and assessment.grant:  # a standing approval the owner took away stops applying at once
            try:
                grants = grants & set(state.load_settings()["grants"])
            except Exception:  # noqa: BLE001 - unreadable settings: no standing approval (ask instead)
                grants = set()
        # The rules for risk x mode x channel x grants live with the direct-action rules (v2 3.3).
        verdict, why = permissions.tool_decision(risk, channel=self.channel, mode=self.mode, grant=assessment.grant,
                                                 grants=grants, can_confirm=self.confirmer is not None)
        if verdict != "confirm":
            return verdict == "allow", why
        if state.paused():
            return False, f"{ASSISTANT_NAME} is paused by emergency stop"
        if not self.confirmer(assessment.summary):
            return False, "you declined the confirmation"
        if state.paused():
            return False, f"{ASSISTANT_NAME} is paused by emergency stop"
        if state.turn_cancelled():
            return False, "you stopped this request"
        return True, "confirmed by you"

    def note_result(self, name, content, ok=True):
        """A tool finished: remember if it brought untrusted content into this request. A failed call's message was
        written by Jarvis (rate limit, not found), not by an outside source, so it doesn't count."""
        from . import taint

        if taint.is_untrusted(name) and content and ok:
            self.tainted.add(name)
            self.seen_urls |= taint.urls_in(content)

    def before_tool_call(self, name, args):
        state.bind_request(self.cancel)  # this thread works for the broker's request (it may be a worker thread)
        allowed, reason = self.decide(name, args)
        if isinstance(reason, _UnattendedTaintDenial):
            audit_reason = "untrusted_content_unattended"
            logged_args = {"url": _audit_host(args["url"])} if "url" in args else {}
        else:
            audit_reason = reason
            logged_args = audit_args(name, args)
        state.audit("approval", "allowed" if allowed else "denied",
                    {"tool": name, "args": logged_args, "reason": audit_reason, "channel": self.channel,
                     "mode": self.mode})
        if allowed:
            with self._lock:
                self._approved.append((name, json.dumps(args, sort_keys=True)))
        else:
            self.last_denial = reason
        self.emit("allowed" if allowed else "denied", name, reason)
        return allowed

    def emit(self, event, name, details=""):
        if self.observer is not None:
            try:
                self.observer(event, name, details)
            except Exception:  # noqa: BLE001 - a broken viewer must never affect execution
                pass

    def consume_approval(self, name, args):
        key = (name, json.dumps(args, sort_keys=True))
        with self._lock:
            if key in self._approved:
                self._approved.remove(key)
                return True
        return False
