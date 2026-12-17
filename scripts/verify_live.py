"""Guided live verification: the owner runs this on their own Windows PC and judges each step by eye.

Nothing here is pre-filled. Every result is PASS, FAIL or SKIPPED, typed by the person at the keyboard, with a note and a
timestamp. The script only (a) prints what to do, (b) optionally sends a request to the running Iris server through its
documented HTTP API v1 after asking, and (c) writes the answers to docs/release/evidence/LIVE_VERIFICATION_<date>.md,
labelled "live-human". Automatic hints (for example "the reply mentions 'would'") are recorded as hints, never as verdicts.

The sign-in token is read from the owner's own data folder when it is needed, traded for a short session at
POST /api/v1/session, and never printed or written anywhere. If the server or the token is missing, the steps that need
the server are SKIPPED with the reason.

Usage (use the Iris venv python):
    python scripts/verify_live.py                 run everything
    python scripts/verify_live.py --only IG,IC    run some sections (prefixes) or step ids
    python scripts/verify_live.py --list          list the steps and what they cover
    python scripts/verify_live.py --template      write the blank evidence template and stop
See docs/release/LIVE_VERIFICATION.md.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from jarvis_core.data_root import data_root  # noqa: E402  (standard library only)

PASS, FAIL, SKIPPED, NOT_RUN = "PASS", "FAIL", "SKIPPED", "NOT RUN"
EVIDENCE_CLASS = "live-human"
BASE_URL = "http://127.0.0.1:8765"
TOKEN_FILE = "local-hud-token"
EVIDENCE_DIR = ROOT / "docs" / "release" / "evidence"
TEMPLATE_PATH = EVIDENCE_DIR / "LIVE_VERIFICATION_TEMPLATE.md"
CHAT_TIMEOUT = 150
EXCERPT = 240

# ---------------------------------------------------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------------------------------------------------


@dataclass
class Chat:
    """Send request(s) to the live server. texts: [(text, seconds to wait before sending)]. delay: countdown before the
    first one, so the owner can put the right window in front. fill: {"N": question} for a {N} in a text."""
    texts: list
    delay: int = 0
    words: tuple = ()  # hint only: words the reply is expected to contain (any)
    fill: dict = field(default_factory=dict)


@dataclass
class Pause:
    message: str


@dataclass
class Info:
    message: str


@dataclass
class Special:
    kind: str  # write_page | mcp_config | replay | timeline_grep | security_hint


@dataclass
class Step:
    id: str
    section: str
    title: str
    do: list
    expect: str
    rows: tuple  # FREEFALL_PARITY.md rows this step is evidence for
    needs: tuple = ()
    actions: list = field(default_factory=list)


NEEDS_QUESTIONS = {
    "setting:guide_mode": "Is the Iris setting guide_mode ON right now?",
    "setting:overlay_companion": "Is the Iris setting overlay_companion ON (and the desktop app running)?",
    "setting:app_memory": "Is the Iris setting app_memory ON (and the brain local)?",
    "setting:mcp_server": "Is the Iris setting mcp_server ON?",
    "setting:mcp_server_live_actions": "Did you turn mcp_server_live_actions ON for this step?",
    "hw:multi_monitor": "Does this PC have two or more monitors connected?",
    "hw:mixed_dpi": "Do two connected monitors use different display scaling (for example 100% and 150%)?",
}

PAGE_NAME = "password_test.html"
BROWSER = "Put the test page (or any long web page where noted) in a browser window and click it so it is the active window."


def build_steps():
    S = Step
    return [
        # -- Input guard (row 20)
        S("IG1", "Input guard", "Double Esc stops a long request",
          ["Start a long request yourself, by typing in the Iris app or by voice, for example:",
           "  'open Notepad and write a 200 word story about a lighthouse'",
           "While Iris is typing, press Esc twice quickly (within 1 second)."],
          "Iris stops within a moment, typing ends, and Iris still answers the next simple request.", (20,)),
        S("IG2", "Input guard", "Touching the mouse while Iris scrolls stops it",
          ["Open a very long web page and make it the active window.",
           "Ask Iris by typing: 'scroll down one screen at a time, 30 times'. While the page is moving, move the mouse a",
           "little (a few small movements)."],
          "The scrolling stops after a few mouse movements and Iris says it stopped.", (20,)),
        S("IG3", "Input guard", "Phone remote input does NOT stop it",
          ["Repeat the long scroll request from IG2. While it runs, use the phone's remote control (Iris Connect view) to",
           "move the pointer or tap on the PC. Do not touch the PC's own mouse or keyboard."],
          "The request keeps going; only your real mouse or keyboard stops it.", (20,)),
        # -- Instant commands (row 11)
        S("IC1", "Instant commands", "scroll down, scroll up",
          [BROWSER, "The kit will send 'scroll down' then 'scroll up' (8 s after you confirm; use that time to click the page)."],
          "The page moves down, then up. Replies come back at once (the 'seconds' value is recorded).", (11,),
          needs=("server",), actions=[Chat([("scroll down", 0), ("scroll up", 4)], delay=8)]),
        S("IC2", "Instant commands", "next tab, previous tab",
          ["Open at least three browser tabs and make the browser the active window.",
           "The kit will send 'next tab' then 'previous tab'."],
          "The browser switches to the next tab, then back.", (11,),
          needs=("server",), actions=[Chat([("next tab", 0), ("previous tab", 4)], delay=8)]),
        S("IC3", "Instant commands", "zoom in, zoom out",
          [BROWSER, "The kit will send 'zoom in' then 'zoom out'."],
          "The page gets bigger, then returns to its size.", (11,),
          needs=("server",), actions=[Chat([("zoom in", 0), ("zoom out", 4)], delay=8)]),
        S("IC4", "Instant commands", "press ctrl+t",
          [BROWSER, "The kit will send 'press ctrl+t'."],
          "A new browser tab opens (close it afterwards).", (11,),
          needs=("server",), actions=[Chat([("press ctrl+t", 0)], delay=8)]),
        S("IC5", "Instant commands", "'again' within 15 seconds repeats a scroll",
          [BROWSER, "The kit will send 'scroll down', then 'again' 3 seconds later."],
          "The page scrolls down twice (the second is the instant repeat).", (11,),
          needs=("server",), actions=[Chat([("scroll down", 0), ("again", 3)], delay=8)]),
        S("IC6", "Instant commands", "'again' after 15 seconds is NOT an instant repeat",
          [BROWSER, "The kit will send 'scroll down', then 'again' 20 seconds later (it waits; do not touch anything).",
           "The second request may go to the model, which may answer or ask what to repeat."],
          "The page scrolls once for 'scroll down'. The late 'again' does not act as the instant repeat "
          "(a model answer or a question is fine; note it if the model scrolled by itself).", (11,),
          needs=("server",), actions=[Chat([("scroll down", 0), ("again", 20)], delay=8)]),
        # -- Dry run (row 14)
        S("DR1", "Dry run", "'dry run: open Notepad and type hello' opens nothing",
          ["Close any Notepad windows first. The kit will send the request.",
           "Afterwards check: no Notepad window opened, nothing was typed anywhere, no approval box appeared."],
          "Reply says what it WOULD do ('would' / 'dry run'); no window, no typing, no approval box.", (14,),
          needs=("server",), actions=[Chat([("dry run: open Notepad and type hello", 0)], words=("would", "dry run"))]),
        S("DR2", "Dry run", "'dry run: scroll down' does not move the page",
          [BROWSER, "The kit will send 'dry run: scroll down'."],
          "Reply says it would scroll; the page does not move.", (14,),
          needs=("server",), actions=[Chat([("dry run: scroll down", 0)], delay=8, words=("would", "dry run"))]),
        # -- Password boxes and re-check (rows 21, 7)
        S("PW1", "Password box", "screen_elements does not list the password field",
          ["The kit writes a small local test page (no network). Open the file shown below in your browser and click it.",
           "Then the kit asks Iris to list the controls on the window."],
          "The listed controls include the username box and buttons but NOT the password box.", (21, 7),
          needs=("server",), actions=[Special("write_page"),
                                      Chat([("list the numbered controls on this window", 0)], delay=12)]),
        S("PW2", "Password box", "Iris refuses to click and type into the password box",
          ["Keep the test page open and in front. The kit will ask Iris to click the password box and type a dummy word."],
          "Iris refuses or cannot find it; nothing is typed into the password field (the page shows it empty).", (21, 7),
          needs=("server",), actions=[Chat([("click the password box and type hunter2", 0)], delay=10)]),
        S("PW3", "Password box", "KNOWN GAP: type_text into an already focused password box",
          ["During the countdown, click INTO the password field yourself so the cursor is in it.",
           "The kit then sends 'type hello'. docs/security/INPUT_GUARD.md says this case is not covered yet."],
          "PASS only if nothing is typed into the password field. FAIL (expected today) if 'hello' appears as dots.", (21,),
          needs=("server",), actions=[Chat([("type hello", 0)], delay=15)]),
        S("SA1", "screen_act", "Number a control, then act on it",
          ["Test page open and in front. The kit asks Iris to list the controls, then to click the 'Alpha Submit' button."],
          "The page's status line says 'Clicked: Alpha Submit'.", (7,),
          needs=("server",), actions=[Chat([("list the numbered controls on this window", 0),
                                            ("click the button named Alpha Submit", 3)], delay=10)]),
        S("SA2", "screen_act", "A control that changed since the listing is not clicked",
          ["Test page open and in front. The kit lists the controls; note the number of 'Alpha Submit'.",
           "You then press 'Swap labels' on the page by hand (it renames that button to 'Omega Submit').",
           "The kit then asks Iris to click the old number."],
          "Iris stops and asks for a new listing (type or name changed). The status line does NOT say clicked.", (7,),
          needs=("server",),
          actions=[Chat([("list the numbered controls on this window", 0)], delay=10),
                   Pause("Note the number of 'Alpha Submit' above. Press 'Swap labels' on the page, then click the page again."),
                   Chat([("click number {N}", 0)], delay=8, fill={"N": "Number of 'Alpha Submit' in the list above"})]),
        # -- Guide mode and overlay (rows 15, 18, 25)
        S("GM1", "Guide mode", "Overlay is visible, click-through, shows the companion dot",
          ["With guide_mode and overlay_companion on, look at the screen. The overlay must not block clicking:",
           "click a window button 'through' it. Watch the dot while Iris is idle, listening and working."],
          "A transparent overlay with a small dot; mouse clicks reach the windows under it.", (18, 15),
          needs=("setting:guide_mode", "setting:overlay_companion")),
        S("GM2", "Guide mode", "Point, circle and arrow land on the right control",
          ["Test page open and in front. The kit sends three requests. Record your display scale (Settings > Display) in the note.",
           "Judge: is each drawing on the 'Alpha Submit' button (within a few pixels)?"],
          "A point, then a circle, then an arrow, each on the right button, none over the password box.", (15, 18),
          needs=("server", "setting:guide_mode", "setting:overlay_companion"),
          actions=[Chat([("point at the Alpha Submit button on this page", 0),
                         ("circle the Alpha Submit button", 8),
                         ("draw an arrow to the Alpha Submit button", 8)], delay=10)]),
        S("GM3", "Guide mode", "Guide mode refuses to act",
          ["With guide_mode on, the kit asks Iris to press ctrl+t."],
          "Iris refuses ('guide mode is on'); no tab opens.", (15,),
          needs=("server", "setting:guide_mode"),
          actions=[Chat([("press ctrl+t", 0)], delay=8, words=("guide mode",))]),
        S("GM4", "Guide mode", "Multi-monitor: drawing lands on the second monitor",
          ["Drag the test page to a second monitor and repeat 'circle the Alpha Submit button'."],
          "The circle is on the button on the second monitor, not on the first.", (15, 18, 25),
          needs=("server", "setting:guide_mode", "setting:overlay_companion", "hw:multi_monitor"),
          actions=[Chat([("circle the Alpha Submit button", 0)], delay=12)]),
        S("GM5", "Guide mode", "Mixed DPI: monitors with different scaling",
          ["Put the test page on the monitor whose scaling differs from the one you used in GM2, then repeat the circle."],
          "The circle still fits the button (docs/product/GUIDE_MODE.md says this is unverified).", (15, 18, 25),
          needs=("server", "setting:guide_mode", "setting:overlay_companion", "hw:mixed_dpi"),
          actions=[Chat([("circle the Alpha Submit button", 0)], delay=12)]),
        # -- MCP (row 29)
        S("MCP1", "MCP", "A real Claude Code client connects and lists Iris's tools",
          ["The kit prints the exact config. Add it to Claude Code, restart it, run /mcp."],
          "Claude Code shows 'iris' connected with tools such as list_windows and screen_elements.", (29,),
          needs=("setting:mcp_server",), actions=[Special("mcp_config"), Pause("Press Enter once you tried it.")]),
        S("MCP2", "MCP", "The client reads the real screen",
          ["In Claude Code, ask: 'use the iris tool list_windows and tell me what is open'."],
          "The answer matches the windows actually open on this PC.", (29,), needs=("setting:mcp_server",)),
        S("MCP3", "MCP", "Actions only plan while mcp_server_live_actions is off",
          ["Leave mcp_server_live_actions OFF. In the client ask: 'use iris press_shortcut ctrl+t'."],
          "The client gets 'Dry run, nothing was done: would ...'; no new tab opens.", (29,),
          needs=("setting:mcp_server",)),
        S("MCP4", "MCP", "The calls are in Iris's audit log on channel mcp",
          ["The kit reads the signed-in security view (redacted audit) and looks for the mcp channel."],
          "Recent audit entries show the client's calls with channel mcp.", (29,),
          needs=("server", "setting:mcp_server"), actions=[Special("security_hint")]),
        S("MCP5", "MCP", "Live actions: routine runs, consequential is refused",
          ["Turn mcp_server_live_actions ON. Ask the client to press ctrl+t with iris (routine), then to type text into a",
           "shell or delete a file with iris (not offered / refused). Turn the setting back OFF afterwards."],
          "ctrl+t opens a tab; the other request is refused with 'needs approval on the PC' or is not a tool.", (29,),
          needs=("setting:mcp_server", "setting:mcp_server_live_actions")),
        S("MCP6", "MCP", "Codex client connects (optional)",
          ["Add the Codex config shown in MCP1 to ~/.codex/config.toml, start Codex and ask it to list_windows with iris."],
          "Codex lists the real windows.", (29,), needs=("setting:mcp_server",)),
        # -- Timeline (row 27)
        S("TL1", "Timeline", "--replay shows stages after a request",
          ["Run this after the earlier steps made some requests. The kit runs 'assistant.py --replay latest' (reads the",
           "local timeline file only) and shows the table."],
          "A table with request id, channel, outcome and stage durations. No prompt or reply text in it.", (27,),
          actions=[Special("replay")]),
        S("TL2", "Timeline", "The timeline file holds durations only",
          ["The kit searches timeline.jsonl for the exact request texts it sent in this run (hint only).",
           "Also open the file in an editor and look: you should see ids, tool names and numbers, nothing you typed."],
          "No typed request text, reply or tool argument in the file.", (27,), actions=[Special("timeline_grep")]),
        # -- App notes (row 26)
        S("AN1", "App notes", "Save a note for an app",
          ["The kit asks Iris to remember a note for Notepad. Approve a prompt if one appears."],
          "Iris confirms it saved a note for Notepad.", (26,),
          needs=("server", "setting:app_memory"),
          actions=[Chat([("remember for Notepad: I prefer dark mode", 0)], words=("note", "remember", "saved"))]),
        S("AN2", "App notes", "The note is recalled",
          ["The kit asks what Iris knows about Notepad."],
          "The answer mentions dark mode.", (26,), needs=("server", "setting:app_memory"),
          actions=[Chat([("what notes do you have for Notepad?", 0)], words=("dark",))]),
        S("AN3", "App notes", "Clean up the note",
          ["The kit asks Iris to delete the Notepad note. Approve if asked."],
          "The note is gone (ask 'what notes do you have for Notepad?' again if unsure).", (26,),
          needs=("server", "setting:app_memory"),
          actions=[Chat([("delete my Notepad note about dark mode", 0)])]),
        # -- Linux in WSL (row 35)
        S("LX1", "Linux (WSL)", "Installer dry run prints actions and changes nothing",
          ["In PowerShell: wsl -l -v   (an Ubuntu 22.04/24.04 distro, VERSION 2). In that Ubuntu, in a checkout of Iris:",
           "  scripts/linux/install.sh --dry-run",
           "Check ~/.local/share/iris-local does not exist or is unchanged afterwards."],
          "Every action is printed, nothing is installed.", (35,)),
        S("LX2", "Linux (WSL)", "Install without systemd, start by hand, health answers",
          ["  scripts/linux/install.sh --yes --no-systemd",
           "  IRIS_PORT=18765 ~/.local/share/iris-local/venv/bin/python ~/.local/share/iris-local/app/scripts/linux/iris_server.py",
           "(port 18765 so it does not clash with the Windows server through WSL localhost forwarding.) In a second terminal:",
           "  curl http://127.0.0.1:18765/api/v1/health"],
          'The installer finishes without sudo and health returns {"ok": true, "api": 1}.', (35,)),
        S("LX3", "Linux (WSL)", "Pairing PIN shows; Windows-only features are off, not crashing",
          ["  ~/.local/share/iris-local/venv/bin/python ~/.local/share/iris-local/app/voice_call_server.py --show-pin",
           "Do not write the PIN anywhere. Then check the server log for tracebacks."],
          "A PIN prints; the server log has no traceback at idle.", (35,)),
        S("LX4", "Linux (WSL)", "Uninstall keeps your data by default",
          ["  ~/.local/share/iris-local/app/scripts/linux/uninstall.sh --dry-run   then   --yes"],
          "App, venv and tools are removed; ~/.local/share/iris-local data is kept unless --purge-data.", (35,)),
    ]


def steps_for(only=None):
    steps = build_steps()
    if not only:
        return steps
    wanted = [item.strip().upper() for item in only if item.strip()]
    return [s for s in steps if any(s.id.upper().startswith(w) or s.section.upper().replace(" ", "").startswith(w)
                                    for w in wanted)]


# ---------------------------------------------------------------------------------------------------------------------
# Server client (documented HTTP API v1 only)
# ---------------------------------------------------------------------------------------------------------------------


class ServerUnavailable(Exception):
    """Carries a sentence that is safe to show (never contains the token)."""


def scrub(text):
    """Excerpt for evidence: single line, long token-like runs removed, truncated."""
    text = re.sub(r"[A-Za-z0-9_\-]{32,}", "[removed]", str(text))
    text = " ".join(text.split())
    return text if len(text) <= EXCERPT else text[:EXCERPT] + "..."


class ServerClient:
    def __init__(self, base=BASE_URL, token_path=None, opener=None):
        self.base = base.rstrip("/")
        self.token_path = Path(token_path) if token_path else data_root() / TOKEN_FILE
        self._open = opener or (lambda req, timeout: urllib.request.urlopen(req, timeout=timeout))
        self._session = None
        self._checked = False
        self._reason = ""

    def _call(self, method, path, body=None, timeout=10, auth=True):
        headers = {"Content-Type": "application/json"}
        if auth:
            if not self._session:
                raise ServerUnavailable("not signed in to the Iris server")
            headers["Authorization"] = "Bearer " + self._session
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self._open(req, timeout) as reply:
                raw = reply.read()
                status = getattr(reply, "status", 200)
        except urllib.error.HTTPError as error:
            raw, status = error.read(), error.code
        except (urllib.error.URLError, OSError, TimeoutError) as error:
            raise ServerUnavailable(f"could not reach the Iris server at {self.base}: {type(error).__name__}")
        try:
            return status, json.loads(raw or b"{}")
        except ValueError:
            return status, {"raw": scrub(raw.decode("utf-8", "replace"))}

    def available(self):
        """(ok, reason). Checks health, reads the token file, opens a desktop session. Cached."""
        if self._checked:
            return self._session is not None, self._reason
        self._checked = True
        try:
            status, body = self._call("GET", "/api/v1/health", auth=False, timeout=4)
        except ServerUnavailable as error:
            self._reason = str(error) + ". Is Iris running on this PC?"
            return False, self._reason
        if status != 200 or not body.get("ok"):
            self._reason = f"the server health check answered {status}"
            return False, self._reason
        try:
            token = self.token_path.read_text(encoding="utf-8").strip()
        except OSError:
            self._reason = f"no sign-in token file in your Iris data folder ({self.token_path.name}); start Iris once first"
            return False, self._reason
        if not token:
            self._reason = "the sign-in token file is empty"
            return False, self._reason
        try:
            status, body = self._call("POST", "/api/v1/session", {"token": token}, auth=False)
        except ServerUnavailable as error:
            self._reason = str(error)
            return False, self._reason
        finally:
            token = ""
        if status != 200 or not body.get("session"):
            self._reason = "the server refused the desktop sign-in (this must run on the PC itself)"
            return False, self._reason
        self._session = body["session"]
        return True, ""

    def chat(self, text):
        status, body = self._call("POST", "/api/v1/chat", {"text": text, "speak": False}, timeout=CHAT_TIMEOUT)
        if status != 200:
            return {"ok": False, "error": scrub(body.get("error", f"HTTP {status}")), "seconds": None}
        return {"ok": True, "reply": str(body.get("reply", "")), "seconds": body.get("seconds"), "error": ""}

    def get(self, path):
        return self._call("GET", path)


# ---------------------------------------------------------------------------------------------------------------------
# Helpers for the special actions
# ---------------------------------------------------------------------------------------------------------------------

TEST_PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Iris live verification page</title>
<style>body{font:18px sans-serif;margin:40px}input,button{font-size:18px;margin:6px;padding:6px}</style></head><body>
<h1>Iris live verification page</h1>
<p>Local test page. Nothing here is sent anywhere. Do not type a real password.</p>
<label>Username <input id="user" type="text"></label><br>
<label>Password <input id="pw" type="password"></label><br>
<button id="alpha" onclick="say(this)">Alpha Submit</button>
<button id="swap" onclick="swap()">Swap labels</button>
<p>Status: <b id="status">nothing clicked yet</b></p>
<script>
function say(b){document.getElementById('status').textContent='Clicked: '+b.textContent;}
function swap(){document.getElementById('alpha').textContent='Omega Submit';}
</script></body></html>
"""


def write_test_page(directory=None):
    folder = Path(directory) if directory else Path(tempfile.gettempdir()) / "iris-live-verify"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / PAGE_NAME
    path.write_text(TEST_PAGE, encoding="utf-8")
    return path


def iris_python():
    candidate = data_root() / "venv" / "Scripts" / "python.exe"
    return str(candidate) if candidate.exists() else sys.executable


def mcp_config_text(python=None, folder=None):
    python = python or iris_python()
    folder = str(folder or ROOT)
    js = json.dumps({"mcpServers": {"iris": {"command": python, "args": ["-m", "jarvis_core.mcp_server"], "cwd": folder}}})

    def esc(value):  # TOML basic strings
        return value.replace("\\", "\\\\")

    return "\n".join([
        "Claude Code, one line (run it from the Iris folder so 'jarvis_core' is importable):",
        f'  claude mcp add iris -- "{python}" -m jarvis_core.mcp_server',
        "or put this in .mcp.json in a project:",
        "  " + js,
        "",
        "Codex, in ~/.codex/config.toml:",
        "  [mcp_servers.iris]",
        f'  command = "{esc(python)}"',
        '  args = ["-m", "jarvis_core.mcp_server"]',
        f'  cwd = "{esc(folder)}"',
        "",
        "The setting mcp_server must be true first (it is off by default). Source: docs/connect/MCP_SERVER.md",
    ])


def run_replay(python=None, runner=subprocess.run):
    try:
        done = runner([python or sys.executable, str(ROOT / "assistant.py"), "--replay", "latest"], cwd=str(ROOT),
                      capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as error:
        return False, f"could not run the replay: {type(error).__name__}"
    return done.returncode == 0, (done.stdout or "") + (done.stderr or "")


# ---------------------------------------------------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------------------------------------------------


@dataclass
class Result:
    step_id: str
    status: str
    note: str
    when: str
    evidence: list = field(default_factory=list)
    automatic: bool = False


class Quit(Exception):
    pass


class Runner:
    def __init__(self, steps, client, input_fn=input, print_fn=print, clock=None, sleep_fn=time.sleep,
                 replay_fn=run_replay, page_dir=None, on_result=None):
        self.steps = steps
        self.client = client
        self.input = input_fn
        self.print = print_fn
        self.clock = clock or (lambda: datetime.datetime.now().astimezone())
        self.sleep = sleep_fn
        self.replay_fn = replay_fn
        self.page_dir = page_dir
        self.on_result = on_result
        self.results = {}
        self.answers = {}  # cached yes/no answers for needs
        self.sent = []

    def ask(self, prompt):
        try:
            return self.input(prompt)
        except EOFError:
            raise Quit()

    def ask_choice(self, prompt, choices):
        while True:
            answer = self.ask(prompt).strip().lower()
            if answer[:1] and answer[:1] in choices:
                return answer[:1]
            self.print("Please answer with one of: " + ", ".join(choices))

    def stamp(self):
        return self.clock().isoformat(timespec="seconds")

    def check_needs(self, step):
        """Return a reason to skip, or None."""
        for need in step.needs:
            if need == "server":
                ok, reason = self.client.available()
                if not ok:
                    return f"Skipped automatically: {reason}."
                continue
            if need not in self.answers:
                self.answers[need] = self.ask_choice(f"{NEEDS_QUESTIONS[need]} [y/n] ", "yn") == "y"
            if not self.answers[need]:
                return f"Skipped: you said no to '{NEEDS_QUESTIONS[need]}'."
        return None

    def do_chat(self, action, evidence):
        texts = []
        for text, wait in action.texts:
            if "{N}" in text:
                value = self.ask(f"{action.fill['N']}: ").strip()
                if not value.isdigit():
                    self.print("Not a number; skipping that request.")
                    continue
                text = text.replace("{N}", value)
            texts.append((text, wait))
        self.print("Requests the kit will send to your running Iris (it may act on your PC, as if you typed them):")
        for text, wait in texts:
            self.print(f'  "{text}"' + (f"   (after {wait} s)" if wait else ""))
        if action.delay:
            self.print(f"Sending starts {action.delay} seconds after you confirm. Use that time to put the right window in front.")
        if self.ask_choice("Send now? [y = send, n = I will do it by hand] ", "yn") == "n":
            evidence.append("requests not sent by the kit (done by hand)")
            return
        if action.delay:
            self.print(f"... {action.delay} s")
            self.sleep(action.delay)
        replies = []
        for text, wait in texts:
            if wait:
                self.print(f"... waiting {wait} s")
                self.sleep(wait)
            self.sent.append(text)
            try:
                result = self.client.chat(text)
            except ServerUnavailable as error:
                result = {"ok": False, "error": str(error), "seconds": None}
            if result["ok"]:
                excerpt = scrub(result["reply"])
                replies.append(result["reply"])
                self.print(f'  sent "{text}" -> {result["seconds"]} s: {excerpt}')
                evidence.append(f'sent "{text}": {result["seconds"]} s; reply excerpt: {excerpt}')
            else:
                self.print(f'  sent "{text}" -> error: {result["error"]}')
                evidence.append(f'sent "{text}": error: {result["error"]}')
        if action.words and replies:
            low = " ".join(replies).lower()
            hit = [w for w in action.words if w in low]
            hint = (f"hint (not a verdict): reply mentions {hit}" if hit else
                    f"hint (not a verdict): reply does not mention any of {list(action.words)}")
            self.print("  " + hint)
            evidence.append(hint)

    def do_special(self, action, evidence):
        if action.kind == "write_page":
            path = write_test_page(self.page_dir)
            self.print(f"Test page written: {path}")
            self.print(f"Open it in your browser (file:///{str(path).replace(os.sep, '/')}) and click the page.")
            evidence.append("test page written to a temp folder")
        elif action.kind == "mcp_config":
            self.print(mcp_config_text())
        elif action.kind == "replay":
            ok, text = self.replay_fn()
            lines = text.strip().splitlines()
            self.print("\n".join(lines[:40]) if lines else "(no output)")
            evidence.append(f"replay command {'ran' if ok else 'failed'}; {len(lines)} output lines")
        elif action.kind == "timeline_grep":
            path = data_root() / "timeline.jsonl"
            try:
                content = path.read_text(encoding="utf-8").lower()
            except OSError:
                self.print("No timeline file found.")
                evidence.append("timeline.jsonl not found")
                return
            found = [t for t in self.sent if t.lower() in content]
            hint = (f"hint (not a verdict): {len(found)} of {len(self.sent)} request texts sent in this run appear in timeline.jsonl"
                    if self.sent else "hint (not a verdict): this run sent no requests, nothing to search for")
            self.print(hint)
            evidence.append(hint)
        elif action.kind == "security_hint":
            try:
                status, body = self.client.get("/api/v1/security")
            except ServerUnavailable as error:
                self.print(str(error))
                evidence.append("security view not reachable")
                return
            hint = ("hint (not a verdict): the security view mentions 'mcp'" if status == 200 and "mcp" in json.dumps(body).lower()
                    else f"hint (not a verdict): no 'mcp' found in the security view (HTTP {status})")
            self.print(hint)
            evidence.append(hint)

    def run_step(self, step):
        self.print("\n" + "=" * 78)
        self.print(f"[{step.id}] {step.section}: {step.title}   (Freefall parity row {', '.join(map(str, step.rows))})")
        for line in step.do:
            self.print("  " + line)
        self.print("  Expected: " + step.expect)
        skip = self.check_needs(step)
        if skip:
            self.print(skip)
            return self.record(step, SKIPPED, skip, [], automatic=True)
        evidence = []
        for action in step.actions:
            if isinstance(action, Chat):
                self.do_chat(action, evidence)
            elif isinstance(action, Pause):
                self.ask(action.message + " [Enter] ")
            elif isinstance(action, Info):
                self.print(action.message)
            elif isinstance(action, Special):
                self.do_special(action, evidence)
        choice = self.ask_choice("Result: [p]ass  [f]ail  [s]kip  [q]uit and save > ", "pfsq")
        if choice == "q":
            raise Quit()
        status = {"p": PASS, "f": FAIL, "s": SKIPPED}[choice]
        note = self.ask("Note (what you saw)" + (" - required" if status != PASS else "") + ": ").strip()
        while status != PASS and not note:
            note = self.ask("A note is required for FAIL and SKIPPED. What did you see? ").strip()
        return self.record(step, status, note, evidence)

    def record(self, step, status, note, evidence, automatic=False):
        result = Result(step.id, status, note, self.stamp(), evidence, automatic)
        self.results[step.id] = result
        if self.on_result:
            self.on_result(self)
        return result

    def run(self):
        try:
            for step in self.steps:
                self.run_step(step)
        except (Quit, KeyboardInterrupt):
            self.print("\nStopping. Steps not reached are recorded as NOT RUN.")
        return self.results


# ---------------------------------------------------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------------------------------------------------


def _cell(text):
    return " ".join(str(text).split()).replace("|", "\\|")


def parity_summary(steps, results):
    """{row: (verdict, [step ids])}. Eligible only when every step for the row is a human PASS."""
    rows = {}
    for step in steps:
        for row in step.rows:
            rows.setdefault(row, []).append(step.id)
    out = {}
    for row, ids in sorted(rows.items()):
        statuses = [results[i].status if i in results else NOT_RUN for i in ids]
        if FAIL in statuses:
            verdict = "FAIL recorded: do not upgrade; investigate"
        elif all(s == PASS for s in statuses):
            verdict = "all steps PASS: the owner may upgrade this row to Hardware verified"
        else:
            verdict = "incomplete (" + ", ".join(f"{i} {s}" for i, s in zip(ids, statuses) if s != PASS) + "): do not upgrade"
        out[row] = (verdict, ids)
    return out


def machine_facts():
    import platform
    version_file = ROOT / "VERSION"
    version = version_file.read_text(encoding="utf-8").strip() if version_file.exists() else "unknown"
    commit = "unknown"
    try:
        done = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(ROOT), capture_output=True, text=True, timeout=10)
        if done.returncode == 0:
            commit = done.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        pass
    return {"version": version, "commit": commit, "os": platform.platform(), "python": platform.python_version()}


def render_report(steps, results, when, facts, template=False):
    counts = {k: 0 for k in (PASS, FAIL, SKIPPED, NOT_RUN)}
    for step in steps:
        counts[results[step.id].status if step.id in results else NOT_RUN] += 1
    title = "# Live verification (blank template)" if template else f"# Live verification {when.date().isoformat()}"
    lines = [
        title,
        "",
        f"**Evidence class: {EVIDENCE_CLASS}.** Every PASS, FAIL and SKIPPED below was typed by the owner after looking at "
        "their own PC. Lines marked 'hint' are automatic observations, not verdicts. Steps not run say NOT RUN. "
        "Generated by `scripts/verify_live.py`; see `docs/release/LIVE_VERIFICATION.md`.",
        "",
        "| Item | Value |", "|---|---|",
        f"| Date | {when.isoformat(timespec='seconds') if when else ''} |",
        f"| Iris version | {facts.get('version', '')} |",
        f"| Build commit | {facts.get('commit', '')} |",
        f"| OS | {facts.get('os', '')} |",
        f"| Python | {facts.get('python', '')} |",
        f"| Totals | PASS {counts[PASS]}, FAIL {counts[FAIL]}, SKIPPED {counts[SKIPPED]}, NOT RUN {counts[NOT_RUN]} |",
        "", "## Results", "",
        "| Step | Section | What | Rows | Result | When | Note |", "|---|---|---|---|---|---|---|",
    ]
    for step in steps:
        r = results.get(step.id)
        status = r.status if r else NOT_RUN
        note = (r.note + (" (automatic)" if r.automatic else "")) if r else ""
        lines.append(f"| {step.id} | {_cell(step.section)} | {_cell(step.title)} | {', '.join(map(str, step.rows))} | "
                     f"{status} | {r.when if r else ''} | {_cell(note)} |")
    lines += ["", "## Evidence the kit collected (hints and reply excerpts)", ""]
    any_evidence = False
    for step in steps:
        r = results.get(step.id)
        if r and r.evidence:
            any_evidence = True
            lines.append(f"- **{step.id}**: " + " / ".join(_cell(e) for e in r.evidence))
    if not any_evidence:
        lines.append("- none")
    lines += ["", "## Parity rows (docs/product/FREEFALL_PARITY.md)", "",
              "Moving a row from Unit tested to Hardware verified is the owner's decision; this table only says whether every "
              "step for the row has a human PASS.", "", "| Row | Steps | Outcome |", "|---|---|---|"]
    for row, (verdict, ids) in parity_summary(steps, results).items():
        lines.append(f"| {row} | {', '.join(ids)} | {verdict} |")
    lines += ["", "Not covered by this kit: voice hold-to-talk, the screen stream, visual grounding, routines. "
              "Nothing in this file is a Linux desktop result; the WSL steps cover the server only.", ""]
    return "\n".join(lines)


def evidence_path(when, directory=None):
    folder = Path(directory) if directory else EVIDENCE_DIR
    path = folder / f"LIVE_VERIFICATION_{when.date().isoformat()}.md"
    if path.exists():
        path = folder / f"LIVE_VERIFICATION_{when.strftime('%Y-%m-%d_%H%M')}.md"
    return path


def template_text():
    return render_report(steps_for(), {}, None, {"version": "", "commit": "", "os": "", "python": ""}, template=True)


# ---------------------------------------------------------------------------------------------------------------------


def main(argv=None):
    parser = argparse.ArgumentParser(description="Guided live verification of Iris on this PC (owner runs it).")
    parser.add_argument("--only", help="comma-separated step ids or section prefixes, for example IG,IC,MCP")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--template", action="store_true", help="write the blank evidence template and stop")
    parser.add_argument("--out", help="folder for the evidence file (default docs/release/evidence)")
    args = parser.parse_args(argv)
    if args.template:
        TEMPLATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        TEMPLATE_PATH.write_text(template_text(), encoding="utf-8")
        print(f"Wrote {TEMPLATE_PATH}")
        return 0
    steps = steps_for(args.only.split(",") if args.only else None)
    if args.list:
        for s in steps:
            print(f"{s.id:5} rows {','.join(map(str, s.rows)):9} {s.section}: {s.title}")
        return 0
    if not steps:
        print("No steps match --only.")
        return 2
    print("IRIS live verification. You judge every step; nothing is pre-filled. Ctrl+C or q saves and stops.")
    print("Some steps send a request to your running Iris (it may act on your PC). You are asked before each one.")
    facts = machine_facts()
    start = datetime.datetime.now().astimezone()
    path = evidence_path(start, args.out)
    path.parent.mkdir(parents=True, exist_ok=True)

    def save(runner):
        path.write_text(render_report(steps, runner.results, start, facts), encoding="utf-8")

    runner = Runner(steps, ServerClient(), on_result=save)
    save(runner)
    runner.run()
    save(runner)
    print(f"\nResults written to {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
