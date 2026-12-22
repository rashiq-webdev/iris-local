"""Simple commands without a model (Jarvis 2.0 milestone 5.2).

"Volume up", "pause the music", "lock the PC", "open Spotify", "how much disk space is free": a model took 2-18 s to
choose one obvious tool for these. Here a short list of exact patterns picks the tool and its arguments, and the
call goes through the same broker and tool adapter the model's calls use: approvals, pause, Stop, the audit log and
the untrusted-content gate apply exactly as before. Only whole requests match (a second clause such as "and", "then"
or a comma goes to the model), and when the tool can't do it (no app by that name), the model gets the request.
Turn off with the setting "fast_commands": false.
"""
import json
import re
import time

from .broker import DRY_RUN_PREFIX

# (pattern, tool, arguments from the match, spoken reply from the tool's result)
WORDS = r"(?:please\s+)?(?:can you\s+|could you\s+)?"
CHECK = r"(?:check|show(?: me)?|tell me|what(?:'s| is))? ?(?:the |my )?"
END = r"\s*(?:please)?[.!]?\s*$"
NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
           "ten": 10, "a bit": 2, "a little": 2, "a lot": 8}
# Not app names: these requests are about something else ("open the file ...", "open my email").
NOT_AN_APP = re.compile(r"\b(file|folder|document|page|tab|link|url|email|mail|message|chat|photo|picture|video|"
                        r"song|playlist|report|project|session|settings? for|the|my|this|that|it|them)\b", re.I)
SECOND_CLAUSE = re.compile(r"\b(and|then|also|after that|but)\b|[,;]", re.I)


def _times(text):
    if not text:
        return 1
    text = text.strip().casefold()
    if text.isdigit():
        return max(1, min(20, int(text)))
    return NUMBERS.get(text, 1)


def _gpu_reply(result):
    gpus = result.get("gpus") if isinstance(result, dict) else None
    if not gpus:
        return None
    first = gpus[0]
    return (f"The GPU is at {first.get('temperature_c', '?')} degrees, {first.get('utilization_percent', '?')}% busy, "
            f"using {first.get('vram_used_mib', '?')} of {first.get('vram_total_mib', '?')} MB.")


REPEAT_WINDOW_S = 15.0
_last_scroll = None  # (time, direction, amount): "again" and "a little more" repeat it for a short while
_now = time.monotonic


def _front_window():
    """The window in front (as the id the desktop tools take), or None when there is none or this isn't Windows.
    Instant screen commands act on it; a protected window (a shell, a password prompt) is refused by the tool."""
    try:
        from . import tools_desktop

        found = tools_desktop.active_window()
        return str(found["window_id"]) if "window_id" in found else None
    except (OSError, ImportError, LookupError, KeyError):
        return None


def _scroll_args(direction, amount):
    window = _front_window()
    if window is None:
        return None
    return {"window": window, "direction": direction, "amount": max(1, min(30, int(amount)))}


def _scrolled(result):
    """Spoken reply for a scroll; it also remembers the scroll so "again" can repeat it."""
    global _last_scroll
    if not isinstance(result, dict) or not result.get("ok", True):
        return None
    _last_scroll = (_now(), result.get("scrolled", "down"), int(result.get("amount", 3)))
    return "Scrolled."


def _scroll_rule(match):
    amount = _times(match.group(2)) if match.group(2) else 3
    return _scroll_args(match.group(1).casefold(), amount)


def _repeat_args(match):
    """Repeat the last scroll ("again", "once more", "a little more" = half) if it was a moment ago."""
    if _last_scroll is None or not 0 <= _now() - _last_scroll[0] <= REPEAT_WINDOW_S:
        return None
    half = bool(match.group(1))
    amount = max(1, _last_scroll[2] // 2) if half else _last_scroll[2]
    return _scroll_args(_last_scroll[1], amount)


def _chord(keys):
    """A press_shortcut argument for 'ctrl+t' style text, or None for a key the tool does not allow."""
    from .tools_desktop import HOTKEYS

    keys = re.sub(r"\s+", "", keys.casefold()).replace("control", "ctrl")
    window = _front_window()
    return {"window": window, "keys": keys} if window and keys in HOTKEYS else None


def _fixed(keys):
    return lambda m: (lambda window: {"window": window, "keys": keys} if window else None)(_front_window())


# "type hello world" / 'type "hello, and goodbye"'. Quoted text is typed as given; plain text only when it is short and
# not a task ("type a message to Sam", "type up the report", "type it out" go to the model).
TYPE_QUOTED = re.compile(rf"^{WORDS}type\s+(?:\"([^\"]{{1,200}})\"|\u201c([^\u201d]{{1,200}})\u201d|'([^']{{1,200}})')" + END, re.I)
TYPE_PLAIN = re.compile(rf"^{WORDS}type\s+(.{{1,60}}?){END}", re.I)
TASK_LIKE = re.compile(r"^(?:out|up|in|into|on|a|an|the|my|me|it|this|that|something|anything|them|your|for|to|"
                       r"some|out the|how|what|why)\b|\b(?:for me|into the|in the|on the|to (?:the|my|him|her|them|"
                       r"sam|me|you)|an? (?:e-?mail|message|note|report|letter|reply|document|essay|summary|"
                       r"response)|and (?:send|press|click|open|then))\b", re.I)


def _type_args(text):
    window = _front_window()
    return {"window": window, "text": text} if window and text.strip() else None


def _type_rule(text):
    """Arguments for an instant "type ..." command, or None (not one, or it looks like a task for the model)."""
    quoted = TYPE_QUOTED.match(text)
    if quoted:
        return _type_args(next(group for group in quoted.groups() if group))
    plain = TYPE_PLAIN.match(text)
    if plain and not SECOND_CLAUSE.search(text) and not TASK_LIKE.search(plain.group(1)):
        return _type_args(plain.group(1))
    return None


def _click_args(match_):
    kind = (match_.group(1) or "").casefold()
    return {"action": {"double": "double", "right": "right"}.get(kind, "click")}


RULES = [
    (rf"^{WORDS}(?:(double|right|left)[- ]?)?click(?: (?:here|there|now))?"
     rf"(?: (?:at|on|with) (?:the |my )?(?:pointer|cursor|mouse)(?: position)?)?{END}",
     "pointer_click", _click_args, lambda r: "Clicked."),
    (rf"^{WORDS}scroll (up|down)(?: (?:by )?(\d{{1,2}}|a bit|a little|a lot))?{END}",
     "scroll_window", _scroll_rule, _scrolled),
    (rf"^{WORDS}(?:scroll )?(?:(a little|a bit) more|(?:once )?more|again|keep going|scroll more){END}",
     "scroll_window", _repeat_args, _scrolled),
    (rf"^{WORDS}page (up|down){END}", "press_shortcut", lambda m: _fixed("pageup" if m.group(1).casefold() == "up"
                                                                          else "pagedown")(m), lambda r: "Done."),
    (rf"^{WORDS}(?:go to (?:the )?)?next tab{END}", "press_shortcut", _fixed("ctrl+tab"), lambda r: "Next tab."),
    (rf"^{WORDS}(?:go to (?:the )?)?(?:previous|last) tab{END}", "press_shortcut", _fixed("ctrl+shift+tab"),
     lambda r: "Previous tab."),
    (rf"^{WORDS}zoom in{END}", "press_shortcut", _fixed("ctrl+plus"), lambda r: "Zoomed in."),
    (rf"^{WORDS}zoom out{END}", "press_shortcut", _fixed("ctrl+minus"), lambda r: "Zoomed out."),
    (rf"^{WORDS}press ([a-z0-9+ ]{{1,24}}){END}", "press_shortcut", lambda m: _chord(m.group(1)),
     lambda r: "Done."),
    (rf"^{WORDS}(?:turn (?:the )?)?volume up(?: by (\w+(?: \w+)?))?{END}|^{WORDS}(?:turn it|make it) louder{END}",
     "media_key", lambda m: {"key": "volume_up", "times": _times(m.group(1))}, lambda r: "Volume up."),
    (rf"^{WORDS}(?:turn (?:the )?)?volume down(?: by (\w+(?: \w+)?))?{END}|^{WORDS}(?:turn it|make it) (?:quieter|softer){END}",
     "media_key", lambda m: {"key": "volume_down", "times": _times(m.group(1))}, lambda r: "Volume down."),
    (rf"^{WORDS}(?:un)?mute(?: the)?(?: (?:sound|volume|audio|pc|computer))?{END}",
     "media_key", lambda m: {"key": "mute"}, lambda r: "Done."),
    (rf"^{WORDS}(?:pause|resume|play|unpause)(?: the)?(?: (?:music|song|video|media|playback))?{END}",
     "media_key", lambda m: {"key": "play_pause"}, lambda r: "Done."),
    (rf"^{WORDS}(?:next|skip)(?: the)?(?: (?:song|track|video))?{END}|^{WORDS}skip (?:this|the) (?:song|track){END}",
     "media_key", lambda m: {"key": "next_track"}, lambda r: "Next track."),
    (rf"^{WORDS}(?:previous|last|go back)(?: the)?(?: (?:song|track|video))?{END}",
     "media_key", lambda m: {"key": "previous_track"}, lambda r: "Previous track."),
    (rf"^{WORDS}lock (?:the |my )?(?:pc|computer|laptop|screen|windows){END}",
     "lock_computer", lambda m: {}, lambda r: "Locked."),
    (rf"^{WORDS}(?:check (?:the |my )?)?(?:how much )?(?:free )?(?:disk )?space(?: is)?(?: (?:left|free|available))?(?: on (?:the |my )?(?:pc|computer|drive|disk))?\??{END}"
     rf"|^{WORDS}how much (?:disk )?space (?:do i have|is (?:left|free))(?: on (?:the |my )?(?:pc|computer))?\??{END}",
     "disk_space", lambda m: {},
     lambda r: f"{r['free_gib']:.0f} GB free of {r['total_gib']:.0f} GB on {r['drive'].rstrip(chr(92))}."
     if isinstance(r, dict) and "free_gib" in r else None),
    (rf"^{WORDS}{CHECK}gpu (?:temp(?:erature)?|temperature and usage|usage)\??{END}"
     rf"|^{WORDS}how hot is (?:the |my )?gpu\??{END}",
     "gpu_metrics", lambda m: {}, _gpu_reply),
    (rf"^{WORDS}(?:open|go to|visit) ((?:https?://)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:/\S*)?){END}",
     "open_website", lambda m: {"url": m.group(1)}, lambda r: "Opened."),
    (rf"^{WORDS}(?:open|launch|start) ([a-z0-9][a-z0-9 +.&'-]{{0,40}}?)(?: app)?{END}",
     "open_app", lambda m: None if NOT_AN_APP.search(m.group(1)) else {"name": m.group(1).strip()},
     lambda r: f"Opened {r.get('app', r.get('name', 'it'))}." if isinstance(r, dict) and r.get("ok", True) else None),
]
COMPILED = [(re.compile(pattern, re.I), tool, args, reply) for pattern, tool, args, reply in RULES]


def match(prompt):
    """(tool name, arguments, reply function) for a simple command, or None for anything else."""
    text = " ".join(str(prompt or "").split())
    text = re.sub(r"^(?:hey |ok |okay )?iris[,.!]?\s+", "", text, flags=re.I)
    typed = _type_rule(text) if re.match(rf"^{WORDS}type\s", text, re.I) and len(text) <= 260 else None
    if typed is not None:
        return "type_text", typed, lambda r: "Typed."
    if not text or len(text) > 80 or SECOND_CLAUSE.search(text):
        return None
    for pattern, tool, make_args, reply in COMPILED:
        found = pattern.match(text)
        if found:
            args = make_args(found)
            if args is None:
                return None
            return tool, args, reply
    return None


def handle(prompt, channel, *, confirmer=None, mode=None, observer=None, cancel=None, tools=None, dry_run=None):
    """Run a simple command through the broker. (reply, trace) when it was handled here; None to let the model
    handle it (not a simple command, the tool isn't available, or it couldn't do it: e.g. no app by that name)."""
    from . import runtime, state
    from .broker import Broker
    from .tooling import to_openjarvis

    if not state.load_settings().get("fast_commands", True):
        return None
    found = match(prompt)
    if found is None:
        return None
    name, args, reply = found
    by_name = {tool.name: tool for tool in (tools if tools is not None else runtime.all_tools(None))}
    tool = by_name.get(name)
    if tool is None:
        return None
    broker = Broker(list(by_name.values()), channel, confirmer=confirmer, mode=mode, cancel=cancel, dry_run=dry_run)
    broker.observer = observer
    broker.request_text = prompt
    if not broker.before_tool_call(name, args):
        # Refused (paused, safe mode, declined, stopped): say why, like the model would.
        return f"I didn't do that: {broker.last_denial}.", [{"name": name, "success": False,
                                                              "content": f"Denied: {broker.last_denial}"}]
    result = to_openjarvis(tool, broker).execute(**args)
    trace = [{"name": name, "success": result.success, "content": result.content}]
    if not result.success:
        if "Error:" in str(result.content):
            return None
        # A tool that explains itself (typing that was interrupted) is quoted in its own words, not as JSON.
        try:
            why = json.loads(result.content).get("error")
        except (ValueError, AttributeError):
            why = None
        return f"That didn't work: {str(why or result.content)[:200]}", trace
    if str(result.content).startswith(DRY_RUN_PREFIX):  # a dry run: say what would have happened
        return result.content, trace
    try:
        data = json.loads(result.content)
    except ValueError:
        data = result.content
    spoken = reply(data)
    if not spoken:
        return None
    state.audit("request", "fast_command", {"channel": channel, "tool": name})
    return spoken, trace
