"""Typing into a Claude Code session's tab, wherever it is open: one implementation (Jarvis 2.0 3.5, B7).

Claude Code sessions run in tabs of the Claude desktop app's Terminal panel, or in Windows Terminal (2026-11-27: the
owner moved sessions there and the retry kept saying "the Claude app isn't open"). Both show the session's title in
its tab, after Claude Code's status mark (✳ idle, a spinner while working). Every open tab, in every host, is looked
at; exactly one must carry one of this session's titles (two matches = ask the user, never guess).

Three things type there, all through open_tab with the same checks:
  - answering Claude's questions, permissions and plans from the phone (agent_prompts.answer_on_screen),
  - the automatic "continue" after an API error (claude_retry),
  - sending the user's message to a session (tools_misc.claude_terminal_type).

  with claude_tab.open_tab(names) as tab:    # exact tab title, the one screen lock, its window in front, tab shown
      tab.read()                             # the terminal's lines
      tab.press("1") / tab.type_text("…")    # each key: the window still in front and this tab still selected
      tab.submit("…")                        # type, wait until it shows in the prompt box, then Enter
                                             # afterwards: the tab the user was on is selected again
"""
from contextlib import contextmanager
import ctypes
from pathlib import Path
import re
import time

from .screen_lock import LOCK
from .branding import ASSISTANT_NAME


class StopAnswering(RuntimeError):
    """Refused or stopped before (or while) typing; nothing more is typed. The message says why, for the phone."""


def transcript_of(session_id):
    """The session's transcript file (~/.claude/projects/<folder>/<id>.jsonl), or "" when there isn't one."""
    if not re.fullmatch(r"[0-9a-fA-F-]{8,64}", str(session_id or "")):
        return ""
    found = sorted((Path.home() / ".claude" / "projects").glob(f"*/{session_id}.jsonl"),
                   key=lambda path: path.stat().st_mtime)
    return str(found[-1]) if found else ""


def names_for(session_id, listed_name="", transcript=""):
    """The titles this session's tab may show (exact matches only)."""
    from .agent_prompts import session_titles

    return session_titles(transcript or transcript_of(session_id), listed_name)


def _squash(text):
    return re.sub(r"\s+", "", str(text or ""))


def _norm(text):
    from .agent_prompts import _norm as norm

    return norm(text)


# A Windows Terminal tab running Claude Code: its status mark, then the session title ("◑ Jarvis live microphone").
# A tab without the mark (a plain PowerShell) is never matched, so text never lands in a shell.
WT_TAB = re.compile(r"^(\S) (.+)$")


class Host:
    """One place tabs live (the Claude app's Terminal panel, or one Windows Terminal window)."""
    kind = ""

    def __init__(self, hwnd):
        self.hwnd = hwnd

    def tabs(self):
        """[(tab element, session title)] for the tabs running Claude Code."""
        raise NotImplementedError

    def lines(self):
        raise NotImplementedError

    def show(self, tab):
        """Select the tab by clicking it (like the user) and wait until the terminal shows it."""
        try:
            before = self.lines()
        except StopAnswering:
            before = None
        tab.click_input()
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            time.sleep(0.15)
            try:
                now = self.lines()
            except StopAnswering:
                continue
            if before is None or now[-25:] != before[-25:]:
                break
        time.sleep(0.2)

    def output(self):
        raise NotImplementedError

    def selected(self):
        for tab, _ in self.tabs():
            try:
                if tab.iface_selection_item.CurrentIsSelected:
                    return tab
            except Exception:  # noqa: BLE001
                continue
        return None


class ClaudeApp(Host):
    kind = "the Claude app"

    def tabs(self):
        from . import tools_desktop as desk
        from . import tools_misc

        found = []
        for element in desk._uia(self.hwnd).descendants(control_type="TabItem"):
            match = tools_misc.TERMINAL_TAB.match(element.element_info.name or "")
            if match and not match.group(1).isalnum():
                found.append((element, match.group(2)))
        return found

    def output(self):
        from . import tools_desktop as desk

        outputs = [element for element in desk._uia(self.hwnd).descendants(control_type="Group")
                   if (element.element_info.name or "") == "Terminal output"]
        if not outputs:
            raise StopAnswering("The Claude app's terminal panel isn't showing")
        return outputs[0]

    def lines(self):
        return [item.element_info.name or "" for item in self.output().descendants(control_type="ListItem")]


class WindowsTerminal(Host):
    kind = "Windows Terminal"

    def tabs(self):
        from . import tools_desktop as desk

        found = []
        for element in desk._uia(self.hwnd).descendants(control_type="TabItem"):
            match = WT_TAB.match((element.element_info.name or "").strip())
            if match and not match.group(1).isalnum():
                found.append((element, match.group(2)))
        return found

    def output(self):
        from . import tools_desktop as desk

        controls = [element for element in desk._uia(self.hwnd).descendants(control_type="Text")
                    if "TermControl" in (element.element_info.class_name or "")]
        visible = [element for element in controls if element.is_visible()] or controls
        if not visible:
            raise StopAnswering("Windows Terminal's text isn't readable")
        return visible[0]

    def lines(self):
        text = self.output().iface_text.DocumentRange.GetText(-1)
        lines = [line.replace("\xa0", " ").rstrip() for line in text.splitlines()]
        while lines and not lines[-1].strip():
            lines.pop()
        return lines


def hosts():
    """Every place a Claude Code tab may be open now."""
    from . import tools_desktop as desk
    from . import tools_misc

    found = []
    app = tools_misc.claude_app_window()
    if app:
        found.append(ClaudeApp(app))
    for hwnd in desk.windows():
        try:
            if desk._process_name(desk._pid(hwnd)) == "windowsterminal.exe":
                found.append(WindowsTerminal(hwnd))
        except Exception:  # noqa: BLE001 - windows come and go
            continue
    return found


def find(names):
    """(host, tab element) of the one tab whose title is exactly one of this session's names."""
    wanted = {_norm(name) for name in names}
    mine = []
    for host in hosts():
        try:
            mine += [(host, tab) for tab, title in host.tabs() if _norm(title) in wanted]
        except Exception:  # noqa: BLE001 - a window closing while it is read
            continue
    if not mine:
        raise StopAnswering("That session's tab isn't open in the Claude app or Windows Terminal")
    if len(mine) > 1:
        raise StopAnswering("Two tabs have that session's name: answer it at the PC")
    return mine[0]


class Tab:
    def __init__(self, host, element):
        self.host, self.element = host, element
        self.hwnd = host.hwnd

    def read(self):
        return self.host.lines()

    def checked(self):
        """Before every key: the window is still in front and this session's tab is still the selected one."""
        if ctypes.windll.user32.GetForegroundWindow() != self.hwnd:
            raise StopAnswering("Stopped: another window came to the front on the PC")
        if not self.element.iface_selection_item.CurrentIsSelected:
            raise StopAnswering("Stopped: a different tab was selected on the PC")

    def press(self, key):
        from pywinauto.keyboard import send_keys

        self.checked()
        send_keys(key, pause=0.02)

    def type_text(self, text):
        from . import tools_desktop as desk

        self.checked()
        desk.unicode_type(" ".join(str(text).split()))  # one line: a newline would send early

    def submit(self, text, wait=4.0):
        """Type a message into the prompt box, wait until the terminal shows it, then press Enter."""
        self.type_text(text)
        wanted = _squash(" ".join(str(text).split()))[:30]
        deadline = time.monotonic() + wait
        while True:
            time.sleep(0.3)
            if wanted in _squash(" ".join(self.read()[-12:])):
                break
            if time.monotonic() > deadline:
                raise StopAnswering("Stopped: the message didn't appear in the prompt box (not sent)")
        self.press("{ENTER}")


@contextmanager
def open_tab(names, lock_wait=30.0):
    """The session's tab, ready for typing (see the module docstring). Raises StopAnswering if it can't be used."""
    from . import tools_desktop as desk

    if not names:
        raise StopAnswering("Couldn't tell which tab that Claude session is in: do it at the PC")
    if not LOCK.acquire(timeout=lock_wait):
        raise StopAnswering(f"{ASSISTANT_NAME} is already typing on the PC; try again in a moment")
    try:
        host, element = find(names)
        previous = host.selected()
        if not desk._focus(host.hwnd):
            raise StopAnswering(f"Couldn't bring {host.kind} to the front")
        try:
            host.show(element)
            output = host.output()
            box = output.rectangle()
            output.click_input(coords=(box.width() // 2, max(10, box.height() - 40)))  # keyboard into the terminal
            time.sleep(0.2)
            tab = Tab(host, element)
            tab.checked()
            yield tab
        finally:
            if previous is not None and previous is not element:
                try:
                    previous.click_input()  # back to the tab the user was on
                except Exception:  # noqa: BLE001 - only a courtesy
                    pass
    finally:
        LOCK.release()
