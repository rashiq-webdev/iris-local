"""Guide mode: Iris shows the user where to look instead of doing it (docs/product/GUIDE_MODE.md).

A small, validated vocabulary of overlay events - point, circle, arrow, highlight, clear - that the desktop app's
transparent overlay window draws. Nothing here clicks, types or reads the screen's text; events are drawings only.

Rules this module keeps:
  * Every event is validated: known verb, integer coordinates inside the virtual screen, short one-line labels, at
    most MAX_SHAPES shapes on screen at once (the oldest scroll off), a shape lives at most MAX_TTL seconds.
  * Nothing is drawn over a password box (UI Automation IsPassword), and a label that asks for a password, PIN,
    one-time code or card number is refused.
  * The store is in memory, bounded, and read by the desktop app through a signed-in route with a cursor
    (jarvis_server/guide.py). Nothing is persisted: a restart clears the overlay.
  * Guide mode (setting `guide_mode`): the broker then refuses every tool that acts; only the guide tools and
    read-only tools run (jarvis_core/broker.py).
"""
import re
import threading
import time

from . import state
from .tooling import Assessment, ToolDef

VERBS = ("point", "circle", "arrow", "highlight", "clear")
MAX_SHAPES = 12
MAX_LABEL = 60
MAX_TTL, DEFAULT_TTL = 120.0, 20.0
MAX_RADIUS, MAX_SIDE = 2000, 8000
MAX_EVENTS = 200
GUIDE_TOOL_NAMES = ("guide_point", "guide_circle", "guide_arrow", "guide_highlight", "guide_clear")
COMPANION_STATES = ("idle", "listening", "working", "done")
MIC_STATES = ("off", "listening", "transcribing", "done")  # hold-to-talk (jarvis_core/ptt_wiring.py); "listening" = mic open

# A label must not ask the person to type a secret into whatever the arrow points at.
_SECRET_ASK = re.compile(
    r"\b(pass\s?words?|passcode|pass\s?phrase|pin(?:\s+(?:code|number))?|otp|one[- ]time\s+(?:code|pass\w*)|"
    r"2fa\s+code|verification\s+code|security\s+code|cvv|cvc|card\s+number|seed\s+phrase|secret\s+key|"
    r"api\s+key|private\s+key)\b", re.I)


class GuideError(ValueError):
    """The event is not allowed; the message says why in plain words."""


def virtual_screen():
    """(left, top, right, bottom) of all monitors together. Falls back to a generous box where it can't be asked."""
    try:
        import ctypes

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        left, top = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
        width, height = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
        if width > 0 and height > 0:
            return left, top, left + width, top + height
    except Exception:  # noqa: BLE001 - not Windows or no display
        pass
    return -16384, -16384, 16384, 16384


def password_at(x, y):
    """True when a password box is under this screen point. Unknown (no UI Automation, nothing there) is False."""
    try:
        from pywinauto import Desktop

        element = Desktop(backend="uia").from_point(int(x), int(y))
        return bool(element.element_info.element.CurrentIsPassword)
    except Exception:  # noqa: BLE001 - no UI Automation provider: an ordinary control
        return False


def element_box(number):
    """(left, top, right, bottom, is_password) of control #number from the last screen_elements, or LookupError."""
    from . import tools_desktop

    element, _row = tools_desktop._seen(number)
    box = element.rectangle()
    return box.left, box.top, box.right, box.bottom, tools_desktop._is_password(element)


def _int(data, name, low, high):
    value = data.get(name)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        raise GuideError(f"{name} must be a number")
    value = int(round(value))
    if not low <= value <= high:
        raise GuideError(f"{name} {value} is outside the screen ({low} to {high})")
    return value


def clean_label(label):
    if label in (None, ""):
        return ""
    if not isinstance(label, str):
        raise GuideError("label must be text")
    text = " ".join("".join(ch if ord(ch) >= 32 and ch not in "‪‫‬‭‮⁦⁧⁨⁩"
                            else " " for ch in label).split())
    if len(text) > MAX_LABEL:
        raise GuideError(f"label is longer than {MAX_LABEL} characters")
    if _SECRET_ASK.search(text):
        raise GuideError("a label may not ask for a password, PIN or code")
    return text


def _ttl(data):
    if data.get("ttl") in (None, ""):
        return DEFAULT_TTL
    ttl = data["ttl"]
    if isinstance(ttl, bool) or not isinstance(ttl, (int, float)) or not 0.5 <= ttl <= MAX_TTL:
        raise GuideError(f"ttl must be between 0.5 and {MAX_TTL:g} seconds")
    return float(ttl)


def validate(data, *, screen=None, probe=None, resolve=None):
    """The checked event for `data` ({"verb": ..., ...}) or GuideError. `screen` is (l, t, r, b); `probe(x, y)` says
    whether a password box is there; `resolve(n)` gives a control's box for `point #n`."""
    if not isinstance(data, dict):
        raise GuideError("a guide event is an object")
    verb = data.get("verb")
    if verb not in VERBS:
        raise GuideError("verb must be one of " + ", ".join(VERBS))
    if verb == "clear":
        return {"verb": "clear"}
    left, top, right, bottom = screen or virtual_screen()
    probe = probe or password_at
    event = {"verb": verb, "label": clean_label(data.get("label")), "ttl": _ttl(data)}
    points = []
    if verb == "point":
        if "element" in data and data["element"] not in (None, ""):
            number = data["element"]
            if isinstance(number, bool) or not isinstance(number, int) or number < 1:
                raise GuideError("element must be a control number from screen_elements")
            try:
                l, t, r, b, is_password = (resolve or element_box)(number)
            except LookupError as error:
                raise GuideError(str(error)) from None
            if is_password:
                raise GuideError("that is a password box; Iris does not point at those")
            event.update(x=int((l + r) / 2), y=int((t + b) / 2), element=number)
            points.append((event["x"], event["y"]))
            event["x"] = max(left, min(right, event["x"]))
            event["y"] = max(top, min(bottom, event["y"]))
        else:
            event.update(x=_int(data, "x", left, right), y=_int(data, "y", top, bottom))
            points.append((event["x"], event["y"]))
    elif verb == "circle":
        event.update(x=_int(data, "x", left, right), y=_int(data, "y", top, bottom),
                     r=_int(data, "r", 4, MAX_RADIUS))
        points.append((event["x"], event["y"]))
    elif verb == "arrow":
        event.update(x1=_int(data, "x1", left, right), y1=_int(data, "y1", top, bottom),
                     x2=_int(data, "x2", left, right), y2=_int(data, "y2", top, bottom))
        if (event["x1"], event["y1"]) == (event["x2"], event["y2"]):
            raise GuideError("an arrow needs two different points")
        points += [(event["x1"], event["y1"]), (event["x2"], event["y2"])]
    else:  # highlight
        event.update(x=_int(data, "x", left, right), y=_int(data, "y", top, bottom),
                     w=_int(data, "w", 4, MAX_SIDE), h=_int(data, "h", 4, MAX_SIDE))
        if event["x"] + event["w"] > right or event["y"] + event["h"] > bottom:
            raise GuideError("the highlight reaches past the edge of the screen")
        points += [(event["x"], event["y"]), (event["x"] + event["w"] - 1, event["y"] + event["h"] - 1),
                   (event["x"] + event["w"] // 2, event["y"] + event["h"] // 2)]
    for px, py in points:
        if probe(px, py):
            raise GuideError("there is a password box there; Iris does not draw over those")
    return event


class Store:
    """Bounded in-memory feed of guide events with a cursor, plus the companion dot's state."""

    def __init__(self):
        self._lock = threading.Lock()
        self._events = []
        self._seq = 0
        self._state = "idle"
        self._mic = "off"

    def publish(self, event, now=None):
        now = time.time() if now is None else now
        with self._lock:
            self._seq += 1
            row = {**event, "seq": self._seq, "at": now}
            if event["verb"] == "clear":
                self._events.clear()
            self._events.append(row)
            shapes = [e for e in self._events if e["verb"] != "clear" and e["at"] + e["ttl"] > now]
            keep = shapes[-MAX_SHAPES:]
            clear = [e for e in self._events if e["verb"] == "clear"][-1:]
            self._events = (clear + keep)[-MAX_EVENTS:]
            return row

    def set_state(self, value):
        if value not in COMPANION_STATES:
            raise GuideError("state must be one of " + ", ".join(COMPANION_STATES))
        with self._lock:
            self._state = value
            self._seq += 1
            return self._seq

    def set_mic(self, value):
        """The hold-to-talk microphone indicator: off / listening (device open) / transcribing / done. State only."""
        if value not in MIC_STATES:
            raise GuideError("mic must be one of " + ", ".join(MIC_STATES))
        with self._lock:
            self._mic = value
            self._seq += 1
            return self._seq

    def mic_in_use(self):
        """True only while the microphone is open for a hold-to-talk press (what a privacy indicator should read)."""
        with self._lock:
            return self._mic == "listening"

    def feed(self, since=0, now=None):
        now = time.time() if now is None else now
        with self._lock:
            live = [e for e in self._events if e["verb"] == "clear" or e["at"] + e["ttl"] > now]
            return {"cursor": self._seq, "state": self._state, "mic": self._mic, "now": now,
                    "events": [e for e in live if e["seq"] > since]}

    def reset(self):
        with self._lock:
            self._events.clear()
            self._state = "idle"
            self._mic = "off"
            self._seq += 1


STORE = Store()


def enabled():
    return bool(state.load_settings().get("guide_mode"))


def overlay_enabled():
    return bool(state.load_settings().get("overlay_companion"))


def emit(data, *, store=None, **hooks):
    """Validate and publish one event; returns the stored row. Refusals are audited, never silently dropped."""
    try:
        event = validate(data, **hooks)
    except GuideError as error:
        state.audit("guide", "refused", {"verb": str(data.get("verb"))[:20] if isinstance(data, dict) else "?",
                                         "reason": str(error)})
        raise
    return (store or STORE).publish(event)


def _tool(verb, description, properties, required):
    def handler(**args):
        row = emit({"verb": verb, **args})
        return {"ok": True, "shown": verb, "seq": row["seq"]}

    handler.__name__ = f"guide_{verb}"
    return ToolDef(f"guide_{verb}", description, handler, properties, required,
                   lambda args: Assessment("read", f"Show a {verb} on screen"), ("guide",))


_NUM = {"type": "integer"}
_LABEL = {"type": "string", "maxLength": MAX_LABEL}
_TTL = {"type": "number", "minimum": 0.5, "maximum": MAX_TTL}
TOOLS = [
    _tool("point", "Point at a spot on the screen (x, y in screen pixels) or at a control by its screen_elements "
          "number (element), with a short label. Draws only; it never clicks.",
          {"x": _NUM, "y": _NUM, "element": {"type": "integer", "minimum": 1}, "label": _LABEL, "ttl": _TTL}, ()),
    _tool("circle", "Draw a ring around a spot on the screen, with an optional short label.",
          {"x": _NUM, "y": _NUM, "r": {"type": "integer", "minimum": 4, "maximum": MAX_RADIUS}, "label": _LABEL,
           "ttl": _TTL}, ("x", "y", "r")),
    _tool("arrow", "Draw an arrow from one screen point to another, with an optional short label.",
          {"x1": _NUM, "y1": _NUM, "x2": _NUM, "y2": _NUM, "label": _LABEL, "ttl": _TTL},
          ("x1", "y1", "x2", "y2")),
    _tool("highlight", "Highlight a rectangle on the screen (x, y = top-left corner, w, h = size).",
          {"x": _NUM, "y": _NUM, "w": {"type": "integer", "minimum": 4, "maximum": MAX_SIDE},
           "h": {"type": "integer", "minimum": 4, "maximum": MAX_SIDE}, "label": _LABEL, "ttl": _TTL},
          ("x", "y", "w", "h")),
    ToolDef("guide_clear", "Remove everything Iris drew on the screen.", lambda: (
        emit({"verb": "clear"}) and {"ok": True}), {}, (), "read", ("guide",)),
]


def guide_refusal(name, risk):
    """The reason guide mode refuses this tool call, or None when it may run (a guide tool or a read-only tool)."""
    if name in GUIDE_TOOL_NAMES or risk == "read":
        return None
    return "guide mode is on: Iris only shows you where to look and doesn't act. Turn guide mode off to let it do this"
