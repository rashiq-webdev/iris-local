"""Android device management over the dedicated ADB server (port 5038).

`adb shell` joins its arguments into one command for the device's sh, so every
device-side argument here is single-quoted by `_quote`. Calls, installs, taps,
swipes, text entry and screenshots are consequential; message tools only open
drafts and never press Send.
"""
from datetime import datetime
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import quote as url_quote

from . import state
from .tooling import Assessment, ToolDef
from .branding import ASSISTANT_NAME

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/android-adb-caller/scripts"))
import make_call  # noqa: E402

KNOWN_APPS = {"chrome": "com.android.chrome", "youtube": "com.google.android.youtube", "whatsapp": "com.whatsapp",
              "gmail": "com.google.android.gm", "maps": "com.google.android.apps.maps", "camera": None,
              "spotify": "com.spotify.music", "photos": "com.google.android.apps.photos",
              "play store": "com.android.vending", "telegram": "org.telegram.messenger"}
KEYS = {"home": 3, "back": 4, "recent_apps": 187, "play_pause": 85, "next_track": 87, "previous_track": 88,
        "volume_up": 24, "volume_down": 25, "mute": 164, "wake": 224, "sleep": 223, "enter": 66}
PAGES = {"settings": "android.settings.SETTINGS", "wifi": "android.settings.WIFI_SETTINGS",
         "bluetooth": "android.settings.BLUETOOTH_SETTINGS", "battery": "android.intent.action.POWER_USAGE_SUMMARY",
         "display": "android.settings.DISPLAY_SETTINGS", "apps": "android.settings.APPLICATION_SETTINGS",
         "storage": "android.settings.INTERNAL_STORAGE_SETTINGS"}
SAFE_TOKEN = re.compile(r"[A-Za-z0-9._/:=@+-]+")


def _quote(value):
    value = str(value)
    if SAFE_TOKEN.fullmatch(value):
        return value
    return "'" + value.replace("'", "'\\''") + "'"


def adb():
    path = make_call.find_adb()
    if not path:
        raise FileNotFoundError("ADB is not installed")
    return path


def devices():
    return {"devices": make_call.devices(adb())}


def pick(serial=""):
    found = make_call.devices(adb())
    options = [item for item in found if not serial or item["serial"] == serial]
    online = [item for item in options if item["state"] == "device"]
    physical = [item for item in online if item["kind"] != "emulator"]
    choice = physical if len(physical) == 1 else online
    if len(choice) != 1:
        if any(item["state"] == "unauthorized" for item in options):
            raise RuntimeError("Unlock the phone and accept the USB debugging prompt, then retry.")
        raise LookupError(f"Need one online device; found {len(online)}. Pass serial from android_devices.")
    serial = choice[0]["serial"]
    if not re.fullmatch(r"[A-Za-z0-9.:\[\]_-]+", serial):
        raise ValueError("Unsupported device serial")
    return serial


def shell(serial, *parts, timeout=15):
    if state.paused():
        raise RuntimeError(f"{ASSISTANT_NAME} is paused")
    result = make_call.run([adb(), "-s", serial, "shell", " ".join(_quote(part) for part in parts)])
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip()[:500] or "adb shell failed")
    return result.stdout


def _started(output):
    if re.search(r"error|exception|permission denial|unable to resolve|does not exist", output, re.I):
        raise RuntimeError("Android refused the request: " + output.strip()[:300])
    return output


def device_info(serial=""):
    serial = pick(serial)
    props = {key: shell(serial, "getprop", key).strip() for key in
             ("ro.product.manufacturer", "ro.product.model", "ro.build.version.release")}
    battery = {}
    for line in shell(serial, "dumpsys", "battery").splitlines():
        key, _, value = line.strip().partition(":")
        if key in {"level", "temperature", "status", "AC powered", "USB powered", "health"}:
            battery[key.lower().replace(" ", "_")] = value.strip()
    if "temperature" in battery and battery["temperature"].lstrip("-").isdigit():
        battery["temperature_c"] = int(battery.pop("temperature")) / 10
    storage = shell(serial, "df", "-h", "/data").strip().splitlines()[-1:]
    return {"serial": serial, "model": f"{props['ro.product.manufacturer']} {props['ro.product.model']}",
            "android": props["ro.build.version.release"], "battery": battery, "storage_data": storage}


def list_apps(filter="", serial=""):
    serial = pick(serial)
    packages = sorted(line.removeprefix("package:").strip() for line in
                      shell(serial, "pm", "list", "packages", "-3").splitlines() if line.startswith("package:"))
    needle = filter.casefold()
    hits = [name for name in packages if needle in name.casefold()]
    return {"apps": hits[:100], "total": len(hits)}


def _package(serial, app):
    key = app.casefold().strip()
    if key in KNOWN_APPS and KNOWN_APPS[key]:
        return KNOWN_APPS[key]
    if re.fullmatch(r"[A-Za-z][\w]*(\.[A-Za-z_][\w]*)+", app):
        return app
    hits = [name for name in list_apps(key, serial)["apps"]]
    if len(hits) != 1:
        raise LookupError(f"Need one matching app; found {len(hits)}: {', '.join(hits[:6])}")
    return hits[0]


def launch_app(app, serial=""):
    serial = pick(serial)
    if app.casefold().strip() == "camera":
        return {"ok": True, "output": _started(shell(serial, "am", "start", "-a",
                                                     "android.media.action.STILL_IMAGE_CAMERA")).strip()[:200]}
    package = _package(serial, app)
    output = shell(serial, "monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1")
    if "No activities found" in output or "monkey aborted" in output.lower():
        raise RuntimeError(f"{package} has no launchable activity or is not installed")
    return {"ok": True, "launched": package}


def open_page(page, serial=""):
    serial = pick(serial)
    if page == "dialer":
        output = shell(serial, "am", "start", "-a", "android.intent.action.DIAL")
    else:
        output = shell(serial, "am", "start", "-a", PAGES[page])
    _started(output)
    return {"ok": True, "opened": page}


def press_key(key, serial=""):
    serial = pick(serial)
    shell(serial, "input", "keyevent", str(KEYS[key]))
    return {"ok": True, "pressed": key}


def tap(x, y, serial=""):
    serial = pick(serial)
    shell(serial, "input", "tap", str(x), str(y))
    return {"ok": True, "tapped": [x, y]}


def swipe(x1, y1, x2, y2, duration_ms=300, serial=""):
    serial = pick(serial)
    shell(serial, "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(duration_ms))
    return {"ok": True, "swiped": [x1, y1, x2, y2]}


def type_text(text, serial=""):
    if not re.fullmatch(r"[A-Za-z0-9 .,!?@_:/+-]{1,300}", text):
        raise ValueError("Phone text entry supports letters, digits, spaces and . , ! ? @ _ : / + -")
    serial = pick(serial)
    shell(serial, "input", "text", text.replace(" ", "%s"))
    return {"ok": True, "typed_characters": len(text)}


def screenshot(serial=""):
    serial = pick(serial)
    folder = state.ROOT / "workspace" / "phone-screens"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"phone-{datetime.now():%Y%m%d-%H%M%S}.png"
    result = subprocess.run([adb(), "-P", make_call.ADB_PORT, "-s", serial, "exec-out", "screencap", "-p"],
                            capture_output=True, timeout=20, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode or not result.stdout.startswith(b"\x89PNG"):
        raise RuntimeError("The phone did not return a screenshot (it may be locked or protected)")
    target.write_bytes(result.stdout)
    return {"ok": True, "saved": str(target), "bytes": len(result.stdout)}


def _destination(to):
    number, sample = make_call.resolve(to)
    return number, sample


def sms_draft(to, message, serial=""):
    number, _ = _destination(to)
    serial = pick(serial)
    _started(shell(serial, "am", "start", "-a", "android.intent.action.SENDTO", "-d", f"sms:{number}",
                   "--es", "sms_body", message))
    return {"ok": True, "draft_opened_for": "***" + number[-4:], "sent": False,
            "note": "The draft is open on the phone. You press Send yourself."}


def whatsapp_draft(to, message, serial=""):
    number, _ = _destination(to)
    serial = pick(serial)
    url = f"https://wa.me/{number.lstrip('+')}?text={url_quote(message)}"
    _started(shell(serial, "am", "start", "-a", "android.intent.action.VIEW", "-d", url, "-p", "com.whatsapp"))
    return {"ok": True, "draft_opened_for": "***" + number[-4:], "sent": False,
            "note": "WhatsApp opened with the draft. You press Send yourself."}


def prepare_call(target):
    number, sample = make_call.resolve(target)
    try:
        connectivity = make_call.devices(adb())
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        connectivity = f"unverified: {error}"
    return {"dry_run": True, "destination": "***" + number[-4:], "sample_contact": sample,
            "dispatch_blocked": sample, "devices": connectivity}


def place_call(target, dial_only=False, serial=""):
    number, sample = make_call.resolve(target)
    import json

    if sample or number in json.loads(make_call.EXAMPLE.read_text(encoding="utf-8")).values():
        raise PermissionError("Example contact numbers are blocked. Add real contacts first.")
    serial = pick(serial)
    action = "DIAL" if dial_only else "CALL"
    output = shell(serial, "am", "start", "-a", f"android.intent.action.{action}", "-d", f"tel:{number}")
    if "Starting: Intent" not in output:
        raise RuntimeError("Android did not confirm the intent." + (" Try dial_only=true." if action == "CALL" else ""))
    _started(output)
    return {"intent_accepted": action, "destination": "***" + number[-4:],
            "note": "Android accepted the intent. Whether the call connects is not verified."}


def assess_call(args):
    try:
        number, sample = make_call.resolve(args["target"])
        serial = pick(args.get("serial", ""))
    except (ValueError, LookupError, RuntimeError, OSError) as error:
        return Assessment("consequential", f"Call {args['target']} (cannot resolve: {error})")
    verb = "Open the dialer for" if args.get("dial_only") else "Place a phone call to"
    note = "\nThis is a SAMPLE contact and will be blocked." if sample else ""
    return Assessment("consequential", f"{verb} {args['target']} at {number}\non device {serial}.{note}")


def mirror(serial=""):
    serial = pick(serial)
    scrcpy = shutil.which("scrcpy") or next(iter(sorted(
        (Path(os.environ["LOCALAPPDATA"]) / "Microsoft/WinGet/Packages").glob("Genymobile.scrcpy_*/*/scrcpy.exe"))), None)
    if not scrcpy:
        raise FileNotFoundError("scrcpy is not installed. Run setup.ps1 -InstallScrcpy.")
    env = {**os.environ, "ADB": adb(), "ANDROID_ADB_SERVER_PORT": make_call.ADB_PORT}
    subprocess.Popen([str(scrcpy), "-s", serial, "--window-title", f"{ASSISTANT_NAME} phone mirror"], env=env,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return {"ok": True, "mirroring": serial}


def pull_file(phone_path, serial=""):
    if not re.fullmatch(r"/sdcard/(Download|DCIM|Pictures|Documents|Music|Movies)/[^\n'\"]{1,200}", phone_path) \
            or ".." in phone_path:
        raise ValueError("Pull files from /sdcard/Download, DCIM, Pictures, Documents, Music or Movies")
    serial = pick(serial)
    folder = state.ROOT / "workspace" / "from-phone"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / Path(phone_path).name
    if target.exists():
        raise FileExistsError(f"{target} already exists")
    result = make_call.run([adb(), "-s", serial, "pull", phone_path, str(target)])
    if result.returncode or not target.exists():
        raise RuntimeError((result.stderr or result.stdout).strip()[:300] or "adb pull failed")
    return {"ok": True, "saved": str(target)}


def push_file(path, serial=""):
    from .tools_files import resolve_path

    source = resolve_path(path)
    if not source.is_file():
        raise ValueError("Push a single file")
    serial = pick(serial)
    result = make_call.run([adb(), "-s", serial, "push", str(source), "/sdcard/Download/"])
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip()[:300] or "adb push failed")
    return {"ok": True, "pushed_to": f"/sdcard/Download/{source.name}"}


def install_apk(path, serial=""):
    from .tools_files import resolve_path

    source = resolve_path(path)
    if source.suffix.casefold() != ".apk":
        raise ValueError("Choose an .apk file")
    serial = pick(serial)
    result = make_call.run([adb(), "-s", serial, "install", "-r", str(source)])
    output = (result.stdout + result.stderr).strip()
    return {"ok": result.returncode == 0 and "Success" in output, "output": output[-500:]}


SERIAL = {"serial": {"type": "string", "maxLength": 64}}
TARGET = {"type": "string", "maxLength": 60, "description": "contact name or phone number"}
TOOLS = [
    ToolDef("android_devices", "List ADB devices and whether they are authorized.", devices, groups=("android",)),
    ToolDef("android_device_info", "Phone model, Android version, battery level and temperature, storage.",
            device_info, {**SERIAL}, groups=("android",)),
    ToolDef("android_list_apps", "List installed phone apps (package names).", list_apps,
            {"filter": {"type": "string", "maxLength": 60}, **SERIAL}, groups=("android",)),
    ToolDef("android_launch_app", "Open a phone app such as Chrome, YouTube, WhatsApp, camera or a package name.",
            launch_app, {"app": {"type": "string", "maxLength": 100}, **SERIAL}, ("app",), "routine", ("android",)),
    ToolDef("android_open_page", "Open the phone dialer or a phone settings page.", open_page,
            {"page": {"type": "string", "enum": ["dialer", *PAGES]}, **SERIAL}, ("page",), "routine", ("android",)),
    ToolDef("android_key", "Press Home, Back, recent apps, media or volume keys on the phone.", press_key,
            {"key": {"type": "string", "enum": list(KEYS)}, **SERIAL}, ("key",), "routine", ("android",)),
    ToolDef("android_tap", "Tap screen coordinates on the phone.", tap,
            {"x": {"type": "integer", "minimum": 0, "maximum": 5000},
             "y": {"type": "integer", "minimum": 0, "maximum": 5000}, **SERIAL}, ("x", "y"),
            lambda args: Assessment("consequential", f"Tap the phone screen at ({args['x']}, {args['y']})",
                                    grant="android_input"), ("android",)),
    ToolDef("android_swipe", "Swipe on the phone screen.", swipe,
            {name: {"type": "integer", "minimum": 0, "maximum": 5000} for name in ("x1", "y1", "x2", "y2")}
            | {"duration_ms": {"type": "integer", "minimum": 50, "maximum": 3000}, **SERIAL},
            ("x1", "y1", "x2", "y2"),
            lambda args: Assessment("consequential", f"Swipe on the phone from ({args['x1']}, {args['y1']}) to "
                                    f"({args['x2']}, {args['y2']})", grant="android_input"), ("android",)),
    ToolDef("android_type_text", "Type text into the focused phone field.", type_text,
            {"text": {"type": "string", "maxLength": 300}, **SERIAL}, ("text",),
            lambda args: Assessment("consequential", f"Type on the phone:\n{args['text']}", grant="android_input"),
            ("android",)),
    ToolDef("android_screenshot", f"Save a phone screenshot to the {ASSISTANT_NAME} workspace.", screenshot, {**SERIAL},
            risk=lambda args: Assessment("consequential", "Capture the phone screen and save it on this PC",
                                         grant="screen_capture"), groups=("android", "vision"), timeout=30),
    ToolDef("android_sms_draft", "Open an SMS draft to a contact on the phone (does not send).", sms_draft,
            {"to": TARGET, "message": {"type": "string", "maxLength": 1000}, **SERIAL}, ("to", "message"), "routine",
            ("android", "comms")),
    ToolDef("android_whatsapp_draft", "Open a WhatsApp chat with a drafted message (does not send).", whatsapp_draft,
            {"to": TARGET, "message": {"type": "string", "maxLength": 1000}, **SERIAL}, ("to", "message"), "routine",
            ("android", "comms")),
    ToolDef("android_prepare_call", "Dry run of a phone call: resolves the contact or number and reports phone "
            "status. Never calls. Works even when no phone is connected.",
            prepare_call, {"target": TARGET}, ("target",), groups=("android", "comms")),
    ToolDef("android_call", "Place a phone call (or open the dialer with dial_only) after your confirmation.",
            place_call, {"target": TARGET, "dial_only": {"type": "boolean"}, **SERIAL}, ("target",), assess_call,
            ("android", "comms")),
    ToolDef("android_mirror", "Mirror the phone screen on this PC with scrcpy.", mirror, {**SERIAL},
            risk="routine", groups=("android",)),
    ToolDef("android_pull_file", "Copy a file from the phone's Download/DCIM/Pictures/Documents to the workspace.",
            pull_file, {"phone_path": {"type": "string", "maxLength": 240}, **SERIAL}, ("phone_path",), "routine",
            ("android",), timeout=120),
    # Sends a PC file off the PC (audit L10): asked first, or a standing "android_files" grant.
    ToolDef("android_push_file", "Copy a PC file to the phone's Download folder.", push_file,
            {"path": {"type": "string", "maxLength": 400}, **SERIAL}, ("path",),
            lambda args: Assessment("consequential", f"Copy this PC file to the phone's Download folder:\n{args['path']}",
                                    grant="android_files"),
            ("android",), timeout=120),
    ToolDef("android_install_apk", "Install an APK file from an approved PC folder.", install_apk,
            {"path": {"type": "string", "maxLength": 400}, **SERIAL}, ("path",),
            lambda args: Assessment("consequential", f"Install this APK on the phone:\n{args['path']}"),
            ("android",), timeout=180),
]
