"""Central permission broker enforced outside the language model.

Every model tool call passes through Broker.before_tool_call (OpenJarvis's
governance hook) before the executor runs it. The broker validates the actual
arguments, applies the current mode and the risk tier the tool computes from
those arguments, and asks a trusted confirmer when required. The model never
sees or controls the confirmer, and no tool can change mode, roots or grants.
"""
import ctypes
import json
import re
import sys
import threading

from . import state
from .tooling import validate
from .branding import ASSISTANT_NAME

# phone: requests from the PIN-protected call page. Approval needs a tap on that page showing the exact action;
# the spoken words themselves never approve anything.
# mcp: Claude Code / Codex through Iris's MCP server (mcp_server.py). It has no confirmer: whatever needs approval is refused.
CHANNELS = ("terminal", "dashboard", "json", "voice", "unattended", "phone", "mcp")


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


DRY_RUN_PREFIX = "Dry run, nothing was done: "


def dry_run_summary(trace):
    """The answer for a dry run whose model gave none: the steps the broker recorded, in order, as "would ..." lines.
    Empty when nothing was recorded (the caller keeps whatever the model said)."""
    steps = []
    for item in trace or ():
        text = str(item.get("content", "")) if isinstance(item, dict) else ""
        if text.startswith(DRY_RUN_PREFIX):
            steps.append(text[len(DRY_RUN_PREFIX):].strip())
    if not steps:
        return ""
    if len(steps) == 1:
        return f"{DRY_RUN_PREFIX}{steps[0]}"
    return DRY_RUN_PREFIX.rstrip(" :,") + ". In order, I would:\n" + "\n".join(f"{n}. {text}" for n, text in enumerate(steps, 1))


def split_dry_run(prompt):
    """("the request without the words", True) when the user asked for a dry run: "dry run: close the tab",
    "dry-run mode, open Spotify". Otherwise (prompt, False)."""
    found = re.match(r"^\s*(?:(?:hey )?iris[,.!]?\s+)?dry[- ]?run(?: mode)?\s*[:,\-]?\s*(\S.*)$", prompt or "",
                     re.I | re.S)
    return (found.group(1).strip(), True) if found else (prompt, False)


class Broker:
    def __init__(self, tools, channel, *, confirmer=None, mode=None, cancel=None, grants=None, dry_run=None, guide=None):
        if channel not in CHANNELS:
            raise ValueError("Unknown entry point")
        self.tools = {tool.name: tool for tool in tools}
        self.channel = channel
        self._fully_specified = bool(mode and grants is not None)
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
        # Acting mode (jarvis_core/act_modes.py): drive | background | guide | dry_run, one setting `act_mode`, with the older
        # `dry_run` and `guide_mode` settings still honoured (the strictest wins).
        #   Dry run: every check runs as usual, but no tool that does something is executed, and nobody is asked; the
        #   model (and the user) get "would do X". Read-only tools still run so a plan can use the real screen.
        #   Guide: only guide events and read-only tools run; every tool that acts is refused (jarvis_core/guide.py).
        # A fully specified broker (the AI Security Lab) reads no real settings and always acts as Drive.
        self._fixed = bool(mode and grants is not None)
        self._dry_arg = False if (dry_run is None and self._fixed) else dry_run
        self._guide_arg = False if (guide is None and self._fixed) else guide
        self._grants_arg = grants
        self.act_mode, self.act_note = self._resolve_act()
        self._start_act_mode = self.act_mode
        self.dry_run = self.act_mode == "dry_run"
        self.guide = self.act_mode == "guide"
        self._dry_plans = {}
        self.last_denial = ""
        self.always_confirm = False  # a read-only-granted model: the owner approves every call, whatever its tier
        self.observer = None  # optional callable(event, tool_name, details) for live activity views
        self._approved = []
        self._lock = threading.Lock()
        self.cancel = cancel  # this request's state.CancelToken (Stop ends only this request)
        self.request_text = ""  # the user's own words for this request (destinations they gave are allowed)
        self.tainted = set()  # untrusted tools whose output this request has read (v2 2.10, see taint.py)
        self.seen_urls = set()  # links exactly as they appeared in that output
        self.outside = ""  # the outside text itself (bounded): was this action asked for by the owner or by that text?

    def _resolve_act(self):
        """(mode, note) in force now. Drive's one-time consent is read live, so a revoke reaches a running request."""
        from . import act_modes

        if self._fixed:
            return act_modes.strictest("guide" if self._guide_arg else "drive", "dry_run" if self._dry_arg else "drive"), ""
        try:
            return act_modes.resolve(state.load_settings(), guide=self._guide_arg, dry=self._dry_arg,
                                     grants=self.grants if self._grants_arg is not None else None)
        except Exception:  # noqa: BLE001 - unreadable settings: the careful mode
            return "background", "settings could not be read"

    def decide(self, name, args):
        """Return (allowed, reason). Runs confirmation when needed."""
        tool = self.tools.get(name)
        if tool is None:
            return False, "unknown tool"
        from . import macos_support

        if refused := macos_support.refusal(name):
            return False, refused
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
        must_ask = False  # the Broker itself raised this to an approval: always the modal box, never a pill
        from . import act_modes

        live, self.act_note = self._resolve_act()  # tighten live; never loosen a request that already started
        self.act_mode = act_modes.strictest(self._start_act_mode, live)
        self.dry_run, self.guide = self.act_mode == "dry_run", self.act_mode == "guide"
        refusal = act_modes.policy(self.act_mode, name, args, risk)
        if refusal:
            return False, refusal
        from . import action_gate, taint

        why = taint.needs_approval(name, args, self.request_text, self.tainted, self.seen_urls)
        if not why and risk != "read" and self.outside:  # an action the owner's own words did not ask for
            unasked, reason = action_gate.check(name, {**args, **(assessment.acts_on or {})}, self.request_text, self.outside)
            if unasked:
                why = f"after reading outside content, {ASSISTANT_NAME} wants to do something you did not ask for: {reason}"
        if why:  # data could leave the PC because of something Jarvis read: ask, whatever the tool's tier
            must_ask = True
            if risk in ("read", "routine"):
                risk = "consequential"
            assessment = type(assessment)(risk, assessment.summary + "\n\nAsked because: " + why, None)
            state.audit("untrusted_gate", "ask", {"tool": name, "sources": sorted(self.tainted)})
            if self.channel == "unattended":
                return False, _UnattendedTaintDenial(
                    f"blocked: {why} (outside content can't cause actions unattended)")
        if self.always_confirm:  # whatever the tier; a standing grant does not stand in for this call-by-call tap
            must_ask = True
            if risk in ("read", "routine"):
                risk = "consequential"
            assessment = type(assessment)(risk, assessment.summary + "\n\nAsked because: this model has "
                                          "read-only access that you approve call by call", None)
        if risk in ("routine", "consequential") and not self._fully_specified:
            # Fast decision model (flag decision_model, off by default): an ADDITIONAL signal. It can only raise the
            # call to "ask" (and a standing grant does not stand in for it); it never lowers a tier.
            from . import decision

            signal = decision.risk_signal(name, args, assessment.summary)
            if signal is not None and signal >= decision.HIGH_RISK:
                must_ask = True
                risk = "consequential"
                assessment = type(assessment)(risk, assessment.summary + "\n\nAsked because: the risk check rated "
                                              "this action high", None)
        self.last_risk = risk  # for the action timeline (tier only)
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
        if self.dry_run and verdict != "deny":
            self._plan(name, args, risk, assessment.summary, asks=verdict == "confirm")
            return True, "dry run: would ask you first" if verdict == "confirm" else "dry run"
        if verdict != "confirm":
            return verdict == "allow", why
        if state.paused():
            return False, f"{ASSISTANT_NAME} is paused by emergency stop"
        if not self._confirmed(assessment.summary, risk, must_ask):
            return False, "you declined the confirmation"
        if state.paused():
            return False, f"{ASSISTANT_NAME} is paused by emergency stop"
        if state.turn_cancelled():
            return False, "you stopped this request"
        return True, "confirmed by you"

    def _confirmed(self, summary, risk, must_ask):
        """The owner's answer. With the setting `confirm_pill` on and the request typed in the desktop app on this PC, a
        routine or consequential approval is a non-modal pill (jarvis_core/confirm_pill.py); anything else, and any
        case where no pill window is watching, uses this broker's own confirmer exactly as before."""
        if not self._fully_specified:
            try:
                from . import confirm_pill

                if confirm_pill.eligible(self.channel, risk, must_ask=must_ask, token=self.cancel or state.current_request()):
                    answer = confirm_pill.ask(summary, risk)
                    if answer is not None:
                        return answer
            except Exception:  # noqa: BLE001 - a broken pill never replaces the modal question
                pass
        return self.confirmer(summary)

    def _plan(self, name, args, risk, summary, asks):
        with self._lock:
            self._dry_plans[(name, json.dumps(args, sort_keys=True))] = (risk, summary, asks)

    def dry_run_text(self, name, args):
        """What a dry run says instead of running this approved call, or None when it should really run (the call is
        read-only, or this is not a dry run)."""
        if not self.dry_run:
            return None
        with self._lock:
            risk, summary, asks = self._dry_plans.pop((name, json.dumps(args, sort_keys=True)), ("read", "", False))
        if risk == "read":
            return None
        state.audit("dry_run", "would_do", {"tool": name, "args": audit_args(name, args), "risk": risk,
                                            "would_ask": asks, "channel": self.channel})
        return f"{DRY_RUN_PREFIX}would {summary[:1].lower() + summary[1:]}" + (
            " (you would be asked first)" if asks else "")

    def note_result(self, name, content, ok=True):
        """A tool finished: remember if it brought untrusted content into this request. A failed call's message was
        written by Jarvis (rate limit, not found), not by an outside source, so it doesn't count."""
        from . import action_gate, taint

        if content and action_gate.is_source(name):      # also a failing command's output: a script can print anything
            self.outside = action_gate.remember(self.outside, action_gate.LISTED if name in action_gate.LISTINGS else content)
        if taint.is_untrusted(name) and content and ok:
            self.tainted.add(name)
            self.seen_urls |= taint.urls_in(content)

    def before_tool_call(self, name, args):
        state.bind_request(self.cancel)  # this thread works for the broker's request (it may be a worker thread)
        from . import timeline

        timeline.begin_stage("tool_dispatch")
        self.last_risk = "unknown"
        try:
            allowed, reason = self.decide(name, args)
        finally:
            timeline.end_stage("tool_dispatch", tool=name, risk=getattr(self, "last_risk", "unknown"))
        if isinstance(reason, _UnattendedTaintDenial):
            audit_reason = "untrusted_content_unattended"
            logged_args = {"url": _audit_host(args["url"])} if "url" in args else {}
        else:
            audit_reason = reason
            logged_args = audit_args(name, args)
        state.audit("approval", "allowed" if allowed else "denied",
                    {"tool": name, "args": logged_args, "reason": audit_reason, "channel": self.channel,
                     "mode": self.mode, "act_mode": self.act_mode})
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
