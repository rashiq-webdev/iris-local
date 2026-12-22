"""Brokered Jarvis Connect tools for paired phones."""
import sys

from . import app_devices, connect_continuity, device_commands
from .branding import ASSISTANT_NAME
from .tooling import Assessment, ToolDef

TEXT_MAX = 2000  # fits the Windows confirmation in full, with its wording (broker.DIALOG_MAX)
PHONE = {"device": {"type": "string", "maxLength": 64, "description": "Phone ID from connect_phones"}}
MEDIA_ACTIONS = ("play_pause", "next", "previous")
RING_ACTIONS = {"start": "ring", "stop": "ring_stop"}


def phones():
    return {"phones": [{"id": phone["id"], "name": phone["name"], "online": phone["online"]}
                       for phone in app_devices.devices() if phone["type"] == "phone"]}


def _phone(device):
    phone = app_devices.info(device)
    if phone is None or phone["type"] != "phone":
        raise LookupError("Choose a paired phone from connect_phones.")
    return phone


def battery(device):
    phone = _phone(device)
    status = phone["status"]
    return {"device": device, "online": phone["online"], "battery": status.get("battery"),
            "charging": status.get("charging"), "reported_at": status.get("at")}


def _require_continuity(device):
    _phone(device)
    if not app_devices.allowed(device, "continuity"):
        raise PermissionError("Enable continuity for this phone in My devices.")


def _queue(device, kind, **data):
    _require_continuity(device)
    device_commands.queue(device, kind, **data)
    return {"ok": True, "queued": True, "device": device}


def send_link(device, url):
    _require_continuity(device)
    checked, _ = connect_continuity.check_url(url)
    return _queue(device, "link", url=checked)


def send_text(device, text):
    if not text or len(text) > 5000:
        raise ValueError("Enter 1 to 5000 characters to send.")
    return _queue(device, "text", text=text)


def _file_to_send(path):
    """The real path of a file the assistant may offer to a phone. Stricter than Desktop's own "Send to": there the
    owner picks the file, here a model does, so it must be in an approved folder and never in a private place."""
    from . import connect_files, tools_files

    if sys.platform != "win32":  # the private-folder fence describes Windows (see connect_files.check_share_root)
        raise PermissionError("Sending PC files to a phone is not available on Linux yet.")
    target = connect_files.canon(tools_files.resolve_path(path))
    if not target.is_file():
        raise ValueError("Choose a single file. For a folder, make a ZIP of it first.")
    if connect_files._private(target):  # noqa: SLF001 - the same fence phones get in shared folders
        raise PermissionError(f"That file is private on this PC or in {ASSISTANT_NAME}'s own folders (its workspace "
                              "too), so it isn't sent. Copy it to Documents or Downloads first if you want to send it.")
    return target


def send_file(device, path):
    _require_continuity(device)
    sent = connect_continuity.send_file(device, str(_file_to_send(path)))
    minutes = connect_continuity.OUTBOX_SECONDS // 60
    return {"ok": True, "queued": True, "device": device, **sent, "expires_in_minutes": minutes,
            "note": f"Offered, not received yet: the phone must connect and download it within {minutes} minutes."}


def _size(count):
    return f"{count} bytes" if count < 1024 else f"{count / 1024:.1f} KB" if count < 1024 ** 2 \
        else f"{count / 1024 ** 2:.1f} MB"


def assess_send_file(args):
    _require_continuity(args["device"])
    target = _file_to_send(args["path"])
    # No standing approval covers this (not connect_send, given for links and text): every file is asked about.
    return Assessment("consequential", f"Send this PC file to {_phone(args['device'])['name']} (phone {args['device']}):\n"
                                       f"{target}\n{_size(target.stat().st_size)}")


def ring(device, action):
    if action not in RING_ACTIONS:
        raise ValueError("Choose start or stop.")
    return _queue(device, RING_ACTIONS[action])


def media(device, action):
    if action not in MEDIA_ACTIONS:
        raise ValueError("Choose play_pause, next or previous.")
    return _queue(device, "media", action=action)


TOOLS = [
    ToolDef("connect_phones", "List paired phones and whether they are online.", phones,
            risk="routine", groups=("connect",)),
    ToolDef("connect_battery", "Read the phone's last reported battery percentage and charging state.", battery,
            PHONE, ("device",), "routine", ("connect",)),
    ToolDef("connect_send_link", "Queue a web link as a notification on a paired phone.", send_link,
            {**PHONE, "url": {"type": "string", "maxLength": connect_continuity.URL_MAX}}, ("device", "url"),
            lambda args: Assessment("consequential", f"Send this link to phone {args['device']}:\n{args['url']!r}",
                                    grant="connect_send"), ("connect",)),
    ToolDef("connect_send_text", "Queue text as a notification on a paired phone.", send_text,
            {**PHONE, "text": {"type": "string", "maxLength": TEXT_MAX}}, ("device", "text"),
            lambda args: Assessment("consequential", f"Send this text to phone {args['device']}:\n{args['text']!r}",
                                    grant="connect_send"), ("connect",)),
    ToolDef("connect_ring", "Queue a command to start or stop ringing a paired phone.", ring,
            {**PHONE, "action": {"type": "string", "enum": list(RING_ACTIONS)}}, ("device", "action"),
            lambda args: Assessment("consequential", f"{args['action'].capitalize()} ringing phone {args['device']}.",
                                    grant="connect_ring"), ("connect",)),
    ToolDef("connect_media", "Queue play/pause (toggle), next, or previous on a paired phone.", media,
            {**PHONE, "action": {"type": "string", "enum": list(MEDIA_ACTIONS)}}, ("device", "action"),
            lambda args: Assessment("consequential", f"Send media action {args['action']} to phone {args['device']}.",
                                    grant="connect_media"), ("connect",)),
    # Last on purpose: the group's order decides which tools drop out when the offer is full.
    ToolDef("connect_send_file", "Send one PC file to a paired phone (no USB or ADB); it downloads there.", send_file,
            {**PHONE, "path": {"type": "string", "maxLength": 400}}, ("device", "path"), assess_send_file, ("connect",)),
]
