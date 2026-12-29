"""Internet (VoIP) calls: WhatsApp on the phone or PC, Teams, and meeting links.

Every call is consequential: the broker shows the real contact, number and
device and waits for your approval. Iris only presses the app's own call
button; whether the other person answers is never claimed.
"""
import os
import sys
import re
import time
from urllib.parse import urlsplit

from . import tools_android
from .tooling import Assessment, ToolDef

MEETING_HOSTS = {"meet.google.com", "zoom.us", "teams.microsoft.com", "teams.live.com"}
BUTTONS = {"voice": ("Voice call", "Audio call", "Call"), "video": ("Video call",)}
EMAIL = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,180}\.[A-Za-z]{2,24}")


def _find_button(xml, labels):
    for label in labels:
        pattern = (rf'<node[^>]*content-desc="{re.escape(label)}"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"')
        match = re.search(pattern, xml)
        if match:
            x1, y1, x2, y2 = map(int, match.groups())
            return label, (x1 + x2) // 2, (y1 + y2) // 2
    return None


def whatsapp_phone_call(to, kind="voice", serial=""):
    number, sample = tools_android.make_call.resolve(to)
    if sample:
        raise PermissionError("Example contact numbers are blocked. Add real contacts first.")
    serial = tools_android.pick(serial)
    tools_android._started(tools_android.shell(
        serial, "am", "start", "-a", "android.intent.action.VIEW", "-d",
        f"https://wa.me/{number.lstrip('+')}", "-p", "com.whatsapp"))
    for _ in range(8):
        time.sleep(1.2)
        tools_android.shell(serial, "uiautomator", "dump", "/sdcard/jarvis-ui.xml", timeout=20)
        xml = tools_android.shell(serial, "cat", "/sdcard/jarvis-ui.xml")
        found = _find_button(xml, BUTTONS[kind])
        if found:
            label, x, y = found
            tools_android.shell(serial, "input", "tap", str(x), str(y))
            tools_android.shell(serial, "rm", "-f", "/sdcard/jarvis-ui.xml")
            return {"ok": True, "pressed": f"WhatsApp {label}", "contact": "***" + number[-4:],
                    "note": "WhatsApp's call button was pressed. Whether the call connects is not verified. "
                            "WhatsApp may ask you to confirm on the phone."}
    tools_android.shell(serial, "rm", "-f", "/sdcard/jarvis-ui.xml")
    return {"ok": False, "error": "WhatsApp opened the chat but its call button was not found. The number may not "
                                  "be on WhatsApp, or the phone may be locked."}


def whatsapp_pc_call(to, kind="voice"):
    from . import tools_desktop

    number, sample = tools_android.make_call.resolve(to)
    if sample:
        raise PermissionError("Example contact numbers are blocked. Add real contacts first.")
    if not tools_desktop.list_apps("whatsapp")["apps"]:
        raise FileNotFoundError("WhatsApp Desktop is not installed on this PC. Install it from the Microsoft Store, "
                                "or use whatsapp_phone_call.")
    os.startfile(f"whatsapp://send?phone={number.lstrip('+')}")
    for _ in range(15):
        time.sleep(1)
        windows = tools_desktop.list_windows("whatsapp")["windows"]
        if not windows:
            continue
        hwnd = windows[0]["window_id"]
        root = tools_desktop._uia(hwnd)
        for label in BUTTONS[kind]:
            buttons = [element for element in root.descendants(control_type="Button")
                       if (element.element_info.name or "").strip().casefold() == label.casefold()]
            if buttons:
                buttons[0].invoke()
                return {"ok": True, "pressed": f"WhatsApp Desktop {label}", "contact": "***" + number[-4:],
                        "note": "Call button pressed; connection is not verified."}
    return {"ok": False, "error": "WhatsApp Desktop opened but its call button was not found."}


def join_meeting(url):
    parts = urlsplit(url)
    host = (parts.hostname or "").casefold()
    if parts.scheme != "https" or not any(host == item or host.endswith("." + item) for item in MEETING_HOSTS):
        raise ValueError("Use an https Google Meet, Zoom or Microsoft Teams meeting link")
    if parts.username or parts.password or any(char.isspace() for char in url):
        raise ValueError("Unsupported meeting link")
    if sys.platform == "darwin":
        from . import macos_system

        macos_system.open_link(url)
    elif sys.platform.startswith("linux"):
        from . import linux_system

        linux_system.open_link(url)
    else:
        os.startfile(url)
    return {"ok": True, "opened": url, "note": "The meeting app or browser opened. You choose camera and microphone "
                                               "and press Join yourself."}


def teams_call(email, video=False):
    if not EMAIL.fullmatch(email):
        raise ValueError("Use the person's Teams email address")
    link = f"msteams:/l/call/0/0?users={email}" + ("&withVideo=true" if video else "")
    os.startfile(link)
    return {"ok": True, "opened": "Microsoft Teams call", "to": email,
            "note": "Teams opened the call. Teams may ask you to confirm; connection is not verified."}


def _assess_whatsapp(where):
    def assess(args):
        kind = args.get("kind", "voice")
        try:
            number, sample = tools_android.make_call.resolve(args["to"])
        except ValueError as error:
            return Assessment("consequential", f"WhatsApp {kind} call to {args['to']} (cannot resolve: {error})")
        device = ""
        if where == "phone":
            try:
                device = f"\nusing phone {tools_android.pick(args.get('serial', ''))}"
            except (LookupError, RuntimeError, OSError, ValueError) as error:
                device = f"\n(phone unavailable: {error})"
        note = "\nThis is a SAMPLE contact and will be blocked." if sample else ""
        return Assessment("consequential", f"Start a WhatsApp {kind} call ({where}) to {args['to']} at {number}"
                          f"{device}.{note}")
    return assess


TARGET = {"type": "string", "maxLength": 60, "description": "contact name or phone number"}
KIND = {"type": "string", "enum": ["voice", "video"]}
TOOLS = [
    ToolDef("whatsapp_phone_call", "Start a WhatsApp voice or video (internet) call from the Android phone.",
            whatsapp_phone_call, {"to": TARGET, "kind": KIND, "serial": {"type": "string", "maxLength": 64}},
            ("to",), _assess_whatsapp("phone"), ("android", "comms", "calls"), timeout=60),
    ToolDef("whatsapp_pc_call", "Start a WhatsApp voice or video (internet) call from WhatsApp Desktop on this PC.",
            whatsapp_pc_call, {"to": TARGET, "kind": KIND}, ("to",), _assess_whatsapp("PC"),
            ("comms", "calls"), timeout=60),
    ToolDef("join_meeting", "Open a Google Meet, Zoom or Teams meeting link to join it.", join_meeting,
            {"url": {"type": "string", "maxLength": 2048}}, ("url",),
            lambda args: Assessment("consequential", f"Open this meeting so you can join it:\n{args['url']}"),
            ("comms", "calls", "web")),
    ToolDef("teams_call", "Start a Microsoft Teams audio or video call to an email address.", teams_call,
            {"email": {"type": "string", "maxLength": 254}, "video": {"type": "boolean"}}, ("email",),
            lambda args: Assessment("consequential", f"Start a Teams {'video' if args.get('video') else 'audio'} "
                                    f"call to {args['email']}"), ("comms", "calls")),
]
