"""Claude Code hook: record what each Claude Code session is doing, for Iris.

Claude Code runs this on UserPromptSubmit, PreToolUse, Notification and Stop
with the event JSON on stdin. It writes a short summary per session to its own file in
%LOCALAPPDATA%/OpenJarvisLocal/claude-code-sessions/, which the Iris call page and the
claude_code_activity tool read (one file each: sessions reporting at the same moment used
to overwrite each other in one shared file, 2026-12-27). Standard library only, no output,
always exits 0 so it can never block or slow Claude Code noticeably.
Only short summaries are kept: project folder, tool name, a brief detail
(description, file name or pattern), and the first 200 characters of your prompt.
"""
from datetime import datetime, timedelta, timezone
import getpass
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time

ROOT = Path(os.environ.get("LOCALAPPDATA", tempfile.gettempdir())) / "OpenJarvisLocal"
STATUS = ROOT / "claude-code-status.json"  # the old shared file: only read, for sessions not seen since the update
INBOX = ROOT / "claude-code-inbox"
RETRIES = ROOT / "claude-retry"  # sessions stopped by an API error, for Iris to retry (one file per session)


def safe_name(session):
    return "".join(char for char in str(session) if char.isalnum() or char in "-_")[:80] or "unknown"


def note_failure(event):
    """Record a turn that ended on an API error: which session, which error, its message (with any reset time)."""
    RETRIES.mkdir(parents=True, exist_ok=True)
    path = RETRIES / f"{safe_name(event.get('session_id', ''))}.json"
    try:
        previous = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        previous = {}
    record = {"session": str(event.get("session_id", ""))[:80], "transcript": str(event.get("transcript_path") or "")[:400],
              "cwd": str(event.get("cwd") or "")[:400], "error": str(event.get("error", "unknown"))[:40],
              "details": str(event.get("error_details") or "")[:300],
              "message": str(event.get("last_assistant_message") or "")[:500],
              "failed_at": datetime.now(timezone.utc).timestamp(),
              "retries": previous.get("retries", [])}  # when Iris retried before (its cap counts these)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record), encoding="utf-8")
    os.replace(tmp, path)
INBOX_MAX_AGE = 3600  # seconds; older messages are discarded, not delivered
IST = timezone(timedelta(hours=5, minutes=30), "IST")
KEEP_HOURS = 12


# Turns Claude Code starts by itself (a helper reporting back, another session writing) also fire UserPromptSubmit.
# They carry no "origin" field, so they are told apart by how they start. They are not what the user asked for.
MACHINE_PROMPT = re.compile(r"\s*<(?:task-notification|agent-message|cross-session-message|teammate-message|system-reminder)\b")
PASTE_MARK = re.compile(r"</?pasted_content\b[^>]*>\s*")
# Notification types that mean "waiting for you"; the others (signed in, a helper finished ...) change nothing.
NEEDS_YOU = {"permission_prompt", "elicitation_dialog", "elicitation_url_dialog", "agent_needs_input",
             "quota_auto_resume_stale", "quota_auto_resume_disabled"}
# Background work that comes back to the session by itself. A dev server left running (shell, monitor) doesn't count:
# the reply is finished even though it keeps running.
HELPERS = {"subagent", "workflow", "teammate", "cloud session"}
ENDED = {"completed", "failed", "killed", "stopped", "cancelled", "done"}


def user_prompt(text):
    """The start of what the user typed, or "" for a turn Claude Code started by itself."""
    text = str(text or "")
    return "" if MACHINE_PROMPT.match(text) else PASTE_MARK.sub("", text).strip()[:200]


def detail(tool, data):
    if not isinstance(data, dict):
        return ""
    for key in ("description", "file_path", "path", "pattern", "url", "query", "subagent_type", "skill"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            value = value.strip()
            if key in ("file_path", "path"):
                value = Path(value).name or value
            return value[:120]
    if tool in ("Bash", "PowerShell") and isinstance(data.get("command"), str):
        for word in data["command"].split():  # the program's name; never a VALUE=... set in front of it
            if not re.match(r"[$\w:]+=", word):
                return word.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1].strip("\"';&")[:40]
    return ""


def session_file(session):
    return ROOT / "claude-code-sessions" / f"{safe_name(session)}.json"


def load_entry(session):
    """What is known about this session, or {} (its own file, else the old shared one)."""
    for attempt in range(5):
        try:
            entry = json.loads(session_file(session).read_text(encoding="utf-8"))
            return entry if isinstance(entry, dict) else {}
        except FileNotFoundError:
            break
        except (OSError, ValueError):  # being replaced right now
            time.sleep(0.02 * (attempt + 1))
    try:
        entry = json.loads(STATUS.read_text(encoding="utf-8")).get(session)
        return entry if isinstance(entry, dict) else {}
    except (OSError, ValueError, AttributeError):
        return {}


def save_entry(session, entry):
    path = session_file(session)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp") as stream:
        json.dump(entry, stream)
        staged = Path(stream.name)
    for attempt in range(10):
        try:
            os.replace(staged, path)
            return
        except OSError:  # Windows: refused while Iris is reading it, for a moment
            time.sleep(0.02 * (attempt + 1))
    staged.unlink(missing_ok=True)


def forget_old():
    """Remove sessions (and leftovers of a killed hook) not heard from for KEEP_HOURS."""
    for path in (ROOT / "claude-code-sessions").glob("*"):
        try:
            if time.time() - path.stat().st_mtime > KEEP_HOURS * 3600:
                path.unlink()
        except OSError:
            continue


def helpers_running(event):
    tasks = event.get("background_tasks")
    return sum(1 for task in (tasks if isinstance(tasks, list) else []) if isinstance(task, dict)
               and task.get("type") in HELPERS and str(task.get("status", "")).casefold() not in ENDED)


def update(event):
    session = str(event.get("session_id") or "unknown")[:80]
    name = event.get("hook_event_name", "")
    now = datetime.now(IST)
    entry = load_entry(session)
    agent = str(event.get("agent_id") or "")[:80]
    if name == "PreToolUse" and agent and entry.get("state") == "needs_you" and entry.get("needs_agent", "") != agent:
        return  # a helper carries on while another prompt of this session is still waiting for the user
    cwd = str(event.get("cwd") or entry.get("folder") or "")
    entry.update(session_id=session, folder=cwd, project=Path(cwd).name or cwd, updated=now.isoformat(timespec="seconds"),
                 updated_ts=now.timestamp())
    waiting = dict(state="needs_you", error=False, needs_agent=agent)
    if name == "UserPromptSubmit":
        asked = user_prompt(event.get("prompt", ""))
        entry.update(state="working", tool="", detail="", needs="", error=False, helpers=0)
        if asked or "started" not in entry:
            entry.update(prompt=asked, started=now.isoformat(timespec="seconds"), steps=0)
    elif name == "PreToolUse":
        tool = str(event.get("tool_name", ""))[:60]
        if tool in ("AskUserQuestion", "ExitPlanMode"):
            entry.update(waiting, needs="Claude is asking you a question" if tool == "AskUserQuestion"
                         else "Claude wants you to approve a plan")
        else:
            entry.update(state="working", needs="", error=False)
        entry.update(tool=tool, detail=detail(tool, event.get("tool_input")), steps=int(entry.get("steps", 0)) + 1)
    elif name == "Notification":
        message = str(event.get("message", ""))[:200]
        kind = str(event.get("notification_type", ""))
        if kind == "idle_prompt" or "waiting for your input" in message.casefold():
            if entry.get("error"):
                return  # still stopped by that error
            entry.update(state="idle", needs="Waiting for your next message", helpers=0)
        elif kind == "quota_auto_resume_fired":
            entry.update(state="working", needs="", error=False)
        elif kind and kind not in NEEDS_YOU:
            return
        else:
            entry.update(waiting, needs=message or "Claude needs your attention")
    elif name == "StopFailure":
        entry.update(waiting, error=True, helpers=0, needs=f"Stopped by an API error ({event.get('error', 'unknown')})")
    elif name == "Stop":
        helpers = helpers_running(event)
        entry.update(tool="", needs="", error=False, helpers=helpers)
        if helpers:  # not finished: Claude carries on when they report back
            entry.update(state="working", detail=f"Waiting for {helpers} helper{'s' if helpers > 1 else ''} to finish")
        else:
            entry.update(state="idle", detail="", finished=now.isoformat(timespec="seconds"))
    save_entry(session, entry)
    if name in ("UserPromptSubmit", "Stop"):
        forget_old()


def take_inbox(session):
    """Return and remove a message the user sent to this session through Iris, if any."""
    safe = "".join(char for char in str(session) if char.isalnum() or char in "-_")[:80]
    path = INBOX / f"{safe}.json"
    try:
        claimed = path.with_suffix(".delivering")
        os.replace(path, claimed)  # atomic claim: delivered at most once
    except OSError:
        return None
    try:
        data = json.loads(claimed.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    finally:
        claimed.unlink(missing_ok=True)
    try:
        age = (datetime.now(IST) - datetime.fromisoformat(data.get("sent", ""))).total_seconds()
    except ValueError:
        return None
    message = str(data.get("message", "")).strip()
    return message[:4000] if message and 0 <= age <= INBOX_MAX_AGE else None


# From this Claude Code version on, a Stop hook's additionalContext was seen to reach Claude and carry the session on
# without being shown as a "Stop hook error" (tried in a throwaway session, 2026-12-28).
QUIET_MESSAGES_FROM = (2, 1, 358)


def claude_version(transcript):
    """The Claude Code version writing this session's transcript, as numbers; () when it can't be told."""
    try:
        with open(transcript, "rb") as stream:
            stream.seek(max(0, stream.seek(0, os.SEEK_END) - 262_144))
            found = re.findall(rb'"version":\s*"(\d+)\.(\d+)\.(\d+)"', stream.read())
        return tuple(int(part) for part in found[-1]) if found else ()
    except (OSError, TypeError, ValueError):
        return ()


def deliver(event, message):
    """Hand the user's phone message to Claude as it stops. An older or unknown Claude Code gets the way that always
    worked (shown there as an error): the message has already left the inbox, so it must not be ignored."""
    text = f"New message from the user, sent from their phone through Iris (they approved sending it):\n\n{message}"
    if claude_version(event.get("transcript_path")) >= QUIET_MESSAGES_FROM:
        emit({"hookSpecificOutput": {"hookEventName": "Stop", "additionalContext": text}})
    else:
        emit({"decision": "block", "reason": text})


def emit(payload):
    text = json.dumps(payload)
    if sys.stdout is not None:
        sys.stdout.write(text)
        sys.stdout.flush()
    else:  # pythonw with a piped stdout
        os.write(1, text.encode("utf-8"))


# Shared by every Windows account on this PC (Codex runs in another account than Iris), so it lives in ProgramData.
SHARED = Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "JarvisShared"
# One folder per Windows account (only it and the Iris account can write there; scripts/secure-shared.ps1), so no
# other account can answer or forge this account's prompts (Iris 2.0 milestone 2.1, finding H3).
APPROVALS = SHARED / "approvals" / getpass.getuser()
PHONE_ACTIVE = SHARED / "phone-active"  # touched by the Iris server while the phone has the call page open
PHONE_FRESH = 90  # seconds
APPROVAL_WAIT = 110  # seconds to wait for a tap; the hook's own timeout in settings.json is longer
# Claude Code's multiple-choice questions: answered by screen control in the session's tab, not through this hook.
# Permissions and plans stay on the hook (their dialogs haven't been captured and checked yet, 2026-11-26).
SCREEN_MODE = True


def decision_signed(request_id, decision):
    """Whether the Iris server wrote this answer (v2 2.1, finding H3): it signs each one with this account's secret
    (tokens\\<account>.token, readable only by this account and the Iris account). On a PC where the secrets aren't
    set up (scripts/secure-shared.ps1 not run), unsigned answers are still accepted, as before."""
    import hashlib
    import hmac

    try:
        token = (SHARED / "tokens" / f"{getpass.getuser()}.token").read_text(encoding="utf-8").strip()
    except OSError:
        return True
    body = {key: value for key, value in decision.items() if key != "sig"}
    expected = hmac.new(token.encode("utf-8"), f"{request_id}\n{json.dumps(body, sort_keys=True)}".encode("utf-8"),
                        hashlib.sha256).hexdigest()
    return hmac.compare_digest(str(decision.get("sig", "")), expected)


def clear_screen_prompts(session):
    """The session moved on (next tool, new prompt, stopped): its prompts on the phone are no longer waiting."""
    if not session or not APPROVALS.is_dir():
        return
    for path in APPROVALS.glob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("mode") == "screen" and data.get("session") == str(session)[:80]:
            path.unlink(missing_ok=True)
            path.with_suffix(".decision").unlink(missing_ok=True)


def phone_active():
    try:
        return datetime.now().timestamp() - PHONE_ACTIVE.stat().st_mtime < PHONE_FRESH
    except OSError:
        return False


def describe(tool, data):
    """What exactly Claude wants to do, in full, so the user approves the real action."""
    if not isinstance(data, dict):
        return tool
    for key in ("command", "file_path", "path", "url", "query", "pattern", "prompt", "description"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return f"{tool}: {value.strip()[:800]}"
    return f"{tool}: {json.dumps(data, ensure_ascii=False)[:800]}"


def exact_detail(data):
    """The value describe() shows, in full (no 800-character cut), for binding the phone's answer to it."""
    if not isinstance(data, dict):
        return ""
    for key in ("command", "file_path", "path", "url", "query", "pattern", "prompt", "description"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:20000]
    return ""


def describe_rule(entry):
    """One permission suggestion as the user would read it ("Bash(npm test)", "mode: acceptEdits")."""
    if not isinstance(entry, dict):
        return ""
    if entry.get("type") in ("addRules", "replaceRules"):
        rules = [f"{rule.get('toolName', '')}({rule.get('ruleContent', '')})" if rule.get("ruleContent")
                 else str(rule.get("toolName", "")) for rule in entry.get("rules") or [] if isinstance(rule, dict)]
        return ", ".join(rules)[:200]
    if entry.get("type") == "setMode":
        return f"switch to {entry.get('mode', '')} mode"
    if entry.get("type") == "addDirectories":
        return "access to " + ", ".join(str(item) for item in entry.get("directories") or [])[:200]
    return ""


def permission_options(event):
    """The choices Claude Code's own dialog offers: Yes, "Yes, and don't ask again …" (one per suggestion Claude Code
    made for this request: echoing it as updatedPermissions is the documented way), and No."""
    options = [{"id": "allow", "label": "Yes"}]
    suggestions = event.get("permission_suggestions")
    for index, entry in enumerate(suggestions if isinstance(suggestions, list) else []):
        what = describe_rule(entry)
        rules_not_allowing = entry.get("type") in ("addRules", "replaceRules") and entry.get("behavior", "allow") != "allow"
        if what and not rules_not_allowing:
            where = {"session": "this session", "localSettings": "this project (you)",
                     "projectSettings": "this project", "userSettings": "everywhere"}.get(entry.get("destination"), "")
            options.append({"id": f"always-{index}", "label": f"Yes, and don't ask again: {what}"
                            + (f" ({where})" if where else "")})
    options.append({"id": "deny", "label": "No"})
    return options


def ask_phone(event, agent="Claude Code", kind="permission"):
    """Show Claude Code's (or Codex's) prompt on the phone with the same choices and relay the tap.

    kind: "permission" (PermissionRequest), "question" (AskUserQuestion, answered through PreToolUse) or "plan"
    (ExitPlanMode). Returns the user's choice {"choice": option id, "answers": {...}, "message": str}, or None to leave
    the terminal's own prompt in charge (phone not open, no answer in time, anything unexpected). Only a tap on the
    signed-in phone writes a choice; nothing here decides by itself."""
    screen = SCREEN_MODE and agent == "Claude Code"  # questions, permissions and plans (Codex: the hook only)
    if not phone_active() and not screen:
        return None  # nobody to wait for (a screen-mode prompt is only recorded, so it's always shown on the phone)
    import time
    import uuid

    request_id = uuid.uuid4().hex
    APPROVALS.mkdir(parents=True, exist_ok=True)
    request = APPROVALS / f"{request_id}.json"
    decision_file = APPROVALS / f"{request_id}.decision"
    cwd = str(event.get("cwd") or "")
    tool_input = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    record = {"id": request_id, "agent": agent, "session": str(event.get("session_id", ""))[:80],
              "project": Path(cwd).name or cwd, "kind": kind,
              "tool": str(event.get("tool_name", ""))[:60], "action": describe(event.get("tool_name", ""), tool_input),
              "created": datetime.now(IST).isoformat(timespec="seconds"), "created_ts": time.time(),
              # The full command / file, untruncated: a phone answer is entered only if the PC dialog shows exactly
              # this (jarvis_core/agent_prompts.check_exact_action, v2 2.7).
              "exact": exact_detail(tool_input),
              # Where its title lives (ai-title / custom-title): the tab in the Claude app shows that title, which is
              # how Iris finds the session's tab to answer in (jarvis_core/agent_prompts.py).
              "transcript": str(event.get("transcript_path") or "")[:400]}
    if kind == "question":
        record["action"] = "Claude is asking you a question"
        record["questions"] = [
            {"question": str(item.get("question", ""))[:500], "header": str(item.get("header", ""))[:40],
             "multiSelect": bool(item.get("multiSelect")),
             "options": [{"label": str(option.get("label", ""))[:120],
                          "description": str(option.get("description", ""))[:300]}
                         for option in item.get("options") or [] if isinstance(option, dict)][:6]}
            for item in tool_input.get("questions") or [] if isinstance(item, dict)][:4]
        if not record["questions"]:
            return None
    elif kind == "plan":
        record["action"] = "Claude wants you to approve its plan"
        record["plan"] = str(tool_input.get("plan", ""))[:6000]
        # On screen: the terminal's own three choices (captured 2026-11-26). Through the hook: approve / keep planning.
        record["options"] = ([{"id": "yes_auto", "label": "Yes, and use auto mode"},
                              {"id": "yes_manual", "label": "Yes, manually approve edits"},
                              {"id": "change", "label": "Tell Claude what to change"}] if screen else
                             [{"id": "approve", "label": "Yes, go ahead"}, {"id": "keep", "label": "No, keep planning"}])
    elif screen:
        # The terminal's own three choices (captured 2026-11-26); "always" is pressed only if the PC offers it.
        always = [option for option in permission_options(event) if option["id"].startswith("always")]
        record["options"] = [{"id": "allow", "label": "Yes"},
                             {"id": "always", "label": always[0]["label"] if always else "Yes, and don't ask again"},
                             {"id": "deny", "label": "No"}]
    else:
        record["options"] = permission_options(event) if agent == "Claude Code" else \
            [{"id": "allow", "label": "Yes"}, {"id": "deny", "label": "No"}]
    if screen:
        # The user's choice (2026-11-26): the terminal shows its own prompt at once; the phone shows the same
        # choices, and Iris enters the pick in that session's tab on the PC (screen control, jarvis_core/
        # agent_prompts.py), like the user would. Nothing waits here.
        record["mode"] = "screen"
        request.write_text(json.dumps(record), encoding="utf-8")
        return None
    request.write_text(json.dumps(record), encoding="utf-8")
    try:
        deadline = time.monotonic() + APPROVAL_WAIT
        while time.monotonic() < deadline:
            if decision_file.exists():
                text = decision_file.read_text(encoding="utf-8").strip()
                try:
                    choice = json.loads(text)
                except ValueError:
                    choice = None
                if not isinstance(choice, dict) or not decision_signed(request_id, choice):
                    # Not from the Iris server (v2 2.1): ignore it and keep waiting for the real answer.
                    decision_file.unlink(missing_ok=True)
                    continue
                choice.pop("sig", None)
                return choice
            time.sleep(0.5)
        return None
    finally:
        request.unlink(missing_ok=True)
        decision_file.unlink(missing_ok=True)


def permission_decision(event, choice):
    """The PermissionRequest decision for the option the user picked (the hooks contract)."""
    picked = str(choice.get("choice", ""))
    if picked == "allow":
        return {"behavior": "allow"}
    if picked.startswith("always-"):
        suggestions = event.get("permission_suggestions")
        try:
            entry = suggestions[int(picked.split("-", 1)[1])]
        except (TypeError, ValueError, IndexError):
            return None
        return {"behavior": "allow", "updatedPermissions": [entry]}
    if picked == "deny":
        note = str(choice.get("message", "")).strip()[:500]
        return {"behavior": "deny", "message": "The user said no from their phone (Iris)."
                + (f" They added: {note}" if note else "")}
    return None


def tool_answer(event, choice, kind):
    """PreToolUse output for a question or plan answered on the phone (allow + updatedInput, as documented)."""
    tool_input = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    if kind == "question":
        answers = choice.get("answers")
        if not isinstance(answers, dict) or not answers:
            return None
        return {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                "updatedInput": {**tool_input, "answers": {str(key): str(value) for key, value in answers.items()}}}
    if choice.get("choice") == "approve":
        return {"hookEventName": "PreToolUse", "permissionDecision": "allow", "updatedInput": tool_input}
    if choice.get("choice") == "keep":
        note = str(choice.get("message", "")).strip()[:1000]
        return {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                "permissionDecisionReason": "The user chose 'No, keep planning' on their phone (Iris)."
                + (f" Their feedback: {note}" if note else " Keep planning and ask what to change.")}
    return None


def read_event():
    """The event on stdin. Claude Code writes UTF-8; Python would read it as the Windows code page, which turned Tamil
    and box-drawing text into characters that made the server's status page fail (2026-12-28: the phone couldn't
    connect)."""
    text = sys.stdin.buffer.read().decode("utf-8-sig", errors="replace")
    # An emoji cut in half ("\\ud83d" alone) is valid JSON but can't be sent on either.
    return json.loads(re.sub(r"[\ud800-\udfff]", "\ufffd", json.dumps(json.loads(text or "{}"), ensure_ascii=False)))


def main():
    if os.environ.get("JARVIS_HOOK_OFF") == "1":
        return 0  # a throwaway test session (Iris capturing what Claude's dialogs look like): not shown anywhere
    try:
        event = read_event()
        if not isinstance(event, dict):
            return 0
        if "--agent=codex" in sys.argv:
            # Codex (OpenAI) uses the same PermissionRequest hook contract; it has no Claude status to record.
            if event.get("hook_event_name") == "PermissionRequest":
                choice = ask_phone(event, agent="Codex")
                decision = permission_decision(event, choice) if choice else None
                if decision:
                    emit({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}})
            return 0
        if event.get("hook_event_name") == "PermissionRequest":
            tool = str(event.get("tool_name", ""))
            if tool in ("AskUserQuestion", "ExitPlanMode"):
                return 0  # asked on the phone from PreToolUse (with its answers), not as a plain permission
            update({**event, "hook_event_name": "Notification", "message": f"Claude needs your permission to use {tool}"})
            choice = ask_phone(event)
            decision = permission_decision(event, choice) if choice else None
            if decision:
                update({**event, "hook_event_name": "PreToolUse"})  # back to working
                emit({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}})
            return 0
        if event.get("hook_event_name") == "PreToolUse" and event.get("tool_name") in ("AskUserQuestion", "ExitPlanMode") \
                and "--questions" in sys.argv:
            # Claude's multiple-choice question or plan approval: the same choices on the phone; the answer goes back
            # as allow + updatedInput (the documented way). No answer: the terminal asks as usual.
            # Only from the hook entry registered with --questions and a long timeout: the general PreToolUse entry
            # has 5 s (status only), and Claude Code kills a hook at its timeout, losing the phone's answer.
            kind = "question" if event.get("tool_name") == "AskUserQuestion" else "plan"
            update(event)  # "needs you"
            choice = ask_phone(event, kind=kind)
            output = tool_answer(event, choice, kind) if choice else None
            if output:
                update({**event, "hook_event_name": "PreToolUse", "tool_name": "phone answer"})  # back to working
                emit({"hookSpecificOutput": output})
            return 0
        if not event.get("agent_id") and (event.get("hook_event_name") in ("UserPromptSubmit", "Stop") or (
                event.get("hook_event_name") == "PreToolUse" and event.get("tool_name") not in ("AskUserQuestion", "ExitPlanMode"))):
            # (a subagent's tool call carries agent_id: its session's question may still be on screen)
            clear_screen_prompts(event.get("session_id"))  # answered (at the PC or by Iris) or abandoned
        if event.get("hook_event_name") == "StopFailure":
            # The turn ended on an API error ("Server error mid-response", 429 ...). Claude Code ignores this hook's
            # output, so Iris's server sends the retry in the session's tab (jarvis_core/claude_retry.py).
            note_failure(event)
            update(event)
            return 0
        if event.get("hook_event_name") == "Stop":
            (RETRIES / f"{safe_name(event.get('session_id', ''))}.json").unlink(missing_ok=True)  # finished fine
            message = take_inbox(event.get("session_id", ""))
            if message:
                # Official Stop-hook control: Claude does not stop and continues with this instruction.
                update({**event, "hook_event_name": "UserPromptSubmit", "prompt": message})
                deliver(event, message)
                return 0
        update(event)
    except Exception:  # noqa: BLE001 - a status hook must never interfere with Claude Code
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
