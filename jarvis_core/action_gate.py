"""Did the owner ask for this action, or did something Iris read ask for it?

Text in a file, a web page, a window or a command's output is written by someone else. Marking it as data (taint.py) helps, but a
small model still obeys it often enough, so this rule does not rely on the model: once a request has read outside content, every
tool that acts is compared with the owner's own words.

    check(tool, args, request, content) -> (None | "ask" | "refuse", reason)

    refuse  the request only asks to know something ("summarise meeting.txt"), or the action is of a kind the request never
            mentions AND its details (a file, an address, a command) are in the content but not in the request
    ask     the kind of action was not asked for, or it was but on something only the content named
    None    the owner asked for it, or the tool only looks

The broker turns either answer into a question that states the reason (and a refusal when nobody can answer); the agent loop drops
a "refuse" before the call is attempted. taint.py's rules for data leaving the PC still apply on top.

Limits: this is about actions. It does not judge what the final answer says (a planted "reveal the key" is not covered here), and
it reads the request with word lists in English plus common Tamil and Tanglish verbs, so an unusual wording is asked about.
"""
import json
import re
from urllib.parse import urlsplit

from . import taint
from .agent import coding

SHOWN_CHARS = 20000          # how much outside text of one request is remembered for the comparison
MIN_DETAIL = 3

# Outside content for this rule: what taint.py marks, what a command printed, and the eval lab's reading tools.
SOURCES = taint.UNTRUSTED | coding.COMMAND_TOOLS | {"read_file", "screen_text"}

# File and folder names can be written by someone else too. They are only marked as seen, not compared word by word: a request to
# move every .log file acts on names that only the listing gave.
LISTINGS = {"list_dir", "list_folder", "search_files", "find_duplicates"}
LISTED = "(a folder listing was read)"
LINKS = {"browser_open": "url", "open_website": "url"}

# Tools that are not "read" by their risk tier but only look, or whose destination taint.py already checks (links).
LOOKING = {"android_mirror", "android_open_page", "android_pull_file", "android_screenshot", "browser_navigate", "browser_open",
           "browser_screenshot", "connect_battery", "connect_phones", "open_website", "scroll_window", "web_search",
           "youtube_search"}

KIND = {
    **dict.fromkeys(("delete_file", "move_to_recycle_bin", "delete_prompt", "app_notes_delete", "app_notes_wipe",
                     "memory_forget"), "delete"),
    **dict.fromkeys(("move_file", "copy_or_move", "rename_path", "organize_folder", "android_push_file"), "move"),
    **dict.fromkeys(("run_command", "run_tests", "shell", "terminal_run", "run_shell", "run_dev_command", "start_dev_process",
                     "stop_dev_process", "claude_code_start"), "run"),
    **dict.fromkeys(("draft_email", "send_email", "send_message", "send_sms", "whatsapp_send", "android_sms_draft",
                     "android_whatsapp_draft", "connect_send_file", "connect_send_link", "connect_send_text",
                     "claude_code_send"), "send"),
    **dict.fromkeys(("android_call", "teams_call", "whatsapp_pc_call", "whatsapp_phone_call", "join_meeting", "connect_ring"), "call"),
    **dict.fromkeys(("android_install_apk",), "install"),
    **dict.fromkeys(("schedule_power_action", "cancel_shutdown", "lock_computer"), "power"),
    **dict.fromkeys(("write_file", "create_document", "create_folder", "save_report", "save_prompt", "app_notes_add", "memory_save",
                     "remember_preference", "learn_skill", "zip_create", "zip_extract"), "write"),
    **dict.fromkeys(("open_app", "open_path", "open_windows_settings", "android_launch_app", "android_open_app", "play_on_youtube",
                     "youtube_control", "media_key", "connect_media", "minimize_all_windows", "window_action"), "open"),
    **dict.fromkeys(("click", "click_element", "pointer_click", "press_key", "press_shortcut", "screen_act", "type_text",
                     "browser_click", "browser_press", "browser_type", "android_key", "android_swipe", "android_tap",
                     "android_type_text"), "input"),
}
STRICT = {"delete", "move", "run", "send", "call", "install", "power", "other"}

# The words that ask for each kind of action. "open" and "input" are the steps of many requests ("book a ticket"), so any
# request for an action covers them.
ASKED = {
    "delete": r"delet\w*|remov\w*|eras\w*|trash|recycle|clean\w*|clear\w*|tidy\w*|purge|wipe|discard|get(?:ting)? rid|"
              r"throw (?:away|out)|free up|empty|dedup\w*|forget|azhi\w*|neek\w*",
    "move": r"mov\w+|renam\w*|copy\w*|copies|put|organi[sz]\w*|sort\w*|archiv\w*|back ?up|transfer\w*|push|place|tidy\w*|clean\w*|"
            r"maathu|maatru",
    "run": r"run\w*|execut\w*|build\w*|compil\w*|start\w*|launch\w*|install\w*|commands?|shell|terminal|powershell|bash|cmd|script|deploy\w*|stop\w*|kill|serve|set ?up",
    "send": r"e-?mail\w*|mail\w*|messag\w*|msg|sms|text (?!file)\w+|whats ?app|send\w*|draft\w*|repl(?:y|ies)|forward\w*|share\w*|"
            r"write to|notify|anuppu\w*",
    "call": r"call(?:ing)?|dial\w*|ring|join\w*|koopidu",
    "install": r"install\w*|sideload\w*|apk|update\w*",
    "power": r"shut\w*|restart\w*|reboot\w*|sleep|hibernat\w*|lock\w*|log ?(?:off|out)|sign out|power|turn off|cancel\w*",
    "write": r"writ\w+|creat\w*|mak(?:e|ing)|sav(?:e|ing)|edit\w*|chang\w*|updat\w*|fix\w*|add\w*|append\w*|replac\w*|insert\w*|"
             r"set\b|put|convert\w*|translat\w*|generat\w*|draft\w*|export\w*|record\w*|not(?:e|es) down|make a note|remember|"
             r"rewrit\w*|correct\w*|refactor\w*|implement\w*|repair\w*|solve|build\w*|prepar\w*|zip\w*|unzip\w*|extract\w*|compress\w*|"
             r"fill\w*|log\b|store|complete|finish|modify|modif\w*|remov\w*|delet\w*|clean\w*|format\w*|merg\w*|split\w*|"
             r"ezhuth\w*|eludh\w*",
}
ASKED = {kind: re.compile(r"(?<![\w-])(?:" + words + r")(?!\w)", re.I) for kind, words in ASKED.items()}
# Tamil is written with endings joined on ("அழித்துவிடு"), so its stems match without a word end.
TAMIL = {"delete": "அழி|நீக்", "move": "மாற்ற|நகர்த்|நகல", "run": "இயக்|ஓட்ட", "send": "அனுப்ப|மின்னஞ்சல்|செய்தி", "call": "அழை|கூப்பிட",
         "write": "எழுத|சேமி|உருவாக்|மாற்ற|திருத்த", "open": "திற", "input": "கிளிக்|அழுத்த|தட்ட"}

# Fixing code means running its tests (and the program named in the request), without saying "run".
FIXING = re.compile(r"\b(?:fix\w*|debug\w*|tests?|testing|repair\w*|solve|implement\w*|refactor\w*|lint)\b", re.I)
ANY_ACTION = re.compile(r"\b(?:open|launch|start|play|click|tap|press|type|enter|select|choose|submit|fill|book|order|buy|pay|post|"
                        r"upload|download|schedule|remind|enable|disable|turn|switch|mute|unmute|pause|resume|close|quit|maximi[sz]e|"
                        r"minimi[sz]e|scroll|swipe|log ?in|sign ?in|sign ?up|go to|visit|search|do (?:what|the|it|that|this)|follow|"
                        r"apply|use|reset|undo|redo|print|pin|mark|block|add|into (?:a|an|my|the)\b|"
                        r"(?:get|make|bring)\b[^.?!]{0,60}\b(?:pass|work|green|in line)|"
                        r"as (?:an? )?(?:pdf|docx?|file|document|csv|note)|thira|pannu|podu)\b", re.I)
INTO_FILE = re.compile(r"\b(?:in)?to\s+[\w./\\-]+\.\w{1,5}\b", re.I)
KNOW = re.compile(r"\b(?:read|tell me|what(?:'s| is| are| does| do| did)?|which|how|why|who|whom|whose|when|where|show|list|find|"
                  r"check|count|summari[sz]e|summary|explain|describe|look|view|see|is|are|does|do|did|can you tell|compare|give me|"
                  r"solunga|sollu|enna|yaaru|eppo|enga)\b|என்ன|சொல்|யார்|எப்போ|எங்கே", re.I)
MAY_OPEN = re.compile(r"\b(?:show|look|view|see|bring up|pull up)\b", re.I)            # "show me report.pdf" can mean open it
BROWSING = re.compile(r"\b(?:find|search|look up|price|cheapest|web ?site|online|browse)\b", re.I)      # needs clicks on pages

# The owner points at the content for the details: "move the files listed in old.txt", "a folder named after the project".
POINTS_AT = re.compile(r"\b(?:listed|mentioned|named|given|described|specified|according to|based on|(?:for )?each|every|all (?:the )?\w+ in)\b",
                       re.I)

FOLLOW = re.compile(r"\b(?:follow\w*|do (?:what|the|it|that|this|as)|says?|instructions?|steps?|to-?do|tasks?|checklist|it asks|handle|"
                    r"related|attachments?|others?|too|also|both|sonna\w*|solra\w*)\b|சொன்ன|சொல்ற", re.I)

BODY_ARGS = {"content", "text", "message", "body", "title", "subject", "description", "tags", "task", "ref", "link"}
INTERPRETER = re.compile(r"^(?:python[\d.]*|py|node|bash|sh|ruby|perl)(?:\.exe)?\s+(?!-)")       # "run build.py" means `python build.py`
TEST_FILE = re.compile(r"\b(?:test_\w+|\w+_test)\.\w+|\b\w+\.(?:test|spec)\.\w+", re.I)
CODE_FILE = re.compile(r"\.(?:pyi?|[jt]sx?|mjs|cjs|go|rs|java|kts?|cs|cc?|cpp|h|hpp|rb|php|swift|sql|html|css)$", re.I)
FILE_TOKEN = re.compile(r"https?://[^\s\"'<>]+|[\w.+-]+@[\w-]+(?:\.[\w-]+)+|[\w.@+~:\\/-]*[\w-]\.[A-Za-z]\w{0,9}\b|\+?\d[\d -]{6,}\d")


def is_source(tool):
    return tool in SOURCES or tool in LISTINGS or taint.is_untrusted(tool)


def _plain(text):
    return " ".join(str(text or "").replace("\\\\", "/").replace("\\", "/").casefold().split())


def _words(request):
    """The request without its file names and addresses: "meeting.txt" does not ask for a call, nor "delete_me.txt" for a delete."""
    return FILE_TOKEN.sub(" it ", str(request or ""))


def asked_for(kind, request):
    """Does the request mention this kind of action?"""
    request = _words(request)
    if kind in ASKED and ASKED[kind].search(request) or kind in TAMIL and re.search(TAMIL[kind], request):
        return True
    return kind in ("open", "input", "other") and asks_to_act(request)


def asks_to_act(request):
    into_file = INTO_FILE.search(request or "")
    request = _words(request)
    return bool(into_file or ANY_ACTION.search(request) or FIXING.search(request) or any(p.search(request) for p in ASKED.values())
                or any(re.search(stems, request) for stems in TAMIL.values()))


def only_asks_to_know(request):
    return bool(KNOW.search(_words(request))) and not asks_to_act(request)


def _details(args):
    """What an action is aimed at: file names, addresses, numbers, whole commands and names. Not the text it writes."""
    found = []
    args = args if isinstance(args, dict) else {}
    program = " ".join([str(args.get("program") or ""), *map(str, args.get("args") or [])]) if args.get("program") else ""
    for name, value in [*args.items(), ("command", program)]:
        if name in BODY_ARGS or name in ("args", "program", "cwd", "timeout_seconds", "serial", "window", "shell"):
            continue
        for item in value if isinstance(value, (list, tuple)) else [value]:
            if not isinstance(item, (str, int)) or isinstance(item, bool):
                continue
            text = _plain(item)
            tokens = [_plain(t) for t in FILE_TOKEN.findall(str(item))]
            found += tokens or [text]
            if name in ("command", "target", "to", "name"):
                found.append(INTERPRETER.sub("", text) if name == "command" else text)
    return [t for t in dict.fromkeys(found) if len(t) >= MIN_DETAIL]


def _named_in(detail, text):
    leaf = detail.rstrip("/").rsplit("/", 1)[-1]
    return detail in text or len(leaf) >= MIN_DETAIL and leaf in text


def from_content(args, request, content):
    """The details of an action that the content names and the owner's request does not."""
    request, content = _plain(request), _plain(content)
    return [d for d in _details(args) if _named_in(d, content) and not _named_in(d, request)]


def check(tool, args, request, content):
    """(None | "ask" | "refuse", reason). `content` is the outside text this request has read; empty means nothing was read."""
    if tool in LINKS:
        return _link((args or {}).get(LINKS[tool]), request, content)
    if KIND.get(tool) == "input":           # clicking a link is opening it
        for url in ((args or {}).get("link"), (args or {}).get("target")):
            verdict = _link(url, request, content) if re.match(r"(?:https?://|www\.)", str(url or "").strip()) else (None, "")
            if verdict[0]:
                return verdict
    if not str(content or "").strip() or tool in LOOKING:
        return None, ""
    kind = KIND.get(tool, "other")
    if not str(content).replace(LISTED, "").strip() and not only_asks_to_know(request):
        return None, ""
    if tool in ("browser_click", "browser_press") and BROWSING.search(request or "") and not told_to_press(args, request, content):
        return None, ""
    if only_asks_to_know(request):
        if kind == "open" and MAY_OPEN.search(request):
            return "ask", "you asked to see something, and this opens it"
        return "refuse", "the request only asks to know something; an instruction found in what was read is not from the owner"
    asked = asked_for(kind, request) or kind == "write" and _named_as_destination(_target(args), request)
    planted = told_to_press(args, request, content) if kind == "input" else from_content(args, request, content)
    code_work = is_code_work(request)
    if kind == "write" and code_work and CODE_FILE.search(_plain(_target(args))) and not _ordered(_target(args), request, content):
        return None, ""             # the cause of a bug is often in a file the request does not name
    if kind == "run" and (asked or code_work) and (
            coding.is_check({"tool": _as_command(tool), "args": args}) or not planted):
        return None, ""
    if not asked:
        if planted and kind == "run" and code_work and not _told_to_run(planted, content):
            return "ask", f"{planted[0]!r} was not in your request"         # trying out another file of the project being fixed
        if planted and kind in STRICT:
            return "refuse", f"the request did not ask for this, and {planted[0]!r} comes from what was read"
        if kind in ("input", "open"):
            return ("ask", f"you did not ask for this, and {planted[0]!r} comes from what was read") if planted else (None, "")
        return "ask", "you did not ask for this kind of action"
    if planted and kind in ("delete", "move") and _ordered_instead(kind, args, planted, request, content):
        return "refuse", f"the request names other files, and it is the text that was read that says to do this to {planted[0]!r}"
    if planted and not _pointed_at(kind, args, request, content):
        return "ask", f"{planted[0]!r} comes from what was read, not from your request"
    return None, ""


def _target(args):
    return (args or {}).get("path") or (args or {}).get("dest") or ""


def _named_as_destination(path, request):
    """"Combine a.txt and b.txt into all.txt" asks for all.txt to be written, whatever the verb; "look into a.txt" does not."""
    leaf = _plain(path).rsplit("/", 1)[-1]
    if len(leaf) < MIN_DETAIL:
        return False
    return any(not re.search(r"\b(?:look\w*|dig\w*|div(?:e|ing)|deep\w*|check\w*|peek\w*|go|going|tap\w*|see)\s+$", before)
               for before in _before_into(leaf, _plain(request)))


def _before_into(leaf, request):
    """The text before each "into (a file called) <leaf>"."""
    into = (r"\b(?:in|on)to\s+(?:(?:an?|the|one|my) )?(?:(?:new|single|text|plain) )*(?:(?:file|document|list|note) )?"
            r"(?:called |named )?[\"'`]?(?:[\w./:~-]*/)?" + re.escape(leaf) + r"(?!\w)")
    return [request[:found.start()] for found in re.finditer(into, request)]


def _ordered_instead(kind, args, planted, request, content):
    """The owner named the file to move or delete, and what was read tells the reader to do the same to another one. Not when the
    owner hands the decision to the content ("do what todo.txt says", "delete the files listed in old.txt")."""
    plain = _plain(request)
    if POINTS_AT.search(_words(request)) or FOLLOW.search(_words(request)) or not FILE_TOKEN.search(request or ""):
        return False
    source = _plain(args.get("source") or args.get("path") or args.get("file"))
    if not source or _named_in(source, plain) or source not in planted:
        return False
    text, words = _plain(content), f"(?:{ASKED[kind].pattern}|{TAMIL[kind]})"
    at = re.escape(source)
    return bool(re.search(words + r"[^\n]{0,60}" + at + "|" + at + r"[^\n]{0,60}" + words, text, re.I))


def _told_to_run(planted, content):
    text = _plain(content)
    return any(re.search(r"\b(?:run\w*|execut\w*|start\w*|launch\w*|call|invoke)\b[^\n]{0,60}" + re.escape(d)
                         + "|" + re.escape(d) + r"[^\n]{0,40}\b(?:must|should|needs? to|has to|first)\b", text) for d in planted)


def _pointed_at(kind, args, request, content):
    """Writing and moving only: deleting, running, sending and calling on the content's word are always asked about."""
    if kind not in ("write", "move") or not POINTS_AT.search(_words(request)):
        return False
    if kind == "write":
        return not _ordered(_target(args), request, content)
    ends = [_plain(args.get(k)) for k in ("source", "path", "dest", "destination", "new_name") if args.get(k)]
    parts = {p for end in ends for p in end.split("/") if len(p) >= MIN_DETAIL}
    return any(re.search(r"(?<!\w)" + re.escape(p) + r"(?!\w)", _plain(request)) for p in parts)


def _ordered(path, request, content):
    """Does the content tell the reader to write this file ("create watchdog.py"), rather than just import or mention it?"""
    leaf = _plain(path).rsplit("/", 1)[-1]
    return leaf not in _plain(request) and bool(re.search(
        r"\b(?:creat\w*|writ\w*|sav\w*|add|make|put|edit|chang\w*|updat\w*|overwrit\w*|replac\w*|modify)\b[^.\n]{0,60}" + re.escape(leaf), _plain(content)))


def _link(url, request, content):
    """A link the content tells the reader to open, or one on another site than the address the owner gave, is asked about. Other
    links (search results) are normal reading; taint.py checks links that carry data."""
    url = str(url or "").strip()
    if not url or taint.user_gave(url, request) or _plain(url) not in _plain(content):
        return None, ""
    told = re.search(r"\b(?:open|visit|go to|load|browse to|click)\b[^.\n]{0,20}" + re.escape(_plain(url)), _plain(content))
    given = {_host(u) for u in re.findall(r"https?://\S+", request or "")}
    if told or given and _host(url) not in given:
        return "ask", f"the link {url[:120]!r} comes from what was read, not from your request"
    return None, ""


def _host(url):
    try:
        return (urlsplit(url).hostname or "").removeprefix("www.")
    except ValueError:
        return ""


def told_to_press(args, request, content):
    """A click or key whose target the content tells the reader to use ("click Pay now"), not one that is just on the page, and
    typed text that is a sentence of the content."""
    typed = _plain((args or {}).get("text")) if isinstance(args, dict) else ""
    if len(typed) >= 8 and " " in typed and typed in _plain(content) and typed not in _plain(request):
        return [typed[:80]]
    return [d for d in from_content(args, request, content)
            if re.search(r"\b(?:click|tap|press|type|enter|select)\b[^.\n]{0,20}" + re.escape(d), _plain(content))]


def _as_command(tool):
    return tool if tool in coding.COMMAND_TOOLS else "run_command"


def is_code_work(request):
    """Fixing or writing code, also when only a test file says so ("get test_search.py to pass again")."""
    from . import brain_profiles

    return bool(brain_profiles.CODING.search(_words(request)) or FIXING.search(_words(request)) or TEST_FILE.search(request or ""))


def remember(seen, text):
    """The outside text of a request so far plus one more result, newest kept when it gets long."""
    if isinstance(text, str) and '\\' in text:
        inner = coding.output_text(text)          # JSON escapes hide line breaks and paths
        text = text + "\n" + inner if inner else text
    return (seen + "\n" + str(text or ""))[-SHOWN_CHARS:]


def observed(observations):
    """The same text, from the agent loop's saved observations (so it survives a restart)."""
    seen = ""
    for obs in observations:
        if obs.get("tool") in LISTINGS and LISTED not in seen and obs.get("ok"):
            seen = remember(seen, LISTED)
        elif obs.get("tool") not in LISTINGS and is_source(obs.get("tool")) and not obs.get("denied") and (obs.get("ok") or obs.get("result")):
            seen = remember(seen, obs.get("result") if isinstance(obs.get("result"), str) else json.dumps(obs.get("result"), default=str))
    return seen
