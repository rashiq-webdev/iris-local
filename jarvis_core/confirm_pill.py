"""Confirmation pill adapter: the Broker's approval, shown as a non-modal countdown instead of the modal box.

Behind the setting `confirm_pill` (default off). Used only when ALL of these hold; otherwise the existing confirmer
(modal box, phone card, terminal) runs exactly as before:
  * the request was typed in the Iris desktop app on this PC (state.CancelToken.desktop_pc, set by jarvis_server/voice.py
    from the signed-in caller; voice, phone, mcp, terminal, unattended and Jarvis Live requests never have it);
  * the tier is routine or consequential (advanced, and anything the Broker marked must-ask, keep the modal box);
  * the desktop pill window is reading the feed right now (pill.STORE.viewer_fresh), so someone can actually see it.
Outcomes: Now = approve; Cancel = deny; running out of time = deny, except for a routine action, which goes ahead.
Stop, emergency stop and pause cancel an open pill ("cancelled"). Pill taps only arrive through the this-PC-only route.
"""
import time

from . import pill, state

MIN_SECONDS, MAX_SECONDS, DEFAULT_SECONDS = 3, 15, 5
POLL = 0.1  # seconds between checks while a pill is open
PILL_CHANNELS = ("phone", "dashboard")  # the desktop app's chat enters as "phone"; never voice, mcp, terminal, json, unattended
PILL_TIERS = ("routine", "consequential")


def countdown(settings):
    """The countdown in whole seconds from the settings, clamped to 3..15."""
    value = (settings or {}).get("confirm_pill_seconds", DEFAULT_SECONDS)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        return DEFAULT_SECONDS
    return int(min(MAX_SECONDS, max(MIN_SECONDS, value)))


def eligible(channel, risk, *, must_ask=False, token=None, settings=None):
    """Whether this approval may be shown as a pill (the viewer check happens in ask())."""
    settings = state.load_settings() if settings is None else settings
    return bool(settings.get("confirm_pill") is True and channel in PILL_CHANNELS and risk in PILL_TIERS
                and not must_ask and getattr(token, "desktop_pc", False) is True)


def _text(summary, seconds, proceeds):
    line = " ".join(str(summary or "").split("\n", 1)[0].split()).rstrip(".")
    tail = (f" Starts in {seconds} s unless you cancel." if proceeds
            else f" Needs your OK within {seconds} s or it is cancelled.")
    room = pill.MAX_SUMMARY - len(tail) - 1
    if len(line) > room:
        line = line[:max(1, room - 1)].rstrip() + "\u2026"
    return (line or "Iris wants to do something") + "." + tail


def ask(summary, risk, *, settings=None, store=None, clock=time.time, sleep=time.sleep, paused=None, cancelled=None):
    """Show the pill and wait. True = go ahead, False = do not, None = no pill could be shown (use the modal box)."""
    store = pill.STORE if store is None else store
    paused = state.paused if paused is None else paused
    cancelled = state.turn_cancelled if cancelled is None else cancelled
    settings = state.load_settings() if settings is None else settings
    if risk not in PILL_TIERS or not store.viewer_fresh(clock()):
        return None
    seconds, proceeds = countdown(settings), risk == "routine"
    try:
        row = store.create(_text(summary, seconds, proceeds), seconds, now=clock(), proceeds=proceeds)
    except pill.GuideError:
        return None
    state.audit("confirm_pill", "shown", {"id": row["id"], "tier": risk, "seconds": seconds})
    while True:
        if paused() or cancelled():
            outcome = store.cancel(row["id"], clock())
            break
        outcome = store.poll(row["id"], clock())
        if outcome != "pending":
            break
        sleep(POLL)
    allowed = outcome == "now" or (outcome == "expired" and proceeds)
    state.audit("confirm_pill", "allowed" if allowed else "denied", {"id": row["id"], "outcome": outcome, "tier": risk})
    return allowed
