"""One lock for everything that types or clicks on the PC's screen (Jarvis 2.0 milestone 3.5, finding B6).

Answering a Claude Code prompt, the automatic retry after an API error, the agent's desktop tools and the phone's
remote control each move the focus and send keys. Run at the same time, their keystrokes mix (a retry typing
"continue" into a dialog the agent is clicking). Every such entry point takes this lock first; a second one waits a
little, then reports that the screen is busy instead of typing into someone else's work.

Reentrant: a locked function may call another locked one in the same thread. Per process: a session helper in
another Windows account has its own (it acts on its own desktop).
"""
import contextlib
import functools
import threading
from .branding import ASSISTANT_NAME

LOCK = threading.RLock()
_acting = 0
_acting_lock = threading.Lock()


def acting():
    """True while one of Iris's own actions is typing or clicking (the input guard watches only then)."""
    return _acting > 0


@contextlib.contextmanager
def not_acting():
    """Inside an exclusive() function: stop counting as "typing or clicking" for the input guard. Background mode acts
    through UI Automation patterns and never touches the user's input, so the user working at the same time must not
    stop the request (docs/security/INPUT_GUARD.md). The screen lock itself stays held."""
    global _acting
    with _acting_lock:
        _acting -= 1
    try:
        yield
    finally:
        with _acting_lock:
            _acting += 1


class ScreenBusy(RuntimeError):
    """Another Jarvis action is typing or clicking on the screen right now."""


def exclusive(wait=20.0, what="the screen"):
    """Decorator: run the function holding the screen lock (waiting up to `wait` seconds for it)."""
    def wrap(function):
        @functools.wraps(function)
        def run(*args, **kwargs):
            if not LOCK.acquire(timeout=wait):
                raise ScreenBusy(f"{ASSISTANT_NAME} is already typing or clicking on {what}; try again in a moment")
            global _acting
            with _acting_lock:
                _acting += 1
            try:
                return function(*args, **kwargs)
            finally:
                with _acting_lock:
                    _acting -= 1
                LOCK.release()
        return run
    return wrap
