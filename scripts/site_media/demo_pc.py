"""The real Iris server with empty, separate data, for recording the website's videos (never the owner's Iris).

    python scripts/site_media/demo_pc.py --home DIR [--port 18765]

%LOCALAPPDATA% points at DIR in this process only, and it listens on loopback only.
"""
import argparse
import os
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
REAL = Path(os.environ.get("LOCALAPPDATA", "")) / "OpenJarvisLocal"

parser = argparse.ArgumentParser()
parser.add_argument("--home", required=True)
parser.add_argument("--port", type=int, default=18765)
args = parser.parse_args()
home = Path(args.home).resolve()
if home == REAL.parent or str(home).lower().startswith(str(REAL).lower()):
    sys.exit("Refusing to use the real Iris data folder.")
home.mkdir(parents=True, exist_ok=True)
os.environ["LOCALAPPDATA"] = str(home)
os.environ["COMPUTERNAME"] = "MY-PC"
sys.path.insert(0, str(REPO))
os.chdir(REPO)

from jarvis_core import state  # noqa: E402
assert Path(state.ROOT).resolve().is_relative_to(home), "state is not isolated"
import socket  # noqa: E402
socket.gethostname = lambda: "MY-PC"
import uvicorn  # noqa: E402
import voice_call_server  # noqa: E402

from jarvis_core import connect_pairing, phone_addresses, remote_access  # noqa: E402

# Never show this PC's real network addresses: a made-up Tailscale name, and no other address at all.
HOST = "my-pc.example.ts.net"
ACCESS = {"on": True}       # /demo/access/off: a PC where phone access was never set up
remote_access._tailscale = lambda: "tailscale" if ACCESS["on"] else None
remote_access._json = lambda exe, *what: (
    {"Web": {f"{HOST}:443": {"Handlers": {"/": {"Proxy": remote_access.SERVER}}}}} if what[0] == "serve"
    else {"BackendState": "Running", "Self": {"DNSName": HOST}, "CertDomains": [HOST]})
phone_addresses.candidates = lambda qr=None: []

# "Set up phone access" really installs and signs in to Tailscale. Here its steps only show their sentences: this PC's own Tailscale
# is never touched and no page opens. The video says that this part is simulated.
from jarvis_core import phone_access  # noqa: E402


def pretend(message, seconds, then=lambda: None):
    def step(job):
        phone_access._say(job, message=message)
        time.sleep(seconds)
        then()
    return step


def publish():
    state.save_settings({"call_tailscale_login": "me@example.com"})     # this demo's own data
    ACCESS["on"] = True


phone_access._install = pretend("Installing Tailscale. Windows asks for your permission: choose Yes.", 2.4)
phone_access._sign_in = pretend("Sign in on the Tailscale page in your browser. Use the same account on your phone.", 2.6)
phone_access._publish = pretend("Letting your phone reach this PC.", 1.2, publish)
phone_access._check = pretend("Letting your phone reach this PC.", 0.2)
phone_access._open = lambda link: None

# Coding agents keep their sessions in the user's own folder, not in Iris's data: their names are the owner's work.
from jarvis_core import tools_misc  # noqa: E402
tools_misc.claude_code_sessions = lambda *a, **k: []


class NoRows(dict):
    """The Codex rows, always empty here."""
    def update(self, *a, **k):
        pass


voice_call_server.CODEX = NoRows(rows=[], at=0.0)

voice_call_server.ensure_local_token()
inner = voice_call_server.build_app(manage_displays=False)
APP_ORIGIN, PAGE = b"http://tauri.localhost", b"http://127.0.0.1:1421"


def phone_key():
    """A new key for the stand-in phone, as a real phone makes for itself."""
    import base64
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    return base64.b64encode(ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).decode()


async def app(scope, receive, send):
    """The recorder's page is not the desktop app's window: present its requests as the app's, for this process only."""
    if scope["type"] not in ("http", "websocket"):
        return await inner(scope, receive, send)
    if scope["path"].startswith("/demo/pair/"):  # the recorder's stand-in phone enters the code it sees
        connect_pairing.redeem(code=scope["path"].rsplit("/", 1)[1], name="My phone", public_key=phone_key())
        await send({"type": "http.response.start", "status": 204, "headers": []})
        return await send({"type": "http.response.body", "body": b""})
    if scope["path"] == "/demo/access/off":
        ACCESS["on"] = False
        phone_access._job = {}
        await send({"type": "http.response.start", "status": 204, "headers": []})
        return await send({"type": "http.response.body", "body": b""})
    seen = dict(scope["headers"])
    own = {b"origin": APP_ORIGIN, b"host": b"127.0.0.1:8765"}  # the server answers only to its own names and port
    scope = {**scope, "headers": [(k, own.get(k, v)) for k, v in scope["headers"]]}

    async def out(message):
        if message["type"] == "http.response.start" and seen.get(b"origin") == PAGE:
            kept = [(k, v) for k, v in message["headers"] if k.lower() != b"access-control-allow-origin"]
            message = {**message, "headers": kept + [(b"access-control-allow-origin", PAGE)]}
        await send(message)
    await inner(scope, receive, out)


uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
