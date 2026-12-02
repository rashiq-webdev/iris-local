"""Short phrases safe to speak and display during a Live tool call."""

import json


_PHRASES = {
    "open_app": "Opening the app.",
    "open_website": "Opening the website.",
    "screen_elements": "Looking at the screen.",
    "screen_act": "Using the screen.",
    "describe_screen": "Looking at the screen.",
    "list_windows": "Checking the open windows.",
    "press_shortcut": "Using a keyboard shortcut.",
    "type_text": "Typing.",
    "play_on_youtube": "Opening YouTube.",
    "search_files": "Looking for files.",
}
_APPS = {
    "chrome": "Chrome", "google chrome": "Chrome", "msedge": "Edge", "edge": "Edge",
    "firefox": "Firefox", "notepad": "Notepad", "calculator": "Calculator",
}


def phrases():
    """Every phrase progress_phrase can return (Jarvis Live keeps them as ready audio)."""
    fixed = set(_PHRASES.values()) | {"Working on it.", "Clicking."}
    return sorted(fixed | {f"Opening {app}." for app in _APPS.values()})


def _choice(args, *keys):
    for key in keys:
        value = args.get(key)
        if isinstance(value, str) and 0 < len(value) <= 40:
            return value.strip().casefold()
    return ""


def progress_phrase(name, args=None):
    """Only fixed vocabulary reaches the caller, including for malformed or missing arguments."""
    fallback = _PHRASES.get(name, "Working on it.")
    if name not in ("open_app", "screen_act"):
        return fallback
    if isinstance(args, str) and len(args) <= 1024 and args.lstrip().startswith("{"):
        try:
            args = json.loads(args)
        except (ValueError, RecursionError):
            return fallback
    if not isinstance(args, dict):
        return fallback
    if name == "open_app":
        app = _APPS.get(_choice(args, "app", "name", "application").removesuffix(".exe"))
        return f"Opening {app}." if app else fallback
    if _choice(args, "action", "op") == "click":
        return "Clicking."
    return fallback
