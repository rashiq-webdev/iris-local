"""Retry Claude Code sessions that stopped on an API error, like the user typing "continue" (2026-11-26).

claude_code_hook.py records each StopFailure (Claude Code ignores that hook's output, so it can't continue the turn
itself) in %LOCALAPPDATA%\\OpenJarvisLocal\\claude-retry\\<session>.json. The voice-call server calls tick() every few
seconds; a due retry is typed into that session's tab in the Claude app by screen control, only after checking the
tab still ends with the API error and its prompt box is empty (nothing the user is typing gets mixed in).

    server error / connection lost / unknown : after RETRY_DELAY seconds
    rate limit (429)                          : after the reset time in the error ("reset after 27m5s"), else 5 min
    anything else (billing, auth, bad request) : never (a retry can't fix it)
Loop guard (2026-11-27: on a day with a server error every few minutes, the old "3 per 30 minutes" cap gave up on
sessions that were working fine between errors): Jarvis stops only when the last MAX_QUICK_FAILS retries in a row each
failed again within QUICK_FAIL seconds (the retry isn't helping), and never sends more than HOURLY_CAP per session per
hour. A turn that ends normally (Stop) clears the record.
"""
import json
import re
import time

from . import state
from .branding import ASSISTANT_NAME

FOLDER = state.ROOT / "claude-retry"
RETRY_DELAY = 15
RATE_LIMIT_FALLBACK = 300
RATE_LIMIT_MARGIN = 30
MAX_RETRIES = 3          # attempts at typing for one error (the tab vanished, ...)
RETRY_WINDOW = 1800      # a sent retry with no news for this long: the session was closed
QUICK_FAIL = 120         # a new error this soon after a retry: that retry didn't help
MAX_QUICK_FAILS = 3
HOURLY_CAP = 15
GIVE_UP_AFTER = 6 * 3600  # an old failure (the PC was off, the session closed) is dropped, not retried
MESSAGE = (f"continue — your last response was cut off by an API error ({ASSISTANT_NAME} sent this automatically). "
           "Pick up where you stopped.")
RETRYABLE = {"server_error", "unknown"}
RESET = re.compile(r"reset after\s*(?:(\d+)h)?\s*(?:(\d+)m)?\s*(?:(\d+)s)?", re.I)


def reset_seconds(text):
    """Seconds until a rate limit resets, from "(reset after 1h40m37s)"; None when not stated."""
    found = RESET.search(str(text or ""))
    if not found or not any(found.groups()):
        return None
    hours, minutes, seconds = (int(part or 0) for part in found.groups())
    return hours * 3600 + minutes * 60 + seconds


def plan(record, now=None):
    """("retry", None) now, ("wait", seconds) or ("drop", reason) for one recorded failure."""
    now = time.time() if now is None else now
    failed = float(record.get("failed_at") or 0)
    if now - failed > GIVE_UP_AFTER:
        return "drop", "too old"
    if float(record.get("next_check") or 0) > now:
        return "wait", float(record["next_check"]) - now  # the tab was busy: look again then
    sent = float(record.get("sent_at") or 0)
    if sent >= failed:
        # Retried after this failure: wait for the outcome (a normal finish clears the record; another failure
        # records a newer failed_at). Nothing heard for a long time: the session was closed.
        return ("drop", "no news after the retry") if now - sent > RETRY_WINDOW else ("wait", 60)
    recent = sorted(float(stamp) for stamp in record.get("retries") or [] if now - float(stamp) < 3600)
    if len(recent) >= HOURLY_CAP:
        return "drop", f"already retried {HOURLY_CAP} times in the last hour"
    errors = sorted({float(stamp) for stamp in record.get("errors") or []} | {failed})
    quick = 0
    for sent_at in reversed(recent):  # newest first: did the error after each retry come right away?
        following = next((stamp for stamp in errors if stamp > sent_at), None)
        if following is None or following - sent_at > QUICK_FAIL:
            break  # that retry got Claude going again for a while
        quick += 1
    if quick >= MAX_QUICK_FAILS:
        return "drop", (f"the last {quick} retries each failed again within {QUICK_FAIL // 60} minutes "
                        "(retrying isn't helping)")
    error = str(record.get("error") or "unknown")
    text = f"{record.get('message', '')} {record.get('details', '')}"
    if error == "rate_limit" or "429" in text:
        wait = reset_seconds(text)
        due = failed + (wait + RATE_LIMIT_MARGIN if wait is not None else RATE_LIMIT_FALLBACK)
    elif error in RETRYABLE or "mid-response" in text.casefold():
        due = failed + RETRY_DELAY
    else:
        return "drop", f"{error} can't be fixed by retrying"
    if recent and now - max(map(float, recent)) < RETRY_DELAY:
        due = max(due, max(map(float, recent)) + RETRY_DELAY)
    return ("retry", None) if now >= due else ("wait", due - now)


class NotYet(Exception):
    """The tab can't take the message right now (the user is typing there, or a dialog is open): check again
    shortly without counting it as a retry."""


class MovedOn(Exception):
    """The session carried on after the error (the user typed something, or Claude continued): nothing to retry."""


# Claude Code's own grey hints in an empty prompt box (2026-11-27: after an API error it shows "Resend your message to
# try again"; when idle, suggestions like 'Try "fix lint errors"'). Only these exact forms count as empty: anything
# else in the box is someone's text and is never typed over.
PLACEHOLDER = re.compile(r'❯\s*(?:Resend your message to try again|Try "[^"]{1,120}")', re.I)


def _box_text(lines):
    """(text in the prompt box, lines above it), or (None, lines) when no prompt box is visible."""
    lines = [str(line) for line in lines][-60:]
    rules = [index for index, line in enumerate(lines) if line.startswith("────")]
    if len(rules) < 2:
        return None, lines
    box = " ".join(line.strip() for line in lines[rules[-2] + 1:rules[-1]] if line.strip())
    return box, lines[:rules[-2]]


def screen_state(lines):
    """What the tab shows: "ready" (ends with the API error, prompt box empty), "ours" (our message is already typed
    in the box but not sent), "busy" (someone is typing there / a dialog is open / no prompt box), "moved_on"
    (something happened after the error)."""
    box, above = _box_text(lines)
    # The last message block ("● …" or its "⎿ …" result line) above the prompt box must be the API error itself:
    # if Claude carried on after an earlier error, that error doesn't count.
    blocks = [line.strip() for line in above if line.strip().startswith(("●", "⎿", "❯"))]
    if not blocks or "API Error" not in blocks[-1]:
        return "moved_on" if box is not None else "busy"
    if box == "❯" or PLACEHOLDER.fullmatch(box or ""):
        return "ready"
    if box and box.lstrip("❯ ").startswith(MESSAGE[:30]):
        return "ours"
    return "busy"


def ready_to_type(lines):
    """The tab still shows the API error as the last thing, and its prompt box is empty."""
    return screen_state(lines) == "ready"


def _note_screen(name, why, lines):
    """Keep what the tab showed when a retry was refused, for diagnosing (the last one per session)."""
    try:
        FOLDER.mkdir(parents=True, exist_ok=True)
        text = "\n".join([str(why)] + [str(line) for line in list(lines)[-60:]])
        (FOLDER / f"{name}.screen.txt").write_text(text, encoding="utf-8")
    except OSError:
        pass


def _type_retry(record):
    """Type the continue message in the session's tab (checked), then return to the tab that was showing."""
    from . import agent_prompts, claude_tab, sessions, tools_misc
    from .tools_system import is_locked

    if state.paused() or sessions.remote_session() is not None or is_locked():
        raise agent_prompts.StopAnswering("the PC isn't available (paused, locked or another account)")
    rows = [row for row in tools_misc.claude_code_sessions() if row["session_id"] == record.get("session")]
    if not rows or rows[0]["state"] == "closed":
        raise agent_prompts.StopAnswering("the session isn't running any more")
    names = claude_tab.names_for(record.get("session"), rows[0].get("name") or "", record.get("transcript", ""))
    name = str(record.get("session", ""))[:8]
    with claude_tab.open_tab(names) as tab:
        lines = tab.read()
        seen = screen_state(lines)
        if seen == "moved_on":
            _note_screen(name, seen, lines)
            raise MovedOn("the session carried on after the error")
        if seen == "busy":
            _note_screen(name, seen, lines)
            raise NotYet("its prompt box isn't empty (someone is typing there, or a dialog is open)")
        if seen == "ready":
            try:
                tab.submit(MESSAGE)
            except claude_tab.StopAnswering:
                _note_screen(name, "typed but not shown", tab.read())
                raise
        else:  # "ours": typed by an earlier try that couldn't confirm it; just send it
            tab.press("{ENTER}")


KIND = "claude_retry"


def _session_errors(session, now):
    """When this session's API errors of the last hour happened (each error has its own task)."""
    from contextlib import closing

    from . import storage

    with closing(storage.connect()) as connection:
        rows = connection.execute("SELECT payload FROM tasks WHERE kind = ? AND payload LIKE ? AND created > ?",
                                  (KIND, f'%"session": {json.dumps(str(session))}%', now - 3600)).fetchall()
    found = []
    for row in rows:
        try:
            found.append(float(json.loads(row["payload"])["failed_at"]))
        except (ValueError, KeyError, TypeError):
            continue
    return found


def _session_retries(session, now):
    """Times this session was retried (typed "continue") in the last hour: the guard counts across errors."""
    from contextlib import closing

    from . import storage

    with closing(storage.connect()) as connection:
        rows = connection.execute(
            "SELECT e.time FROM task_events e JOIN tasks t ON t.id = e.task_id WHERE t.kind = ? AND e.kind = 'note' "
            "AND e.data LIKE '%\"sent\": true%' AND t.payload LIKE ? AND e.time > ?",
            (KIND, f'%"session": {json.dumps(str(session))}%', now - 3600)).fetchall()
    return [row["time"] for row in rows]


def sync(engine, now=None):
    """One task per recorded API error (claude_code_hook.py writes the record; the task engine does the rest).
    The key is the session and the error's time, so the same error never gets two tasks. Returns new task ids."""
    created = []
    if not FOLDER.is_dir():
        return created
    for path in FOLDER.glob("*.json"):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        session, failed = str(record.get("session", "")), record.get("failed_at")
        if not session or not failed:
            continue
        if (time.time() if now is None else now) - float(failed) > GIVE_UP_AFTER:
            path.unlink(missing_ok=True)  # an old error (its task gave up, or the PC was off): forget it
            continue
        key = f"{KIND}:{session}:{failed}"
        task_id = engine.submit(KIND, {"session": session, "failed_at": failed, "file": path.name},
                                title=f"Continue Claude session {session[:8]} after an API error", channel="claude",
                                idempotency_key=key, timeout=120, max_attempts=MAX_RETRIES, backoff=RETRY_DELAY)
        created.append(task_id)
    return created


def run_task(ctx):
    """The task for one API error: wait until it's due (rate limits wait for their reset), check the tab, type
    "continue" once. Busy tab -> look again without using an attempt; the session carried on -> nothing to do."""
    from . import tasks

    path = FOLDER / str(ctx.payload.get("file", ""))
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "the session finished normally (nothing to retry)"
    if record.get("failed_at") != ctx.payload.get("failed_at"):
        return "a newer error has its own task"
    name = str(record.get("session", ""))[:8]
    now = time.time()
    # plan() decides as before; what it needs to know about earlier retries now comes from the task log.
    action, detail = plan({**{k: v for k, v in record.items() if k not in ("retries", "sent_at", "next_check")},
                           "retries": _session_retries(record.get("session"), now),
                           "errors": _session_errors(record.get("session"), now)}, now)
    if action == "wait":
        raise tasks.Defer(detail, "not due yet")
    if action == "drop":
        path.unlink(missing_ok=True)
        state.audit("claude_retry", "not_retried", {"session": name, "why": detail})
        ctx.emit("note", text=f"Claude session {name}: not retried ({detail})", ok=False)
        return f"not retried: {detail}"
    try:
        _type_retry(record)
    except NotYet as error:
        state.audit("claude_retry", "waiting", {"session": name, "why": str(error)[:200]})
        raise tasks.Defer(10, str(error)) from None
    except MovedOn as error:
        path.unlink(missing_ok=True)
        state.audit("claude_retry", "not_needed", {"session": name, "why": str(error)[:200]})
        return "the session carried on by itself"
    except Exception as error:  # noqa: BLE001 - counts as an attempt; the engine retries after the backoff
        state.audit("claude_retry", "retry_failed", {"session": name, "why": str(error)[:200]})
        ctx.emit("note", text=f"Claude session {name}: couldn't retry ({error})", ok=False)
        raise tasks.RetryLater(str(error)) from None
    state.audit("claude_retry", "retried", {"session": name, "error": record.get("error")})
    ctx.emit("note", text=f"Claude session {name}: retried after an API error", ok=True, sent=True)
    return "retried"
