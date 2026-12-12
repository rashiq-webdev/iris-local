"""Windows desktop-app smoke test through Tauri WebDriver (tauri-driver + msedgedriver), W3C WebDriver over plain HTTP (standard library only).

Evidence label for results: AI-simulated user, real desktop app on this PC, real local server. It only NAVIGATES: it clicks the
main navigation items and Help, takes a screenshot of each screen and records visible text and any element it could not find. It does
not press buttons that act on the PC, send messages, change settings or approve anything.

The desktop app is a single-instance app: a running Iris window would swallow the launch. Pass --allow-close to let the script ask
a running Iris desktop window to exit first (it is not restarted by this script).

    python windows_ui_smoke.py --out RUN_DIR [--allow-close]

Tools live in %LOCALAPPDATA%\\OpenJarvisLocal\\lab-tools (tauri-driver.exe under bin\\, edgedriver\\msedgedriver.exe).
"""
import argparse, base64, json, os, subprocess, sys, time, urllib.request
from pathlib import Path

LAB = Path(os.environ["LOCALAPPDATA"]) / "OpenJarvisLocal" / "lab-tools"
DRIVER = LAB / "bin" / "tauri-driver.exe"
NATIVE = LAB / "edgedriver" / "msedgedriver.exe"
ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "desktop" / "src-tauri" / "target" / "release" / "iris-desktop.exe"
PORT = 4444
NAV = ["Home", "Ask Iris", "AI Hub", "Devices", "Activity", "Settings", "Help"]


def call(method, path, body=None, timeout=60):
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}").get("value")


def running():
    out = subprocess.run(["tasklist", "/fi", "imagename eq iris-desktop.exe", "/fo", "csv", "/nh"], capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    return "iris-desktop.exe" in out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--out", required=True); ap.add_argument("--allow-close", action="store_true")
    a = ap.parse_args(); out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    for need in (DRIVER, NATIVE, APP):
        if not need.exists():
            sys.exit(f"missing: {need}")
    if running():
        if not a.allow_close:
            sys.exit("Iris desktop is running (single-instance): rerun with --allow-close to ask it to exit first.")
        subprocess.run(["taskkill", "/im", "iris-desktop.exe"], capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # polite close, no /f
        time.sleep(4)
        if running():
            sys.exit("Iris desktop did not exit; not forcing it.")
    drv = subprocess.Popen([str(DRIVER), "--port", str(PORT), "--native-driver", str(NATIVE)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    report = {"screens": [], "app": str(APP)}
    sid = None
    try:
        for _ in range(40):
            try:
                call("GET", "/status", timeout=2); break
            except Exception:
                time.sleep(0.5)
        value = call("POST", "/session", {"capabilities": {"alwaysMatch": {"browserName": "wry", "tauri:options": {"application": str(APP)}}}})
        sid = value["sessionId"]
        time.sleep(4)
        def find(text):
            xp = f"//*[self::button or self::a or @role='tab' or @role='button'][normalize-space()='{text}' or @aria-label='{text}']"
            try:
                els = call("POST", f"/session/{sid}/elements", {"using": "xpath", "value": xp})
                return els[0] if els else None
            except Exception:
                return None
        for name in NAV:
            row = {"screen": name}
            el = find(name)
            if el is None:
                row["found"] = False
            else:
                row["found"] = True
                call("POST", f"/session/{sid}/element/{list(el.values())[0]}/click", {})
                time.sleep(1.5)
            shot = call("GET", f"/session/{sid}/screenshot")
            (out / f"win_{name.replace(' ', '_')}.png").write_bytes(base64.b64decode(shot))
            body = call("POST", f"/session/{sid}/execute/sync", {"script": "return document.body.innerText.slice(0, 4000);", "args": []})
            row["text_chars"] = len(body or ""); row["text_sample"] = (body or "")[:300]
            report["screens"].append(row)
            print(name, row["found"], row["text_chars"], flush=True)
    finally:
        if sid:
            try: call("DELETE", f"/session/{sid}")
            except Exception: pass
        drv.terminate()
    json.dump(report, open(out / "windows_ui_smoke.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
