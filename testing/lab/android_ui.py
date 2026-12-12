"""Black-box Android UI driver for the IRIS testing lab: acts only through what a user can see.

    python testing/lab/android_ui.py --serial emulator-5554 --log run.jsonl ui
    ... tap "Settings" | tapxy X Y | type "text" | back | scroll down|up | shot out.png | wait 2 | launch

Every call appends one JSON line (time, action, args, result) so a run yields interaction counts and evidence. `ui` lists the
visible elements (text, content description, clickable, bounds) from uiautomator: nothing about the app's source or hidden
routes. Never targets the owner's phone unless --serial says so; the default is the emulator.
"""
import argparse, json, os, re, subprocess, sys, time
import xml.etree.ElementTree as ET

PKG = "com.jarvis.local"


def adb(serial, *args, binary=False):
    env = dict(os.environ, ADB_SERVER_PORT=os.environ.get("ADB_SERVER_PORT", "5038"))
    out = subprocess.run(["adb", "-s", serial, *args], capture_output=True, env=env, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return out.stdout if binary else out.stdout.decode("utf-8", "replace")


def elements(serial):
    adb(serial, "shell", "uiautomator", "dump", "/sdcard/iris_ui.xml")
    xml = adb(serial, "shell", "cat", "/sdcard/iris_ui.xml")
    start = xml.find("<?xml")
    root = ET.fromstring(xml[start:]) if start >= 0 else None
    found = []
    for node in (root.iter("node") if root is not None else []):
        text, desc = node.get("text", ""), node.get("content-desc", "")
        if not (text or desc or node.get("clickable") == "true"):
            continue
        m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
        if not m:
            continue
        x1, y1, x2, y2 = map(int, m.groups())
        found.append({"text": text, "desc": desc, "clickable": node.get("clickable") == "true",
                      "bounds": [x1, y1, x2, y2], "center": [(x1 + x2) // 2, (y1 + y2) // 2],
                      "w": x2 - x1, "h": y2 - y1})
    return found


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--serial", default="emulator-5554")
    p.add_argument("--log", default=None)
    p.add_argument("action")
    p.add_argument("args", nargs="*")
    a = p.parse_args()
    s, act, rest = a.serial, a.action, a.args
    result = {}
    if act == "ui":
        result = {"elements": elements(s)}
    elif act == "tap":
        want = rest[0].casefold()
        hits = [e for e in elements(s) if want in (e["text"] + " " + e["desc"]).casefold()]
        if not hits:
            result = {"ok": False, "error": f"nothing visible matches {rest[0]!r}"}
        else:
            e = sorted(hits, key=lambda e: (not e["clickable"], e["w"] * e["h"]))[0]
            adb(s, "shell", "input", "tap", str(e["center"][0]), str(e["center"][1]))
            result = {"ok": True, "tapped": e["text"] or e["desc"], "center": e["center"], "size": [e["w"], e["h"]]}
    elif act == "tapxy":
        adb(s, "shell", "input", "tap", rest[0], rest[1]); result = {"ok": True}
    elif act == "type":
        adb(s, "shell", "input", "text", rest[0].replace(" ", "%s")); result = {"ok": True}
    elif act == "back":
        adb(s, "shell", "input", "keyevent", "KEYCODE_BACK"); result = {"ok": True}
    elif act == "scroll":
        y1, y2 = ("1700", "700") if rest and rest[0] == "down" else ("700", "1700")
        adb(s, "shell", "input", "swipe", "540", y1, "540", y2, "300"); result = {"ok": True}
    elif act == "shot":
        data = adb(s, "exec-out", "screencap", "-p", binary=True)
        open(rest[0], "wb").write(data); result = {"ok": len(data) > 1000, "bytes": len(data), "path": rest[0]}
    elif act == "wait":
        time.sleep(float(rest[0])); result = {"ok": True}
    elif act == "launch":
        adb(s, "shell", "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", "1"); result = {"ok": True}
    else:
        sys.exit(f"unknown action {act}")
    if a.log:
        with open(a.log, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.time(), "action": act, "args": rest, "result": result if act != "ui" else {"n": len(result["elements"])}}) + "\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
