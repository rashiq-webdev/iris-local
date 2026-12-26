#!/usr/bin/env python3
"""First steps with the Iris server on Linux, without the desktop app: open the page, get an AI model, pair a phone.

    iris.py open              the address and PIN to use Iris in this PC's browser
    iris.py model [NAME]      download an AI model and use it (qwen3.5:4b or qwen3.5:9b; picks one for this PC if you don't)
    iris.py pair              let your phone reach this PC over your own Tailscale, then show a pairing code and QR code

It asks the running server through the same routes, checks and confirmations as Iris Desktop. It never runs sudo and never
changes Tailscale: it prints the command for you. Only this Linux account can use it (it signs in with the server's local token).
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
MODELS = {"qwen3.5:4b": "3.3 GB", "qwen3.5:9b": "6.6 GB"}   # the approved everyday models (a test keeps them equal)


class Stop(Exception):
    """A sentence for the user."""


def data_dir():
    if os.environ.get("IRIS_DATA_DIR"):
        return Path(os.environ["IRIS_DATA_DIR"])
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "iris-local"


def use_iris_python():
    """The packages are in Iris's own environment, not in the system Python."""
    python = data_dir() / "venv" / "bin" / "python"
    if not python.exists():
        raise Stop("Iris is not installed for this account yet. Run scripts/linux/install.sh first.")
    if Path(sys.prefix).resolve() != (data_dir() / "venv").resolve():
        os.execv(str(python), [str(python), str(Path(__file__).resolve()), *sys.argv[1:]])


class Server:
    def __init__(self, base=None):
        self.base = base or f"http://127.0.0.1:{os.environ.get('IRIS_PORT', '8765')}"
        self.session = ""

    def ask(self, path, body=None, timeout=30):
        headers = {"Content-Type": "application/json"}
        if self.session:
            headers["Authorization"] = f"Bearer {self.session}"
        request = urllib.request.Request(self.base + path, headers=headers, data=None if body is None else json.dumps(body).encode())
        try:
            # No proxy: this only ever talks to this PC.
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=timeout) as reply:
                return json.load(reply)
        except urllib.error.HTTPError as error:
            try:
                text = json.load(error).get("error")
            except (ValueError, AttributeError):
                text = ""
            raise Stop(text or f"The Iris server refused (error {error.code}).") from None
        except (OSError, ValueError):
            raise Stop("The Iris server does not answer. Start it:  systemctl --user restart iris-server\n"
                       "See why it stopped:  journalctl --user -u iris-server -n 50") from None

    def sign_in(self):
        self.ask("/api/v1/health")
        try:
            token = (data_dir() / "local-hud-token").read_text(encoding="utf-8").strip()
        except OSError:
            raise Stop("The server has not made its sign-in file yet. Wait a few seconds and try again.") from None
        self.session = self.ask("/api/v1/session", {"token": token})["session"]
        return self


def open_page(server):
    from jarvis_core import state

    server.ask("/api/v1/health")     # the server makes the PIN when it starts
    print(f"Open this in the browser on this PC:  {server.base}\nSign in with this PIN:  {state.load_settings()['call_pin']}")


def pick_model(hub):
    """The bigger approved model only when Iris's own advice for this PC names it first; otherwise the small one."""
    for model_id in (hub.get("recommendations") or {}).get("balanced") or []:
        if model_id.replace("-", ":", 1) == "qwen3.5:9b":
            return "qwen3.5:9b"
        if model_id.replace("-", ":", 1) == "qwen3.5:4b":
            break
    return "qwen3.5:4b"


def get_model(server, name, ask=input, wait=2):
    server.sign_in()
    name = name or pick_model(server.ask("/api/v1/ai-hub", timeout=120))
    if name not in MODELS:
        raise Stop(f"Choose one of: {', '.join(MODELS)}.")
    if ask(f"Download {name} (about {MODELS[name]}) and use it for chat? [y/N] ").strip().lower() not in ("y", "yes"):
        raise Stop("Nothing was downloaded.")
    try:
        job = server.ask("/api/v1/ai-hub/downloads", {"action": "start", "model": name, "confirmed": True}, timeout=60)
    except Stop as error:
        if "(Ollama) isn't on this PC yet" in str(error):      # tools_misc.ENGINE_MISSING names a button that Linux doesn't have
            raise Stop("The AI engine (Ollama) isn't on this PC yet. Install it: run scripts/linux/install.sh again with "
                       "--install-ollama, then try again.") from None
        raise
    while job.get("running"):
        print(f"\r{job.get('percent') or 0:.0f}%  ", end="", flush=True)
        time.sleep(wait)
        job = server.ask("/api/v1/ai-hub/downloads")["download"]
    print()
    if job.get("state") != "done":
        raise Stop(f"The download stopped: {job.get('error') or job.get('status')}. Run this again: it goes on where it stopped.")
    server.ask("/api/v1/models/choice", {"action": "select", "model": name})
    print(f"{name} is ready. Next: iris.py open. The first answer can take minutes on a PC without a graphics card.")


def phone_address(remote):
    """This PC's address for the phone, or a Stop that says the next step (the same order as Iris Desktop's phone access)."""
    again = "Then run iris.py pair again."
    exe = remote._tailscale()
    if not exe:
        raise Stop(f"Your phone reaches this PC over Tailscale, which is not installed. Install it from tailscale.com/download/linux, "
                   f"then run:  sudo tailscale up\n{again}")
    found = remote._json(exe, "status")
    if found.get("BackendState") != "Running":
        raise Stop(f"Tailscale is not signed in on this PC. Run:  sudo tailscale up\n{again}")
    login, _ = remote.restrict_login()     # before anything is published: only this login may reach the sign-in page
    host = str((found.get("Self") or {}).get("DNSName") or "").rstrip(".").lower()
    if not host:
        raise Stop(f"This PC has no Tailscale name yet. Turn on MagicDNS at login.tailscale.com/admin/dns\n{again}")
    serve = remote._json(exe, "serve", "status") or {}
    if remote.serves_jarvis(serve, host):
        return f"https://{host}"
    if (serve.get("Web") or {}).get(f"{host}:443") or (serve.get("TCP") or {}).get("443"):
        raise Stop("Another program on this PC already uses its Tailscale address, so nothing was changed. "
                   f"To free it, run:  sudo tailscale serve --https=443 off\n{again}")
    raise Stop(f"Let your own devices ({login}) reach Iris, never the internet. Run:\n\n"
               f"    sudo tailscale serve --bg --https=443 {remote.SERVER}\n\n"
               f"If it shows a login.tailscale.com link, open it and allow HTTPS. {again}")


def pair(server, remote, wait=3):
    server.sign_in()
    try:
        address = phone_address(remote)
    except (OSError, ValueError, RuntimeError) as error:
        raise Stop(f"Tailscale did not answer: {str(error)[:200]}") from None
    before = {item["id"] for item in server.ask("/api/v1/connect/devices")["devices"]}
    started = server.ask("/api/v1/connect/pair/start", {})
    print("1. On the phone, install Iris and Tailscale. Sign in to Tailscale with the same account and switch it on.\n"
          f"2. In Iris on the phone, enter this address:  {address}\n"
          "   Or point the phone's camera at the QR code below.\n"
          f"3. Type this code:  {started['code'][:3]} {started['code'][3:]}   (works once, for {started['expires_in'] // 60} minutes)\n")
    try:
        import segno

        segno.make(started["link"], error="m").terminal(compact=True)
    except Exception:  # noqa: BLE001 - the address and code are enough
        pass
    until = time.monotonic() + started["expires_in"]
    try:
        while time.monotonic() < until:
            new = [item for item in server.ask("/api/v1/connect/devices")["devices"] if item["id"] not in before]
            if new:
                print(f"Paired: {new[0]['name']}. It can talk to Iris on this PC.")
                return
            time.sleep(wait)
    except KeyboardInterrupt:
        server.ask("/api/v1/connect/pair/cancel", {})
        raise Stop("Pairing cancelled.") from None
    raise Stop("The code expired. Run iris.py pair again for a new one.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("open", "model", "pair"))
    parser.add_argument("name", nargs="?", default="", help="with model: qwen3.5:4b or qwen3.5:9b")
    args = parser.parse_args(argv)
    try:
        use_iris_python()
        sys.path.insert(0, str(APP))
        if args.action == "open":
            open_page(Server())
        elif args.action == "model":
            get_model(Server(), args.name)
        else:
            from jarvis_core import remote_access

            pair(Server(), remote_access)
    except (Stop, EOFError) as stop:
        print(stop or "Stopped.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
