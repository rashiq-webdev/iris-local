"""One lock for everything that types or clicks on the PC's screen (Jarvis 2.0 milestone 3.5, finding B6).

Answering a Claude Code prompt, the automatic retry after an API error, the agent's desktop tools and the phone's
remote control each move the focus and send keys. Run at the same time, their keystrokes mix (a retry typing
"continue" into a dialog the agent is clicking). Every such entry point takes this lock first; a second one waits a
little, then reports that the screen is busy instead of typing into someone else's work.

Reentrant: a locked function may call another locked one in the same thread. Per process: a session helper in
another Windows account has its own (it acts on its own desktop).
"""
import functools
import threading
from .branding import ASSISTANT_NAME

LOCK = threading.RLock()


class ScreenBusy(RuntimeError):
    """Another Jarvis action is typing or clicking on the screen right now."""


def exclusive(wait=20.0, what="the screen"):
    """Decorator: run the function holding the screen lock (waiting up to `wait` seconds for it)."""
    def wrap(function):
        @functools.wraps(function)
        def run(*args, **kwargs):
            if not LOCK.acquire(timeout=wait):
                raise ScreenBusy(f"{ASSISTANT_NAME} is already typing or clicking on {what}; try again in a moment")
            try:
                return function(*args, **kwargs)
            finally:
                LOCK.release()
        return run
    return wrap
