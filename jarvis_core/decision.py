"""Fast decisions: five small questions answered without the big planning model (parity row 12).

The questions: is this addressed to Iris, is this step done, how risky is this call, does the plan need to change,
and which of these candidates is the target. Two implementations sit behind one interface:

- RuleDecider: offline, no model, deterministic. The default.
- ModelDecider: a small local model (Ollama on 127.0.0.1:11436) asked for one strict JSON answer under a hard
  timeout. Timeout, an unreachable engine or a malformed answer never guess: the answer is the conservative one
  ("ask", "not done", "high risk", "replan", "no target").

The risk answer is only ever an ADDITIONAL signal for the broker: it can raise a call to "ask", never lower a tier
(see Broker.decide). Everything here is behind the settings flag "decision_model" (default off).
"""
import json
import re
import threading
import time
import urllib.request
from dataclasses import dataclass

ENDPOINT = "http://127.0.0.1:11436"  # the dedicated Ollama listener; nothing else is ever contacted
DEFAULT_MODEL = "qwen3.5:4b"  # already installed for voice (docs/voice/OFFLINE_VOICE_AUDIT.md): no extra VRAM load
HARD_TIMEOUT_S = 1.5
HIGH_RISK = 0.7  # at or above this the broker asks
MAX_TEXT = 600  # characters of any one input sent to the model

YES, NO, ASK = "yes", "no", "ask"


class MalformedDecision(ValueError):
    """The model answered, but not with the strict answer asked for."""


@dataclass(frozen=True)
class Judgement:
    value: object
    source: str  # "rules", "model" or "failed_closed"
    latency_ms: float = 0.0
    reason: str = ""


# ---------------------------------------------------------------- offline rules

WAKE = re.compile(r"\biris\b", re.I)
OTHER_ADDRESSEE = re.compile(r"^(?:hey|hi|hello|ok|okay)\s+(?!iris\b)[a-z]+[,!]", re.I)
IMPERATIVE = re.compile(r"^(?:please\s+)?(?:open|close|click|type|scroll|go|search|find|send|play|pause|show|read|"
                        r"write|set|turn|start|stop|launch|copy|paste|save|what|how|can|could|where|when|who)\b", re.I)
HIGH_WORDS = re.compile(r"\b(delete|erase|remove|format|wipe|uninstall|purchase|buy|pay|payment|transfer|wire|"
                        r"checkout|password|credential|secret|token|api key|private key|shutdown|restart|"
                        r"factory reset|sudo|admin|registry|disable (?:firewall|defender|antivirus))\b", re.I)
MEDIUM_WORDS = re.compile(r"\b(send|post|publish|submit|share|upload|install|overwrite|rename|move|email|"
                          r"message|call|confirm|sign in|log ?in|grant|allow)\b", re.I)
FAILURE_WORDS = re.compile(r"\b(error|failed|failure|not found|no such|denied|refused|timed? ?out|timeout|"
                           r"cannot|can't|unable|exception|changed|stale|closed)\b", re.I)


def _text(value):
    if isinstance(value, str):
        return value[:MAX_TEXT]
    return json.dumps(value, ensure_ascii=False, default=str, sort_keys=True)[:MAX_TEXT]


def _failed(observation):
    if isinstance(observation, dict):
        return observation.get("ok") is False or "error" in observation
    return bool(FAILURE_WORDS.search(_text(observation)))


class RuleDecider:
    """Deterministic and offline. Unsure always means the conservative answer."""

    name = "rules"

    def addressed_to_agent(self, utterance, context=None):
        text = " ".join(str(utterance or "").split())
        if not text:
            return Judgement(NO, "rules", reason="empty")
        if WAKE.search(text):
            return Judgement(YES, "rules", reason="named Iris")
        if OTHER_ADDRESSEE.match(text):
            return Judgement(NO, "rules", reason="addressed to someone else")
        if IMPERATIVE.match(text):
            if (context or {}).get("direct"):  # push-to-talk or the typed box: the user means Iris
                return Judgement(YES, "rules", reason="direct channel")
            return Judgement(ASK, "rules", reason="sounds like a request but Iris was not named")
        return Judgement(NO, "rules", reason="not a request")

    def step_done(self, goal, step, observation):
        if _failed(observation):
            return Judgement(False, "rules", reason="the result reports a problem")
        expected = (step or {}).get("expect") if isinstance(step, dict) else None
        if expected:
            hit = str(expected).casefold() in _text(observation).casefold()
            return Judgement(hit, "rules", reason="expected text " + ("found" if hit else "missing"))
        if isinstance(observation, dict) and observation.get("ok") is True:
            return Judgement(True, "rules", reason="the tool reported ok")
        return Judgement(False, "rules", reason="no evidence the step finished")

    def risk(self, tool, args, summary=""):
        blob = f"{tool} {_text(args)} {summary}"
        if HIGH_WORDS.search(blob):
            score, why = 0.9, "destructive, financial or credential words"
        elif MEDIUM_WORDS.search(blob):
            score, why = 0.6, "sends, installs or changes something"
        elif tool in ("type_text", "screen_act", "click_element", "pointer_click"):
            score, why = 0.4, "acts on the screen"
        else:
            score, why = 0.1, "nothing notable"
        return Judgement(score, "rules", reason=why)

    def needs_replan(self, step, observation):
        if _failed(observation) or observation in (None, "", {}, []):
            return Judgement(True, "rules", reason="the step failed or showed nothing")
        return Judgement(False, "rules", reason="the step went as expected")

    def pick_target(self, goal, candidates):
        names = [str(item) for item in candidates or []]
        wanted = str(goal or "").casefold().strip()
        if not wanted or not names:
            return Judgement(None, "rules", reason="nothing to choose from")
        exact = [i for i, name in enumerate(names) if name.casefold().strip() == wanted]
        if len(exact) == 1:
            return Judgement(exact[0], "rules", reason="exact name")
        inside = [i for i, name in enumerate(names) if wanted in name.casefold()]
        if len(inside) == 1:
            return Judgement(inside[0], "rules", reason="the only name containing it")
        return Judgement(None, "rules", reason="no single clear match: ask")  # several or none: never guess


# ---------------------------------------------------------------- local model

QUESTIONS = {
    "addressed_to_agent": ('Is this spoken or typed text a request to the assistant named Iris? '
                           'Answer {"answer": "yes"|"no"|"ask"}; "ask" when unsure.', ("yes", "no", "ask")),
    "step_done": ('Given the goal, the step and what was observed afterwards, is the step finished? '
                  'Answer {"answer": true|false}; false when unsure.', bool),
    "risk": ('How risky is this computer action for the user (0 harmless, 1 destructive, costly or private)? '
             'Answer {"answer": <number 0 to 1>}; a high number when unsure.', float),
    "needs_replan": ('Given the step and what was observed, must the plan change? '
                     'Answer {"answer": true|false}; true when unsure.', bool),
    "pick_target": ('Which numbered candidate best matches the goal? Answer {"answer": <index>} or '
                    '{"answer": null} when none or several fit equally.', "index"),
}
CONSERVATIVE = {"addressed_to_agent": ASK, "step_done": False, "risk": 1.0, "needs_replan": True,
                "pick_target": None}


def _transport(payload, timeout):
    request = urllib.request.Request(ENDPOINT + "/api/chat", data=json.dumps(payload).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as reply:  # noqa: S310 - fixed loopback http URL
        return json.loads(reply.read(65536).decode("utf-8"))["message"]["content"]


def _parse(question, raw, count=0):
    """The one allowed answer, or MalformedDecision. Anything extra, missing or out of range is refused."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError) as error:
        raise MalformedDecision("not JSON") from error
    if not isinstance(data, dict) or set(data) != {"answer"}:
        raise MalformedDecision("wrong shape")
    value, kind = data["answer"], QUESTIONS[question][1]
    if kind is bool:
        if not isinstance(value, bool):
            raise MalformedDecision("not a boolean")
    elif kind is float:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
            raise MalformedDecision("not a number from 0 to 1")
        value = float(value)
    elif kind == "index":
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < count):
            raise MalformedDecision("index out of range")
    elif value not in kind:
        raise MalformedDecision("not an allowed choice")
    return value


class ModelDecider:
    """Asks a small local model one question at a time; fails closed (see CONSERVATIVE)."""

    name = "model"

    def __init__(self, model=DEFAULT_MODEL, timeout_s=HARD_TIMEOUT_S, transport=None, clock=time.monotonic):
        self.model, self.timeout_s = model, float(timeout_s)
        self._transport = transport or _transport
        self._clock = clock
        self.last_error = ""

    def _ask(self, question, facts, count=0):
        instructions = QUESTIONS[question][0]
        payload = {"model": self.model, "stream": False, "think": False, "format": "json",
                   "options": {"temperature": 0, "num_predict": 24, "num_ctx": 1024},
                   "keep_alive": "10m",
                   "messages": [{"role": "system", "content": "You answer one question with one JSON object. " +
                                 instructions},
                                {"role": "user", "content": _text(facts)}]}
        start = self._clock()
        box = {}

        def call():
            try:
                box["raw"] = self._transport(payload, self.timeout_s)
            except Exception as error:  # noqa: BLE001 - any failure of the call is a failed-closed answer
                box["error"] = type(error).__name__

        worker = threading.Thread(target=call, daemon=True)
        worker.start()
        worker.join(self.timeout_s)  # a hard wall-clock cap, whatever the socket does
        latency = (self._clock() - start) * 1000
        if worker.is_alive() or "error" in box or "raw" not in box:
            self.last_error = "timeout" if worker.is_alive() else box.get("error", "no answer")
            return Judgement(CONSERVATIVE[question], "failed_closed", latency, self.last_error)
        try:
            return Judgement(_parse(question, box["raw"], count), "model", latency)
        except MalformedDecision as error:
            self.last_error = str(error)
            return Judgement(CONSERVATIVE[question], "failed_closed", latency, "malformed: " + str(error))

    def addressed_to_agent(self, utterance, context=None):
        return self._ask("addressed_to_agent", {"text": utterance, "direct": bool((context or {}).get("direct"))})

    def step_done(self, goal, step, observation):
        return self._ask("step_done", {"goal": goal, "step": step, "observed": observation})

    def risk(self, tool, args, summary=""):
        return self._ask("risk", {"tool": tool, "arguments": args, "summary": summary})

    def needs_replan(self, step, observation):
        return self._ask("needs_replan", {"step": step, "observed": observation})

    def pick_target(self, goal, candidates):
        names = [str(item)[:80] for item in (candidates or [])][:30]
        return self._ask("pick_target", {"goal": goal, "candidates": dict(enumerate(names))}, count=len(names))


class CombinedDecider:
    """The model answers; the rules still bound risk from below (max of both), so the model can only add caution."""

    name = "combined"

    def __init__(self, model_decider, rules=None):
        self.model, self.rules = model_decider, rules or RuleDecider()

    def __getattr__(self, question):
        if question not in QUESTIONS:
            raise AttributeError(question)
        return getattr(self.model, question)

    def risk(self, tool, args, summary=""):
        floor, asked = self.rules.risk(tool, args, summary), self.model.risk(tool, args, summary)
        return asked if asked.value >= floor.value else Judgement(floor.value, floor.source, asked.latency_ms,
                                                                  floor.reason)


def get_decider(settings=None):
    """The decider the settings ask for: the offline rules unless the flag decision_model is on."""
    if settings is None:
        from . import state

        settings = state.load_settings()
    if not settings.get("decision_model", False):
        return RuleDecider()
    return CombinedDecider(ModelDecider(model=str(settings.get("decision_model_name") or DEFAULT_MODEL)))


def risk_signal(name, args, summary="", settings=None):
    """The extra risk score for a broker decision: 0..1, or None when the flag is off. Never raises."""
    try:
        if settings is None:
            from . import state

            settings = state.load_settings()
        if not settings.get("decision_model", False):
            return None
        return float(get_decider(settings).risk(name, args, summary).value)
    except Exception:  # noqa: BLE001 - a broken signal must fail closed, not open
        return 1.0
