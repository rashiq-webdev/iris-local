"""Answer a Claude Code question on the PC from the phone, by screen control: like the user at the PC.

When Claude asks a multiple-choice question (AskUserQuestion), claude_code_hook.py records it (mode "screen") and the
terminal shows its own dialog straight away. The phone shows the same questions and options; the user's picks come
here, and Iris enters them in that session's tab in the Claude app: the option numbers, the next question, then
"Submit answers". Every key is bound to what is on screen: before each key the dialog, the question and the options
are read back and checked, and after it the expected change must be seen, otherwise Iris stops and says why.
Never Esc, never a blind Enter.

Dialog layout (captured 2026-11-26, tests/fixtures/claude_question_screens.json):
    ← ☐ Test ☐ Test 2 ✔ Submit →
    │ <question>
    ❯ 1. [ ] Alpha          multi-select: a number ticks / unticks
      4. [ ] Type something
      5. Chat about this
    Enter to select · Tab/Arrow keys to navigate · Esc to cancel
    ...
    Review your answers  → <answers>   ❯ 1. Submit answers  2. Cancel
"""
from dataclasses import dataclass, field
from pathlib import Path
import re
import time
from .branding import ASSISTANT_NAME

# The dialog's last line: "Enter to select · Tab/Arrow keys to navigate · Esc to cancel"; since Claude Code 2.1.358
# "↑/↓ to navigate · enter to select · esc to cancel", or "… space to toggle …" where several can be ticked (2026-12-29).
FOOTER = re.compile(r"to navigate.*(?:enter to select|space to toggle)|enter to select.*to navigate", re.I)
RULE = "────"
CONFIRM = re.compile(r"enter to confirm", re.I)     # one tick-several question: the cursor stands on its "Submit"
ON_SUBMIT = re.compile(r"^\s*❯\s+Submit\s*$")
STILL_OPEN = re.compile(r"esc to cancel", re.I)     # ends every dialog, known or not
OPTION = re.compile(r"^\s*(❯)?\s*(\d+)\.\s+(?:\[(.)\]\s+)?(.+?)\s*$")
OWN_ANSWER = ("type something", "type something.", "type something else")
NOT_ANSWERS = ("chat about this",)
STEP_WAIT = 0.25
SETTLE_TRIES = 12  # re-reads (x STEP_WAIT) for the screen to show a key's effect

# One screen-control action at a time (shared with typing messages into sessions: tools_misc.claude_terminal_type).
from .screen_lock import LOCK as SCREEN_LOCK  # noqa: E402,F401 - one lock for all on-screen typing (v2 3.5)


from .claude_tab import StopAnswering  # noqa: E402 - the screen wasn't as expected: nothing more is pressed


def _norm(text):
    return " ".join(str(text).replace("│", " ").split()).casefold()


@dataclass
class Screen:
    kind: str = "none"           # "question", "review", "confirm" (on "Submit"), "unknown" (some dialog) or "none"
    text: str = ""               # the dialog's words, normalized (question text may wrap over lines)
    options: dict = field(default_factory=dict)   # label (normalized) -> number
    ticked: set = field(default_factory=set)      # labels ticked (multi-select)
    multi: bool = False
    own_number: int = 0          # "Type something"
    review: dict = field(default_factory=dict)    # question (normalized) -> answer text (review screen)
    submit_number: int = 0
    blocks: dict = field(default_factory=dict)    # number -> the option's words with the lines under it (normalized)


def parse(lines):
    """What the dialog at the bottom of the terminal shows (pure: lines in, Screen out)."""
    lines = [str(line) for line in lines][-60:]  # the dialog is at the bottom; older text above never counts
    joined = "\n".join(lines)
    if "Review your answers" in joined and "submit answers" in joined.casefold():
        start = max(index for index, line in enumerate(lines) if "Review your answers" in line)
        screen = Screen(kind="review", text=_norm(" ".join(lines[start:])))
        question = None
        for line in lines[start + 1:]:
            stripped = line.replace("│", " ").strip()
            if stripped.startswith("●"):
                question = _norm(stripped[1:])
            elif stripped.startswith("→") and question is not None:
                screen.review[question] = stripped[1:].strip()
                question = None
            elif question is not None and stripped and not OPTION.match(line):
                question = _norm(question + " " + stripped)  # a wrapped question
            found = OPTION.match(line)
            if found and _norm(found.group(4)) == "submit answers":
                screen.submit_number = int(found.group(2))
        return screen
    footers = [index for index, line in enumerate(lines) if FOOTER.search(line)]
    end = [line for line in lines if line.strip()][-8:]
    if any(CONFIRM.search(line) for line in end) and any(ON_SUBMIT.match(line) for line in end):
        return Screen(kind="confirm", text=_norm(" ".join(lines)))
    if not footers or not any(FOOTER.search(line) for line in end):
        # Not a question; but never "nothing is waiting" while some dialog is open (its answer would count as sent).
        return Screen(kind="unknown" if any(STILL_OPEN.search(line) for line in end) else "none")
    footer = footers[-1]
    # The dialog starts at its question tabs ("← ☐ Test ☐ Test 2 ✔ Submit →", until 2.1.357) or, without them, at the
    # last rule that has option 1 below it. Never at an older rule: a numbered list in Claude's text above isn't an option.
    tabs = [index for index in range(footer) if lines[index].lstrip().startswith("←")]
    if tabs:
        top = tabs[-1]
    else:
        ones = [index for index in range(footer) if (found := OPTION.match(lines[index])) and found.group(2) == "1"]
        rules = [index for index in range(ones[-1] if ones else footer) if lines[index].lstrip().startswith(RULE)]
        top = rules[-1] if rules else 0
    body = lines[top:footer]
    first_option = next((index for index, line in enumerate(body) if OPTION.match(line)), len(body))
    # The question's own words only: between the tabs line and the first option (it may wrap over lines).
    words = [line for line in body[1 if tabs else 0:first_option] if not line.lstrip().startswith(RULE)]
    offered = [_norm(found.group(4)) for line in body if (found := OPTION.match(line))]
    if offered == ["submit answers", "cancel"]:
        return _review(body, first_option)
    screen = Screen(kind="question", text=_norm(" ".join(words)))
    number = 0
    for line in body:
        found = OPTION.match(line)
        if not found:
            if number and line.strip():
                screen.blocks[number] += " " + _norm(line)
            continue
        number, box, label = int(found.group(2)), found.group(3), _norm(found.group(4))
        screen.blocks[number] = label
        if label in OWN_ANSWER:
            screen.own_number = number
            screen.multi = screen.multi or box is not None
            continue
        if label in NOT_ANSWERS:
            continue
        screen.options[label] = number
        if box is not None:
            screen.multi = True
            if box.strip():
                screen.ticked.add(label)
    return screen


REVIEW_ROW = re.compile(r"^\s{0,4}(\S.*?):\s{2,}(\S.*)$")


def _review(body, first_option):
    """The check-your-answers page since Claude Code 2.1.358: "  Fruits:  Apple, Plum", by each question's short name."""
    screen, name = Screen(kind="review", text=_norm(" ".join(body))), None
    for line in body[1:first_option]:
        found = REVIEW_ROW.match(line)
        if found:
            name = _norm(found.group(1))
            # two questions with the same short name can't be told apart: neither counts as shown
            screen.review[name] = None if name in screen.review else found.group(2).strip()
        elif name and screen.review[name] and line.strip():
            screen.review[name] += " " + line.strip()      # a long answer goes on in the next line
    for line in body[first_option:]:
        found = OPTION.match(line)
        if found and _norm(found.group(4)) == "submit answers":
            screen.submit_number = int(found.group(2))
    return screen


def fit(screen, labels):
    """Name the options by the recorded labels when a long one wrapped over lines (its description follows it there). Every
    label must belong to exactly one option, else the screen is left as it is and won't match."""
    if screen.kind != "question" or set(screen.options) == labels or len(screen.options) != len(labels):
        return screen
    named = {}
    for shown, number in screen.options.items():
        longest = max((label for label in labels if screen.blocks[number].startswith(label)), key=len, default="")
        if not longest or longest in named or not longest.startswith(shown):
            return screen
        named[longest] = (number, shown in screen.ticked)
    screen.options = {label: number for label, (number, _) in named.items()}
    screen.ticked = {label for label, (_, ticked) in named.items() if ticked}
    return screen


def answer_questions(questions, picks, read, press, type_text):
    """Enter the user's picks in the dialog. questions: the recorded questions (question, options, multiSelect);
    picks: {question: [labels] or [own words]}. read() -> current lines; press(key) sends one key ("1", "{RIGHT}",
    "{ENTER}"); type_text(text) types words. Raises StopAnswering with a reason when the screen isn't as expected."""

    labels = set()

    def settle(check, what):
        for _ in range(SETTLE_TRIES):
            time.sleep(STEP_WAIT)
            screen = fit(parse(read()), labels)
            if check(screen):
                return screen
        raise StopAnswering(f"Stopped: {what} didn't happen on the PC screen")

    for index, item in enumerate(questions):
        question = _norm(item.get("question", ""))
        labels = {_norm(option.get("label", "")) for option in item.get("options") or []}
        wanted = [str(pick) for pick in picks.get(item.get("question", ""), [])]
        screen = fit(parse(read()), labels)
        if screen.kind != "question" or question not in screen.text:
            raise StopAnswering("Stopped: Claude's question isn't showing in that session any more"
                                if screen.kind == "none" else "Stopped: a different question is showing on the PC"
                                if screen.kind != "unknown" else
                                f"Stopped: {ASSISTANT_NAME} doesn't recognise what Claude shows on the PC; answer it there")
        if set(screen.options) != labels:
            raise StopAnswering("Stopped: the options on the PC don't match the ones on your phone")
        last = index == len(questions) - 1
        own = [pick for pick in wanted if _norm(pick) not in labels]
        chosen = {_norm(pick) for pick in wanted if _norm(pick) in labels}
        if own and (len(own) > 1 or chosen or not screen.own_number):
            raise StopAnswering("Stopped: your own answer can't be entered with that question")
        if own:
            # "Type something": select it, type the words, Enter (checked: the words must show first).
            press(str(screen.own_number))
            text = own[0]
            settle(lambda s: True, "selecting 'Type something'")
            type_text(text)
            settle(lambda s: _norm(text)[:40] in _norm(" ".join(read())), "typing your answer")
            press("{ENTER}")
        elif screen.multi:
            for label in sorted(chosen ^ screen.ticked):  # toggle only the differences
                number = screen.options[label]
                before = label in screen.ticked
                press(str(number))
                screen = settle(lambda s, label=label, before=before: (label in s.ticked) != before,
                                f"ticking '{label}'")
            if screen.ticked != chosen:
                raise StopAnswering("Stopped: the ticks on the PC don't match your picks")
            press("{RIGHT}")  # to the next question (or the review)
        else:
            if len(chosen) != 1:
                raise StopAnswering("Stopped: pick one answer")
            press(str(screen.options[next(iter(chosen))]))
        if not last:
            following = _norm(questions[index + 1].get("question", ""))
            settle(lambda s: s.kind == "question" and following in s.text, "moving to the next question")
    # One question can be sent straight away; several end on "Review your answers".
    screen = settle(lambda s: s.kind in ("review", "confirm", "none") or (s.kind == "question" and len(questions) == 1
                                                                and _norm(questions[0]["question"]) not in s.text),
                    "the review of your answers")
    if screen.kind == "confirm":
        press("{ENTER}")
        settle(lambda s: s.kind == "none", "sending the answer")
    if screen.kind == "review":
        for item in questions:
            shown = screen.review.get(_norm(item.get("question", ""))) or screen.review.get(_norm(item.get("header", "")))
            wanted = {_norm(pick) for pick in picks.get(item.get("question", ""), [])}
            if shown is None or {_norm(part) for part in shown.split(",")} != wanted and _norm(shown) not in wanted:
                raise StopAnswering("Stopped before sending: the PC shows different answers than you picked")
        if not screen.submit_number:
            raise StopAnswering("Stopped: 'Submit answers' isn't showing")
        press(str(screen.submit_number))
        settle(lambda s: s.kind == "none", "sending the answers")
    return {"ok": True}


# ------------------------------------------------------------------ permission and plan dialogs ----------------------
# Captured 2026-11-26 (tests/fixtures/claude_choice_screens.json):
#     PowerShell command / <description> / <command> / Do you want to proceed?
#     ❯ 1. Yes   2. Yes, and always allow access to … from this project   3. No      Esc to cancel · Tab to amend
#     Claude has written up a plan and is ready to execute. Would you like to proceed?
#     ❯ 1. Yes, and use auto mode   2. Yes, manually approve edits   3. Tell Claude what to change
PROCEED = ("do you want to proceed?", "would you like to proceed?", "do you want to make this edit",
           "do you want to create", "do you want to allow")


def parse_choice(lines):
    """A permission or plan dialog at the bottom: (its text, {number: label}) or None."""
    lines = [str(line) for line in lines][-60:]
    asks = [index for index, line in enumerate(lines) if any(word in _norm(line) for word in PROCEED)]
    if not asks:
        return None
    ask = asks[-1]
    options = {}
    for line in lines[ask + 1:]:
        found = OPTION.match(line)
        if found:
            options[int(found.group(2))] = _norm(found.group(4))
    if not options:
        return None
    rules = [index for index in range(ask) if lines[index].startswith("────")]
    top = rules[-1] if rules else max(0, ask - 25)
    return _norm(" ".join(lines[top:ask + 1])), options


DASHED = "╌"  # the rules around the command in a permission dialog
PLAN_FILE = re.compile(r"(~[\\/]\.claude[\\/]plans[\\/][\w.-]+\.md)")
FILE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit", "Read")


def _squash(text):
    """Text without any whitespace: the same command compares equal however the terminal wrapped it."""
    return re.sub(r"\s+", "", str(text or ""))


def dialog_command(lines):
    """The command a permission dialog shows (between its two dashed rules, above "Do you want to proceed?"), or
    None when this dialog has no command block (file edits)."""
    lines = [str(line) for line in lines][-60:]
    asks = [index for index, line in enumerate(lines) if any(word in _norm(line) for word in PROCEED)]
    if not asks:
        return None
    rules = [index for index in range(asks[-1]) if lines[index].strip().startswith(DASHED)]
    if len(rules) < 2:
        return None
    return " ".join(line.strip() for line in lines[rules[-2] + 1:rules[-1]])


def check_exact_action(record, lines, dialog_text):
    """The phone's answer is for exactly the action the dialog shows (v2 2.7, finding H5): a command must match the
    recorded one character for character (line wrapping aside); a file edit must name the file in the dialog itself.
    Before, the first 30 characters anywhere in the last 60 lines were enough ("… main" approved "… main --force")."""
    from pathlib import PureWindowsPath

    action = str(record.get("action", ""))
    detail = str(record.get("exact") or (action.split(":", 1)[1] if ":" in action else action)).strip()
    shown = dialog_command(lines)
    ask = next((line for line in reversed(lines[-60:]) if any(word in _norm(line) for word in PROCEED)), "")
    # "Do you want to create hello.txt?" has the file's new text between the dashed rules (2.1.358), not a command.
    about_file = record.get("tool") in FILE_TOOLS and _norm(PureWindowsPath(detail).name) in _norm(ask)
    if shown is not None and not about_file:
        if not detail or _squash(shown) != _squash(detail):
            raise StopAnswering("Stopped: the PC is asking about a different command than your phone showed")
        return
    name = _norm(PureWindowsPath(detail).name) if record.get("tool") in FILE_TOOLS else ""
    if not name or name not in dialog_text:
        raise StopAnswering("Stopped: the PC is asking about something else than your phone showed")


def check_plan_unchanged(record, lines):
    """A plan approval only stands for the plan the user was shown: refused when the plan file on screen was changed
    after the phone asked (Claude revised it), or can't be found."""
    found = [match.group(1) for line in lines[-60:] for match in PLAN_FILE.finditer(line)]
    asked = float(record.get("created_ts") or 0)
    if not found or not asked:
        raise StopAnswering("Stopped: couldn't check that it's the same plan; answer it on the PC")
    path = Path.home() / found[-1][2:].replace("\\", "/")
    try:
        changed = path.stat().st_mtime
    except OSError:
        raise StopAnswering("Stopped: couldn't check that it's the same plan; answer it on the PC") from None
    if changed > asked + 2:
        raise StopAnswering("Stopped: Claude changed the plan after your phone showed it")


# Which on-screen option each phone choice means (matched by its words, never by position).
CHOICE_WORDS = {
    "allow": lambda label: label == "yes",
    # Never "Yes, and switch to auto mode …" (2.1.358): that allows far more than the rule the phone showed.
    "always": lambda label: label.startswith(("yes, and", "yes, allow")) and "manually" not in label and "auto mode" not in label,
    "deny": lambda label: label == "no" or label.startswith("no,") or label.startswith("no "),
    "yes_auto": lambda label: label.startswith("yes") and "manually" not in label and "clear context" not in label,
    "yes_manual": lambda label: "manually approve" in label,
    "change": lambda label: "tell claude what to change" in label or label == "no" or label.startswith("no,"),
}


def answer_choice(record, choice, message, read, press, type_text):
    """Pick the user's option in a permission / plan dialog: only after checking it is this request's dialog (its
    command or plan is on screen), and only an option whose words mean that choice. A typed note goes after
    "Tell Claude what to change", or (with No) as the next message. Raises StopAnswering otherwise."""
    def settle(check, what):
        for _ in range(SETTLE_TRIES):
            time.sleep(STEP_WAIT)
            lines = read()
            if check(lines):
                return lines
        raise StopAnswering(f"Stopped: {what} didn't happen on the PC screen")

    lines = read()
    found = parse_choice(lines)
    if found is None:
        raise StopAnswering("Stopped: that prompt isn't showing in the session any more")
    text, options = found
    if record.get("kind") == "plan":
        if "plan" not in text and "proceed" not in text:
            raise StopAnswering("Stopped: a different prompt is showing on the PC")
        if choice in ("yes_auto", "yes_manual"):  # running the plan: only the plan the phone showed
            check_plan_unchanged(record, lines)
    else:
        check_exact_action(record, lines, text)
    key = "always" if choice.startswith("always") else choice
    matcher = CHOICE_WORDS.get(key)
    numbers = [number for number, label in options.items() if matcher and matcher(label)]
    if key == "yes_auto":
        numbers = numbers[:1]  # the first "Yes" (its wording changes with the mode: auto mode / auto-accept edits)
    if len(numbers) != 1:
        raise StopAnswering("Stopped: that choice isn't offered on the PC (answer it there)")
    press(str(numbers[0]))
    note = " ".join(str(message or "").split())
    if key == "change" and note:
        # The option takes your words right there; they must show before Enter.
        settle(lambda lines: True, "selecting it")
        type_text(note)
        settle(lambda lines: _norm(note)[:40] in _norm(" ".join(lines[-60:])), "typing your note")
        press("{ENTER}")
    settle(lambda lines: parse_choice(lines) is None, "closing the prompt")
    if key == "deny" and note:
        # After "No", Claude waits for what to do instead: the note is the next message.
        type_text(note)
        settle(lambda lines: _norm(note)[:40] in _norm(" ".join(lines[-60:])), "typing your note")
        press("{ENTER}")
    return {"ok": True}


# ------------------------------------------------------------------ the Claude app on this PC ----------------------

TITLE = re.compile(r'"type":"(custom-title|ai-title)","(?:customTitle|aiTitle)":"((?:[^"\\]|\\.)*)"')


def session_titles(transcript, listed_name=""):
    """Names this session's tab may show: its custom title (/rename), its generated title (the tab shows it: the
    name in `claude agents` is often a folder-based one like "alex-e6"), and that listed name."""
    import json
    from pathlib import Path

    names = {listed_name} if listed_name else set()
    try:
        path = Path(transcript)
        if path.suffix == ".jsonl" and path.is_file() and ".claude" in path.parts:
            with path.open("rb") as stream:
                stream.seek(max(0, path.stat().st_size - 4_000_000))
                tail = stream.read().decode("utf-8", errors="replace")
            latest = {}
            for kind, value in TITLE.findall(tail):
                latest[kind] = json.loads(f'"{value}"')
            names.update(value for value in latest.values() if value)
    except (OSError, ValueError):
        pass
    return {name for name in names if name.strip()}


def _session_tab(names):
    """The Claude app and the Terminal tab whose title is exactly one of this session's names (no guessing)."""
    from . import tools_desktop as desk
    from . import tools_misc

    hwnd = tools_misc.claude_app_window()
    if not hwnd:
        raise StopAnswering("The Claude app isn't open on the PC")
    root = desk._uia(hwnd)
    tabs = []
    for element in root.descendants(control_type="TabItem"):
        found = tools_misc.TERMINAL_TAB.match(element.element_info.name or "")
        if found and not found.group(1).isalnum():
            tabs.append((element, found.group(2)))
    wanted = {_norm(name) for name in names}
    mine = [tab for tab in tabs if _norm(tab[1]) in wanted]
    if len(mine) != 1:
        raise StopAnswering("That session's tab isn't open in the Claude app's Terminal panel"
                            if not mine else "Two tabs have that session's name: answer it at the PC")
    selected = next((tab[0] for tab in tabs if tab[0].iface_selection_item.CurrentIsSelected), None)
    return hwnd, mine[0][0], selected


def show_tab(hwnd, tab):
    """Bring this Terminal tab into the panel by clicking it, like the user (2026-11-26: UI Automation's Select()
    marks the tab selected but the panel kept showing the old session). Waits until the panel's text changes; if it
    doesn't within a moment, the tab was already the one showing."""
    try:
        _, before = _terminal_lines(hwnd)
    except StopAnswering:
        before = None
    tab.click_input()
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        time.sleep(0.15)
        try:
            _, now = _terminal_lines(hwnd)
        except StopAnswering:
            continue
        if before is None or now[-25:] != before[-25:]:
            break
    time.sleep(0.2)


def _terminal_lines(hwnd):
    from . import tools_desktop as desk

    outputs = [element for element in desk._uia(hwnd).descendants(control_type="Group")
               if (element.element_info.name or "") == "Terminal output"]
    if not outputs:
        raise StopAnswering("The Claude app's terminal panel isn't showing")
    return outputs[0], [item.element_info.name or "" for item in outputs[0].descendants(control_type="ListItem")]


def answer_on_screen(record, decision):
    """Enter the phone's answer (a question's picks, or a permission / plan choice) in its session's tab, then return
    to the tab that was showing.
    Refuses (StopAnswering) when Iris is paused, the PC is locked, or another Windows account is on screen."""
    from . import sessions, state
    from . import tools_misc
    from .tools_system import is_locked

    if state.paused():
        raise StopAnswering(f"{ASSISTANT_NAME} is paused")
    if sessions.remote_session() is not None:
        raise StopAnswering("Another Windows account is on screen: answer it at the PC")
    if is_locked():
        raise StopAnswering("The PC is locked: unlock it first")
    rows = [row for row in tools_misc.claude_code_sessions() if row["session_id"] == record.get("session")]
    if not rows or rows[0]["state"] == "closed":
        raise StopAnswering("That Claude session isn't running any more")
    names = session_titles(record.get("transcript", ""), rows[0].get("name") or "")
    if not names:
        raise StopAnswering("Couldn't tell which tab that Claude session is in: answer it at the PC")
    from . import claude_tab

    with claude_tab.open_tab(names) as tab:  # exact tab, screen lock, checked before every key, tab restored
        if record.get("kind") == "question":
            result = answer_questions(record.get("questions") or [], decision["picks"], tab.read, tab.press,
                                      tab.type_text)
        else:
            result = answer_choice(record, str(decision.get("choice", "")), decision.get("message", ""),
                                   tab.read, tab.press, tab.type_text)
    state.audit("claude_code", f"answered_{record.get('kind', 'question')}_on_screen",
                {"session": record.get("session", "")[:8]})
    return result
