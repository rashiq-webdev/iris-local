"""Calls and replies from the PC (Jarvis Connect C10).

- Jarvis Desktop on this PC only; the device's "calls" grant and the phone's own switch (default off); runtime
  permissions on the phone (answer calls, phone state). Commands go through device_commands (expiries, grant
  re-checked at delivery).
- Dial: digits, spaces and one leading "+" only, checked here and again on the phone, so nothing a "*" or "#" code
  could do (call forwarding, USSD) can be dialled. Confirmed at the PC; the phone shows a notification.
- Answer / decline only while the phone last reported ringing (RINGING_SECONDS); hang up and decline also while
  paused. Call audio stays on the phone (audio between devices is C13).
- Replies through a notification's own reply action (messages, WhatsApp...), aimed at the notification Desktop
  showed: the phone refuses if that notification's title changed. Sending new SMS directly is out of scope.
- The phone reports only the call state (no number, no name); kept in memory, for this PC only. Nothing here goes
  to the audit with a number or message text.
"""
import re
import threading
import time

RINGING_SECONDS = 90
STATES = ("ringing", "offhook", "idle")
RESULTS = ("switch_off", "permission_missing", "done", "not_ringing", "no_reply_action", "title_changed", "failed")
NUMBER = re.compile(r"^\+?[0-9][0-9 ]{2,19}$")

_lock = threading.Lock()
_calls = {}    # device id -> {"state", "at"}
_results = {}  # device id -> {"command", "result", "at"}


def check_number(raw):
    """A phone number to dial: digits, spaces and one leading "+" (no "*" or "#" codes). ValueError otherwise."""
    number = str(raw or "").strip()
    if not NUMBER.match(number) or len(re.sub(r"\D", "", number)) < 3:
        raise ValueError("Use digits only (a leading + is fine). Codes with * or # can't be dialled from the PC.")
    return number


def report_state(device_id, call_state, now=None):
    if call_state not in STATES:
        raise ValueError("Unknown call state.")
    with _lock:
        _calls[device_id] = {"state": call_state, "at": now or time.time()}


def report_result(device_id, command, result, now=None):
    if result not in RESULTS:
        raise ValueError("Unknown result.")
    with _lock:
        _results[device_id] = {"command": str(command)[:20], "result": result, "at": now or time.time()}


def state_of(device_id, now=None):
    """The phone's last call state; "ringing" ends by itself if the phone stops reporting."""
    now = now or time.time()
    with _lock:
        item = dict(_calls.get(device_id) or {"state": "idle", "at": 0})
    if item["state"] == "ringing" and now - item["at"] > RINGING_SECONDS:
        item["state"] = "idle"
    return item


def ringing(device_id, now=None):
    return state_of(device_id, now)["state"] == "ringing"


def overview(now=None):
    now = now or time.time()
    with _lock:
        devices = set(_calls) | set(_results)
        results = dict(_results)
    return {device: {"call": state_of(device, now), "last": results.get(device)} for device in devices}


def clear():
    with _lock:
        _calls.clear()
        _results.clear()
