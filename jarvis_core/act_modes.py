"""The four acting modes in one place: Drive, Background, Guide and Dry run (docs/product/ACT_MODES.md).

  drive       the real mouse and keyboard (today's behaviour, the default). Needs the standing grant `drive_mode` once
              the install has been migrated (see migrate()).
  background  acts through UI Automation patterns (Invoke, Value, Toggle, SelectionItem, ExpandCollapse) without moving
              the pointer or taking focus. A control with no pattern is NOT clicked with the pointer: the call is
              refused with "needs Drive mode".
  guide       shows where to look and never acts (jarvis_core/guide.py).
  dry_run     plans and checks, does nothing (jarvis_core/broker.py).

One setting, `act_mode`. The older settings `dry_run` and `guide_mode` keep working: the strictest of the three wins
(guide > dry_run > background > drive), so turning an old flag on still takes effect whatever `act_mode` says.

The Broker asks this module on every call (policy() and resolve()); tools ask current() at the point where they
would fall back to real pointer input. Nothing here lets a model change the mode: only the signed-in, this-PC-only
settings route writes it.
"""
import contextlib
import threading

from . import state

MODES = ("drive", "background", "guide", "dry_run")
_STRICTNESS = {"drive": 0, "background": 1, "dry_run": 2, "guide": 3}
GRANT = "drive_mode"

TEXT = {
    "drive": "Iris uses your real mouse and keyboard, like a person at the PC. Fastest and works everywhere, but it "
             "takes the pointer and the focus while it works.",
    "background": "Iris acts inside the app through its accessibility controls and leaves your mouse and your "
                  "focus alone, so you can keep working. If a control can't be used that way Iris stops and says so "
                  "instead of grabbing the mouse.",
    "guide": "Iris only shows you where to look (a ring or an arrow) and never clicks or types.",
    "dry_run": "Iris plans and checks everything, then tells you what it would do. Nothing is carried out.",
}

# Tools that move the real pointer or send real keys. screen_act, click_element and type_text have a UI Automation
# pattern path in Background mode; the others have none, so Background refuses them in the broker.
PATTERN_FIRST = ("screen_act", "click_element", "type_text")
REAL_INPUT_ONLY = ("press_shortcut", "scroll_window", "pointer_click", "screen_point_click")
NEEDS_DRIVE_TEXT = "needs Drive mode (it would move the real mouse or take focus): switch the acting mode to Drive in Settings"


def _normalise(value):
    return value if value in MODES else "drive"


def strictest(*modes):
    return max((_normalise(mode) for mode in modes), key=_STRICTNESS.__getitem__)


# ---------------------------------------------------------------- Drive consent ---------------------------------

def consent_required(settings):
    """True once this install was migrated (drive_consent == "required"). An unmigrated store keeps today's behaviour,
    so nothing changes for anyone until migrate() has run."""
    return settings.get("drive_consent") == "required"


def drive_granted(settings):
    return GRANT in (settings.get("grants") or ())


def migrate(existing=None):
    """Run once at server start (voice_call_server.py), idempotent. Writes the marker `drive_consent = "required"`.

    Existing install (it already has stored settings or an audit log): also grants `drive_mode`, so nothing changes for
    the owner; the grant shows under Standing approvals and revoking it takes effect on the very next call.
    New install: marker only, no grant. Drive then behaves like Background until the owner switches the acting mode to
    Drive in Settings and confirms.

    `existing` (True/False) lets an installer say which it is; None guesses from what is on disk. The guess can call a
    fresh install "existing" if the installer already saved settings: the installer should pass existing=False.
    Returns "existing", "new" or "done" (already migrated)."""
    settings = state.load_settings()
    if settings.get("drive_consent"):
        return "done"
    if existing is None:
        from . import storage

        try:
            stored = bool(storage.read_settings())
        except Exception:  # noqa: BLE001 - unreadable store: treat as an existing install (never lock someone out)
            stored = True
        existing = stored or (state.AUDIT.exists() and state.AUDIT.stat().st_size > 0)
    changes = {"drive_consent": "required"}
    if existing:
        changes["grants"] = sorted({*settings.get("grants", []), GRANT})
    state.save_settings(changes)
    state.audit("act_mode", "migrated", {"install": "existing" if existing else "new"})
    return "existing" if existing else "new"


# ---------------------------------------------------------------- resolving the mode ----------------------------

def resolve(settings=None, *, guide=None, dry=None, grants=None):
    """The mode in force right now, plus why Drive was downgraded (or ""): (mode, note).

    `guide` / `dry` override the two legacy settings (an explicit Broker argument); `grants` overrides the stored
    grants (a Broker given its own)."""
    settings = settings if settings is not None else state.load_settings()
    legacy_guide = settings.get("guide_mode") if guide is None else guide
    legacy_dry = settings.get("dry_run") if dry is None else dry
    mode = strictest(settings.get("act_mode", "drive"), "guide" if legacy_guide else "drive",
                     "dry_run" if legacy_dry else "drive")
    if mode == "drive" and consent_required(settings):
        held = set(settings.get("grants") or ()) if grants is None else set(grants)
        if GRANT not in held:
            return "background", "Drive mode needs your one-time OK (Settings, Acting mode); working in Background mode"
    return mode, ""


def needs_real_input(name, args):
    """True for a tool call that would move the real pointer or take focus with no UI Automation pattern path."""
    if name in REAL_INPUT_ONLY:
        return True
    return name == "window_action" and isinstance(args, dict) and args.get("action") in ("focus", "move_resize")


def policy(mode, name, args, risk):
    """The broker's refusal for this call in this mode, or None. Guide's refusal text lives in guide.py."""
    if mode == "guide":
        from . import guide

        return guide.guide_refusal(name, risk)
    if mode == "background" and risk != "read" and needs_real_input(name, args):
        return f"Background mode: {NEEDS_DRIVE_TEXT}"
    return None


def status(settings=None):
    """What the settings screen shows: the chosen mode, the mode actually in force and why they differ."""
    settings = settings if settings is not None else state.load_settings()
    effective, note = resolve(settings)
    return {"act_mode": settings.get("act_mode", "drive"), "effective": effective, "note": note,
            "legacy": {"dry_run": bool(settings.get("dry_run")), "guide_mode": bool(settings.get("guide_mode"))},
            "drive_consent": {"required": consent_required(settings), "granted": drive_granted(settings)},
            "modes": [{"id": mode, "text": TEXT[mode]} for mode in MODES]}


def choose(mode, *, confirmed=False):
    """Set the acting mode (this PC's owner, via the settings route). Keeps the two legacy flags in step so older
    code and the old settings agree. Choosing Drive on a migrated install also records the one-time grant."""
    if mode not in MODES:
        raise ValueError("act_mode must be one of " + ", ".join(MODES))
    settings = state.load_settings()
    previous = settings.get("act_mode", "drive")
    changes = {"act_mode": mode, "guide_mode": mode == "guide", "dry_run": mode == "dry_run"}
    if mode == "drive" and consent_required(settings) and not drive_granted(settings):
        if not confirmed:
            raise ValueError("Drive mode needs your OK: it uses the real mouse and keyboard")
        changes["grants"] = sorted({*settings.get("grants", []), GRANT})
    state.save_settings(changes)
    state.audit("act_mode", "changed", {"from": previous, "to": mode})
    return status()


# ---------------------------------------------------------------- mode in scope for a running tool ---------------

_scope = threading.local()


@contextlib.contextmanager
def scope(mode):
    """The mode the broker decided for the tool that runs inside this block (also carried to a session helper)."""
    previous = getattr(_scope, "mode", None)
    _scope.mode = _normalise(mode)
    try:
        yield
    finally:
        _scope.mode = previous


def current():
    """The mode a tool should act in: the broker's decision when running under one, else the live settings."""
    mode = getattr(_scope, "mode", None)
    if mode:
        return mode
    try:
        return resolve()[0]
    except Exception:  # noqa: BLE001 - unreadable settings: the careful mode, never the pointer
        return "background"


def refuse_fallback(what):
    """The result a tool returns when Background mode finds no UI Automation pattern: audited, never a pointer move."""
    state.audit("act_mode", "needs_drive", {"what": what})
    return {"ok": False, "needs_drive": True,
            "error": f"Background mode can't {what} without the real mouse or keyboard: it {NEEDS_DRIVE_TEXT}"}


# ---------------------------------------------------------------- UI Automation patterns (Background) ------------

def _iface(element, name):
    """The element's pattern interface, or None when it has none (pywinauto raises NoPatternInterfaceError)."""
    try:
        return getattr(element, name)
    except Exception:  # noqa: BLE001 - missing pattern, stale element or COM error: no pattern
        return None


def _flag(call):
    try:
        return call()
    except Exception:  # noqa: BLE001
        return None


# Preference order of patterns per control type for a click (the first one the control supports is used).
_CLICK_ORDER = {
    "CheckBox": ("toggle", "invoke", "select"), "RadioButton": ("select", "invoke", "toggle"),
    "TabItem": ("select", "invoke"), "ListItem": ("select", "invoke", "toggle"),
    "TreeItem": ("select", "invoke", "expand"), "ComboBox": ("expand", "invoke", "select"),
    "SplitButton": ("invoke", "expand"), "MenuItem": ("invoke", "expand", "select"),
}
_PATTERN_ATTR = {"invoke": "iface_invoke", "toggle": "iface_toggle", "select": "iface_selection_item",
                 "expand": "iface_expand_collapse"}


def plan_click(element, control_type, enabled=True):
    """Which pattern a plain click would use on this control: "invoke", "toggle", "select" or "expand"; or None."""
    if enabled is False:
        return None
    for method in _CLICK_ORDER.get(control_type, ("invoke", "toggle", "select", "expand")):
        if _iface(element, _PATTERN_ATTR[method]) is not None:
            return method
    return None


def plan_type(element, text, submit=False):
    """("set_value", new_text) for a field that exposes ValuePattern and is not read-only, else (None, reason).

    The text is APPENDED to what is there (typing in Drive mode inserts at the caret; there is no caret here), and the
    result says so."""
    if submit:
        return None, "pressing Enter has no accessibility equivalent"
    value = _iface(element, "iface_value")
    if value is None:
        return None, "this field has no accessibility value pattern"
    if _flag(lambda: value.CurrentIsReadOnly):
        return None, "this field is read-only"
    current_value = _flag(lambda: value.CurrentValue) or ""
    return "set_value", f"{current_value}{text}"


def perform(element, method, new_value=None):
    """Carry out the pattern call chosen by plan_click / plan_type; returns a short description of what happened."""
    if method == "invoke":
        _iface(element, "iface_invoke").Invoke()
    elif method == "toggle":
        _iface(element, "iface_toggle").Toggle()
    elif method == "select":
        _iface(element, "iface_selection_item").Select()
    elif method == "expand":
        pattern = _iface(element, "iface_expand_collapse")
        # ExpandCollapseState: 0 collapsed, 1 expanded
        pattern.Collapse() if _flag(lambda: pattern.CurrentExpandCollapseState) == 1 else pattern.Expand()
    elif method == "set_value":
        _iface(element, "iface_value").SetValue(new_value)
    else:
        raise ValueError(f"Unknown pattern method {method}")
    return method


def verified_value(element, expected):
    """True/False when the field's value can be read back, None when it can't."""
    value = _iface(element, "iface_value")
    if value is None:
        return None
    read = _flag(lambda: value.CurrentValue)
    return None if read is None else read == expected
