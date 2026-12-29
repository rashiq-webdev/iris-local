"""Web Push "calls" from Iris to your phone.

Standard Web Push (RFC 8030/8291/8292): messages are encrypted for your
browser before they leave this PC, so the push service (Google's, for Chrome
on Android) relays them without being able to read them. Free; the VAPID key
pair is generated locally and stored in %LOCALAPPDATA%/OpenJarvisLocal.
"""
import base64
import json
import threading
import time
from urllib.parse import urlsplit

from jarvis_core import companion_sources, state
from jarvis_core.branding import ASSISTANT_NAME

KEY_FILE = state.ROOT / "push-vapid.pem"
SUBSCRIPTIONS = state.ROOT / "push-subscriptions.json"
# Only official browser push services. The server POSTs to the endpoint, so anything else is refused.
PUSH_HOSTS = ("fcm.googleapis.com", "android.googleapis.com", "updates.push.services.mozilla.com",
              "notify.windows.com", "web.push.apple.com")
TRIGGERS = {
    "claude_needs_you": "Claude Code needs you",
    "claude_finished": "Claude Code finished",
    "reminders": "Reminders and alerts",
    "jarvis_tasks": f"{ASSISTANT_NAME} task done or needs approval",
}
CONTACT = "mailto:local-jarvis@example.com"  # generic VAPID contact; no personal details
_lock = threading.Lock()
_recent = {}


def _b64url(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def vapid():
    from cryptography.hazmat.primitives import serialization
    from py_vapid import Vapid02

    with _lock:
        if KEY_FILE.exists():
            key = Vapid02.from_file(str(KEY_FILE))
        else:
            key = Vapid02()
            key.generate_keys()
            KEY_FILE.parent.mkdir(parents=True, exist_ok=True)  # where the key goes (state.ROOT can differ from the folder this module was imported under)
            key.save_key(str(KEY_FILE))
    public = key.public_key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return key, _b64url(public)


def public_key():
    return vapid()[1]


def _load():
    try:
        data = json.loads(SUBSCRIPTIONS.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(subscriptions):
    state.atomic_write(SUBSCRIPTIONS, json.dumps(subscriptions, indent=1))


def valid_endpoint(endpoint):
    parts = urlsplit(endpoint)
    host = (parts.hostname or "").casefold()
    return parts.scheme == "https" and any(host == item or host.endswith("." + item) for item in PUSH_HOSTS)


def subscribe(subscription, label=""):
    endpoint = str(subscription.get("endpoint", ""))
    keys = subscription.get("keys") or {}
    if not valid_endpoint(endpoint) or len(endpoint) > 1000:
        raise ValueError("That push endpoint is not a known browser push service")
    if not isinstance(keys.get("p256dh"), str) or not isinstance(keys.get("auth"), str):
        raise ValueError("Subscription keys are missing")
    with _lock:
        subscriptions = [item for item in _load() if item["endpoint"] != endpoint]
        subscriptions.append({"endpoint": endpoint, "keys": {"p256dh": keys["p256dh"][:200], "auth": keys["auth"][:100]},
                              "label": label[:60], "added": time.strftime("%Y-%m-%d %H:%M")})
        _save(subscriptions[-5:])
    state.audit("push", "subscribed", {"label": label, "host": urlsplit(endpoint).hostname})
    return {"ok": True, "devices": len(subscriptions[-5:])}


def unsubscribe(endpoint):
    with _lock:
        subscriptions = _load()
        kept = [item for item in subscriptions if item["endpoint"] != endpoint]
        _save(kept)
    return {"ok": True, "removed": len(subscriptions) - len(kept)}


def devices():
    return [{"label": item.get("label", ""), "added": item.get("added", ""),
             "service": urlsplit(item["endpoint"]).hostname} for item in _load()]


def triggers():
    saved = state.load_settings().get("push_triggers")
    return {name: bool(saved.get(name, True)) if isinstance(saved, dict) else True for name in TRIGGERS}


def set_triggers(values):
    current = triggers()
    current.update({name: bool(value) for name, value in values.items() if name in TRIGGERS})
    state.save_settings({"push_triggers": current})
    return current


def send(kind, title, body, *, tag=None, url="/", speak=None, force=False):
    """Send to every subscribed device in the background. Returns immediately."""
    if not force and (kind not in TRIGGERS or not triggers()[kind]):
        return False
    tag = tag or kind
    now = time.monotonic()
    if not force and now - _recent.get((tag, body), 0) < 60:
        return False
    _recent[(tag, body)] = now
    payload = json.dumps({"title": title[:80], "body": body[:240], "tag": tag[:60], "url": url,
                          "speak": (speak or f"{title}. {body}")[:400], "kind": kind,
                          "time": time.strftime("%H:%M")})
    threading.Thread(target=_deliver, args=(payload,), daemon=True, name="iris-push").start()
    try:  # the Android app listens on its own feed (no Chrome push needed)
        from jarvis_core import app_devices

        app_devices.publish(kind, title, body, speak or f"{title}. {body}")
    except Exception:  # noqa: BLE001 - the app feed must never block a notification
        pass
    return True


def _deliver(payload):
    from pywebpush import WebPushException, webpush

    key, _ = vapid()
    gone = []
    for subscription in _load():
        try:
            webpush({"endpoint": subscription["endpoint"], "keys": subscription["keys"]}, data=payload,
                     vapid_private_key=key, vapid_claims={"sub": CONTACT}, ttl=600,
                     headers={"Urgency": "high"}, timeout=10)
            state.audit("push", "sent", {"host": urlsplit(subscription["endpoint"]).hostname})
        except WebPushException as error:
            status = getattr(error.response, "status_code", None)
            if status in (404, 410):
                gone.append(subscription["endpoint"])
            state.audit("push", "failed", {"status": status, "error": str(error)[:160]})
        except Exception as error:  # noqa: BLE001 - network problems must not crash the server
            state.audit("push", "failed", {"error": str(error)[:160]})
    if gone:
        with _lock:
            _save([item for item in _load() if item["endpoint"] not in gone])


class Watcher:
    """Turn Claude Code status changes and new reminder/alert history into push calls."""

    def __init__(self):
        self.claude = None
        self.history_id = None

    def run_forever(self):
        while True:
            try:
                self.check()
            except Exception:  # noqa: BLE001 - keep watching
                pass
            time.sleep(2)

    def check(self):
        from jarvis_core.tools_misc import claude_code_sessions

        sessions = {row["session"]: row for row in claude_code_sessions()}
        if self.claude is not None:
            for key, row in sessions.items():
                before = self.claude.get(key)
                # Its title, as in its tab: several sessions often share one folder ("rashi is done" said nothing).
                project = row.get("name") or row["project"] or "Claude Code"
                if row["state"] == "needs_you" and (not before or before["state"] != "needs_you"
                                                    or before["needs"] != row["needs"]):
                    send("claude_needs_you", f"Claude Code needs you · {project}",
                         row["needs"] or "Waiting for your approval or answer", tag=f"cc-{key}")
                    companion_sources.claude_transition("claude_needs_you", key, project)
                elif row["state"] == "idle" and before and before["state"] in ("working", "needs_you") \
                        and not row["needs"]:
                    task = row["prompt"][:120] or "its task"
                    send("claude_finished", f"Claude Code finished · {project}", f"Done with: {task}",
                         tag=f"cc-{key}")
                    companion_sources.claude_transition("claude_finished", key, project)
        self.claude = sessions
        self._history()
        companion_sources.tick()  # the Companion's PC health / link checks ride this existing 2 s tick

    def prime(self):
        """Note what is already in the history, so only later entries are sent. Called before the Linux reminder loop
        starts: a reminder that came due while the server was off is then still sent to the phone."""
        self._history()

    def _history(self):
        import sqlite3
        from contextlib import closing

        path = state.ROOT / "reminders.sqlite3"
        if not path.exists():
            self.history_id = self.history_id or 0  # nothing yet: the first entry ever is news, not old history
            return
        with closing(sqlite3.connect(path, timeout=5)) as conn:
            try:
                if self.history_id is None:
                    rows = conn.execute("SELECT id, source, message FROM history ORDER BY id DESC LIMIT 1").fetchall()
                else:       # oldest first, at most 50 a round: the rest follows 2 s later, none is skipped
                    rows = conn.execute("SELECT id, source, message FROM history WHERE id > ? ORDER BY id LIMIT 50",
                                        (self.history_id,)).fetchall()
            except sqlite3.Error:
                return
        if not rows:
            self.history_id = self.history_id or 0
            return
        newest = max(row[0] for row in rows)
        if self.history_id is not None:
            for entry_id, source, message in rows:
                if entry_id > self.history_id:
                    title = {"reminder": f"{ASSISTANT_NAME} reminder", "watch": f"{ASSISTANT_NAME} alert",
                             "claude": "Claude status changed"}.get(source, ASSISTANT_NAME)
                    send("reminders", title, message, tag=f"h-{entry_id}")
                    companion_sources.history_entry(source, message, entry_id)
        self.history_id = newest
