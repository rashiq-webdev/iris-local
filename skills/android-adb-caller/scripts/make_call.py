"""Discover Android devices and prepare or interactively dispatch a phone intent."""
import argparse
import difflib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from jarvis_core.data_root import data_root  # noqa: E402

ROOT = data_root()
CONTACTS = ROOT / "contacts.json"
EXAMPLE = Path(__file__).resolve().parents[1] / "contacts.example.json"
ADB_PORT = "5038"


def normalize(number):
    plain = r"[0-9]+(?:[ -][0-9]+)*"
    grouped = rf"(?:[0-9]+[ -]?)?\([0-9]+\)[ -]?{plain}"
    if len(number) > 26 or not re.fullmatch(rf"\+?(?:{plain}|{grouped})", number):
        raise ValueError("Invalid phone number format")
    digits = re.sub(r"[ ()-]", "", number)
    if re.fullmatch(r"[6-9][0-9]{9}", digits):
        return "+91" + digits
    if re.fullmatch(r"\+[1-9][0-9]{7,14}", digits):
        return digits
    raise ValueError("Use a 10-digit Indian mobile number or an international number with +")


def contact_key(text):
    return " ".join(text.casefold().split())


def read_contacts():
    sample = not CONTACTS.exists()
    path = EXAMPLE if sample else CONTACTS
    contacts = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(contacts, dict):
        raise ValueError("Contacts must be a JSON object")
    return contacts, sample


def resolve(target):
    target = target.strip(" ")
    if re.match(r"^[+(0-9]", target):
        return normalize(target), False
    contacts, sample = read_contacts()
    names = {}
    for name, entry in contacts.items():
        details = {"number": entry} if isinstance(entry, str) else entry
        if not isinstance(details, dict) or not isinstance(details.get("number"), str):
            raise ValueError("Invalid contact entry")
        aliases = details.get("aliases", [])
        if not isinstance(aliases, list) or not all(isinstance(alias, str) for alias in aliases):
            raise ValueError("Invalid contact aliases")
        number = normalize(details["number"])
        for alias in [name, *aliases]:
            names.setdefault(contact_key(alias), set()).add(number)
    key = contact_key(target)
    if key in names and len(names[key]) == 1:
        return next(iter(names[key])), sample
    suggestions = difflib.get_close_matches(key, names, n=4, cutoff=0.65)
    raise ValueError("Use an exact, unambiguous name. Possible matches: " + (", ".join(suggestions) or "none"))


def find_adb():
    adb = shutil.which("adb")
    if adb:
        return adb
    win_get = ROOT.parent / "Microsoft" / "WinGet" / "Packages"
    paths = sorted(win_get.glob("Google.PlatformTools_*/platform-tools/adb.exe"))
    return str(paths[0]) if len(paths) == 1 else None


def run(argv):
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in {"ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_ADDRESS", "ANDROID_ADB_SERVER_PORT", "ADB_VENDOR_KEYS"}}
    return subprocess.run([argv[0], "-P", ADB_PORT, *argv[1:]], env=env, shell=False,
                          capture_output=True, text=True, timeout=15, check=False,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def devices(adb):
    if not adb:
        raise ValueError("ADB executable is missing")
    result = run([adb, "devices", "-l"])
    if result.returncode:
        raise ValueError("ADB device discovery failed")
    found = []
    for line in result.stdout.splitlines():
        match = re.match(r"^(\S+)\s+(device|unauthorized|offline|recovery|sideload)(?:\s|$)", line)
        if match:
            serial, state = match.groups()
            kind = "emulator" if serial.startswith("emulator-") else "physical or paired device"
            found.append({"serial": serial, "state": state, "kind": kind})
    return found


def execute(args):
    adb = find_adb()
    if args.devices:
        return {"devices": devices(adb)}
    if args.list_contacts:
        contacts, sample = read_contacts()
        return {"contacts": list(contacts), "sample": sample}
    if not args.target:
        raise ValueError("Provide a contact or number")
    number, sample = resolve(args.target)
    masked = "***" + number[-4:]
    if args.dry_run:
        try:
            connectivity = {"devices": devices(adb)}
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            connectivity = {"unverified": str(error)}
        return {"dry_run": True, "destination": masked, "sample": sample, **connectivity}
    if sample or number in json.loads(EXAMPLE.read_text(encoding="utf-8")).values():
        raise ValueError("Example numbers are blocked for dispatch")
    options = [device for device in devices(adb) if not args.serial or device["serial"] == args.serial]
    if len(options) == 1 and options[0]["state"] == "unauthorized":
        raise ValueError("Unlock the phone and accept the USB debugging authorization prompt, then retry.")
    if len(options) != 1 or options[0]["state"] != "device":
        raise ValueError("Select one authorized, online device using --devices and --serial")
    serial = options[0]["serial"]
    if not re.fullmatch(r"[A-Za-z0-9.:\[\]_-]+", serial):
        raise ValueError("Unsupported device serial")
    if (ROOT / "paused").exists():
        raise ValueError("Iris is paused")
    action = "DIAL" if args.dial_only else "CALL"
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise ValueError("Dispatch requires an interactive terminal")
    print(f"Confirm {action} to {number} on {serial} by typing the complete number.", file=sys.stderr)
    if input() != number:
        raise ValueError("Confirmation denied")
    if (ROOT / "paused").exists():
        raise ValueError("Iris is paused")
    args_for_adb = [adb, "-s", serial, "shell", "am", "start", "-a", f"android.intent.action.{action}", "-d", f"tel:{number}"]
    try:
        result = run(args_for_adb)
    except subprocess.TimeoutExpired:
        raise ValueError("ADB timed out. Intent acceptance is unknown.") from None
    output = result.stdout + result.stderr
    if result.returncode or "Starting: Intent" not in output or re.search(r"error|exception|permission denial|unable to resolve", output, re.I):
        hint = " Try --dial-only for manual dialing." if action == "CALL" else ""
        raise ValueError("Android did not confirm accepting the intent." + hint)
    return {"intent_accepted": action, "destination": masked}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", nargs="?")
    parser.add_argument("--serial")
    modes = parser.add_mutually_exclusive_group()
    for flag in ("dry-run", "devices", "list-contacts", "dial-only"):
        modes.add_argument("--" + flag, action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        result, code = execute(args), 0
    except (OSError, ValueError, subprocess.TimeoutExpired, EOFError) as error:
        result, code = {"error": str(error)}, 1
    print(json.dumps(result, indent=None if args.json else 2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
