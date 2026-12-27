"""Record the website's how-to videos from the real app, against demo_pc.py (never the owner's Iris).

    python scripts/site_media/record.py NAME... --app DIST --site website/public --token FILE --chrome EXE --out DIR [--log setup.log]

DIST is a copy of desktop/dist whose server address is demo_pc.py's. Writes NAME.mp4 (H.264) and NAME.webp (poster).
"""
import argparse
import base64
import functools
import getpass
import http.server
import io
import json
import re
import threading
import time
import urllib.request
from fractions import Fraction
from pathlib import Path

import av
from PIL import Image
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
FPS = 25
PORT = 1421
PC = "http://127.0.0.1:18765"
PRIVATE = re.compile(r"[\w.-]+\.ts\.net|\b(?:10|100|172|192)\.\d+\.\d+\.\d+\b|[A-Z]:\\Users\\[^\\\s]+|" + re.escape(getpass.getuser()), re.I)
TAURI = """(()=>{ if(window.__TAURI_INTERNALS__) return; const L={};
window.__TAURI_EVENT_PLUGIN_INTERNALS__={unregisterListener(){}};
window.__TAURI_INTERNALS__={metadata:{currentWindow:{label:'main'},currentWebview:{label:'main'}},
 transformCallback(f){const i=Math.floor(Math.random()*1e9);window['_'+i]=f;return i},
 async invoke(c,a){ const T=window.top.demo||{};
  if(c==='plugin:event|listen'){(L[a.event]??=[]).push(a.handler);return a.handler}
  if(c==='local_token')return %s; if(c==='launch_flags')return {};
  if(c==='setup_state')return {installed:!!T.done,other_setup:false,available:true,nvidia:false,ollama_installed:!!T.done,platform:'windows'};
  if(c==='run_setup'){ const t0=Date.now(),real=Date.now.bind(Date),k=T.speed; Date.now=()=>t0+(real()-t0)*k;
    for(const line of T.lines){ for(const h of L['setup-progress']||[])window['_'+h]({event:'setup-progress',id:h,payload:line}); if(line.startsWith('@@'))await new Promise(r=>setTimeout(r,T.gap)) }
    Date.now=real; T.done=true; return null }
  return null }}})();"""


class Site(http.server.SimpleHTTPRequestHandler):
    app = site = None

    def translate_path(self, path):
        path = path.split("?")[0].split("#")[0]
        if path == "/stage.html":
            return str(HERE / "stage.html")
        root, rest = (self.site, path[6:]) if path.startswith("/site/") else (self.app, path.lstrip("/"))
        return str(Path(root) / rest)

    def log_message(self, *args):
        pass


class Film:
    """The stage page plus its frames, as Chromium hands them out with their times."""

    def __init__(self, page):
        self.page, self.frames, self.app = page, [], None
        self.cdp = page.context.new_cdp_session(page)
        self.cdp.on("Page.screencastFrame", self._frame)

    def _frame(self, event):
        self.frames.append((event["metadata"]["timestamp"], event["data"]))
        self.cdp.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})

    def start(self):
        self.cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 95, "maxWidth": 1280, "maxHeight": 800})

    def stop(self):
        self.see()
        self.cdp.send("Page.stopScreencast")
        self.end = time.time()

    def wait(self, seconds):
        self.page.wait_for_timeout(seconds * 1000)

    def see(self):
        """Refuse to go on when the app shows anything of the real PC: a network address, a user name or a path."""
        text = self.app.locator("body").inner_text() if self.app else ""
        found = [m for m in PRIVATE.findall(text) if m != "my-pc.example.ts.net"]
        if found:
            raise SystemExit(f"Something private is on screen ({len(found)} match(es)): not saved.")

    def say(self, number, text, tag=""):
        self.see()
        self.page.evaluate("a=>cap(...a)", [number, text, tag])

    def show(self, target, where="center", after=0.9):
        """Bring what the caption is about into the picture, the way a person scrolls."""
        # Not scrollIntoView: that also scrolls the page the app's frame sits in.
        target.evaluate("""(e,b)=>{let p=e.parentElement;
          while(p&&!(p.scrollHeight>p.clientHeight+4&&/auto|scroll/.test(getComputedStyle(p).overflowY)))p=p.parentElement;
          p=p||document.scrollingElement; const r=e.getBoundingClientRect(),q=p===document.scrollingElement?{top:0}:p.getBoundingClientRect();
          p.scrollBy({top:r.top-q.top-(b==='start'?24:(p.clientHeight-r.height)/2),behavior:'smooth'})}""", where)
        self.wait(after)

    def click(self, target, after=0.6):
        box = target.bounding_box()
        self.page.evaluate("a=>ptr(...a)", [box["x"] + min(box["width"] / 2, 260), box["y"] + box["height"] / 2])
        self.wait(0.85)
        self.page.evaluate("ring()")
        target.click()
        self.wait(after)

    def type(self, target, text):
        self.click(target, 0.2)
        target.press_sequentially(text, delay=45)

    def write(self, out, poster_at):
        out.parent.mkdir(parents=True, exist_ok=True)
        start = self.frames[0][0]
        count = int((self.end - start) * FPS)
        with av.open(str(out), "w", options={"movflags": "+faststart"}) as box:
            video = box.add_stream("libx264", rate=FPS, options={"crf": "25", "preset": "slow", "tune": "animation"})
            video.width, video.height, video.pix_fmt, video.time_base = 1280, 800, "yuv420p", Fraction(1, FPS)
            at, shown, picture = 0, -1, None
            for i in range(count):
                while at + 1 < len(self.frames) and self.frames[at + 1][0] - start <= i / FPS:
                    at += 1
                if at != shown:
                    picture, shown = Image.open(io.BytesIO(base64.b64decode(self.frames[at][1]))).convert("RGB"), at
                if i == int(poster_at * FPS):
                    picture.save(out.with_suffix(".webp"), quality=80, method=6)
                frame = av.VideoFrame.from_image(picture)
                frame.pts = i
                box.mux(video.encode(frame))
            box.mux(video.encode())
        print(f"{out.name}: {count / FPS:.1f} s, {out.stat().st_size // 1024} KB, {len(self.frames)} frames captured")


def server_call(token, path, body):
    """One request to demo_pc.py as the desktop app."""
    def post(url, data, session=""):
        head = {"Content-Type": "application/json", "Origin": "http://tauri.localhost", **({"Authorization": f"Bearer {session}"} if session else {})}
        return json.load(urllib.request.urlopen(urllib.request.Request(PC + url, json.dumps(data).encode(), head), timeout=40))
    return post(path, body, post("/api/v1/session", {"token": token})["session"])


def open_app(film, wait_for):
    film.page.evaluate("document.getElementById('app').src='/index.html'")
    film.app = film.page.frame_locator("#app")
    film.app.get_by_text(wait_for).first.wait_for(timeout=40000)


def install(film, args):
    lines = [line for line in Path(args.log).read_text(encoding="utf-8", errors="replace").splitlines() if line.startswith("@@")]
    steps = 14.0
    film.page.evaluate("d=>window.demo=d", {"lines": lines, "gap": steps * 1000 / len(lines), "speed": 390 / steps, "done": False})
    blocked = lambda route: route.fallback() if film.page.evaluate("demo.done") else route.abort()  # no server before set-up
    server_call(args.key, "/api/v1/setup/update", {"op": "restart"})
    film.page.route(re.compile("127.0.0.1:18765/api/v1/health"), blocked)
    open_app(film, "Set up Iris on this PC")
    film.page.evaluate("document.getElementById('ss').hidden=false;document.getElementById('bar').textContent='Windows'")
    film.say(1, "Open the file you downloaded. Windows warns, because Iris is not code-signed yet.", "Illustration")
    film.wait(0.5)
    film.start()
    film.wait(3.2)
    film.say(1, "Compare the checksum first. Then choose More info, and Run anyway.", "Illustration")
    film.click(film.page.locator("#more"), 0)
    film.page.evaluate("document.getElementById('det').hidden=document.getElementById('run').hidden=false")
    film.wait(1.8)
    film.click(film.page.locator("#run"), 0.3)
    film.page.evaluate("document.getElementById('ss').hidden=true;document.getElementById('bar').textContent='Iris'")
    film.say(2, "Voice and local AI are ticked for you. Untick what you don't want.")
    film.wait(4)
    film.click(film.app.get_by_role("button", name="Set up Iris"), 0.2)
    film.say(3, "Iris sets itself up. No administrator rights needed.", "Sped up: about 6 minutes on our test PC")
    film.app.get_by_text("Welcome to Iris").wait_for(timeout=45000)
    film.say(4, "Done. Iris walks you through the rest.")
    film.wait(3.5)
    film.stop()


def pair(film, args):
    server_call(args.key, "/api/v1/setup/update", {"op": "complete"})
    urllib.request.urlopen(f"{PC}/demo/access/off", timeout=20)
    film.page.evaluate("window.demo={done:true}")
    open_app(film, "Welcome back")
    film.say(1, "On your PC, open Devices, then Pair.")
    film.wait(0.5)
    film.start()
    film.wait(2)
    film.click(film.app.locator(".sidebar button", has_text="Devices"), 1.2)
    film.click(film.app.get_by_role("tab", name="Pair", exact=True), 1.2)
    film.say(1, "The first time only: choose Set up phone access.")
    film.show(film.app.get_by_role("heading", name="Phone access"), "start")
    film.wait(0.8)
    film.click(film.app.get_by_role("button", name="Set up phone access"), 1.8)
    film.click(film.app.get_by_role("button", name="Set up", exact=True), 0.4)
    film.say(1, "It installs Tailscale and asks you to sign in. Only your own account gets in.", "Simulated and shortened")
    film.app.get_by_text("Ready: your phone can reach this PC").wait_for(timeout=15000)
    film.say(2, "On your phone, install Tailscale, sign in with the same account and switch it on.", "Example address")
    film.wait(4.5)
    film.say(3, "On your PC, choose Pair a new device.")
    film.click(film.app.get_by_role("button", name="Pair a new device"), 1.0)
    code = film.app.get_by_label("Pairing code")
    film.show(film.app.get_by_alt_text("Pairing QR code"), "start", 0.4)
    film.say(4, "Point your phone's camera at the QR code and tap the link.", "Example code")
    film.wait(4)
    film.say(4, "Iris opens on the phone. Type the 6 digits there.", "Example code")
    film.show(code)
    film.wait(3.5)
    film.see()
    urllib.request.urlopen(f"{PC}/demo/pair/{code.inner_text().replace(' ', '')}", timeout=20)
    film.app.get_by_text("Paired. It can only talk to").wait_for(timeout=15000)
    film.show(film.app.get_by_text("Paired. It can only talk to"), after=0.4)
    film.say(5, "Paired. At first, the phone can only talk to Iris.")
    film.wait(2.5)
    film.click(film.app.get_by_role("tab", name="Devices", exact=True), 1.2)
    film.app.get_by_role("heading", name="My phone").scroll_into_view_if_needed()
    film.wait(1.5)
    film.app.locator(".dev-permission").first.scroll_into_view_if_needed()
    film.say(5, "Switch on what else it may do. You can remove the phone at any time.")
    film.wait(4)
    film.stop()


SCENES = {"install-windows": (install, 9.0), "pair-phone": (pair, 28.6)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("names", nargs="+", choices=SCENES)
    for name in ("--app", "--site", "--token", "--chrome", "--out"):
        parser.add_argument(name, required=True)
    parser.add_argument("--log")
    args = parser.parse_args()
    args.key = Path(args.token).read_text(encoding="utf-8").strip()
    Site.app, Site.site = args.app, args.site
    server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), functools.partial(Site))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with sync_playwright() as play:
        browser = play.chromium.launch(executable_path=args.chrome)
        for name in args.names:
            scene, poster = SCENES[name]
            context = browser.new_context(viewport={"width": 1280, "height": 800}, color_scheme="dark")
            context.add_init_script(TAURI % json.dumps(args.key))
            page = context.new_page()
            page.set_default_timeout(12000)
            page.goto(f"http://127.0.0.1:{PORT}/stage.html")
            film = Film(page)
            scene(film, args)
            film.write(Path(args.out) / f"{name}.mp4", poster)
            context.close()
        browser.close()


if __name__ == "__main__":
    main()
