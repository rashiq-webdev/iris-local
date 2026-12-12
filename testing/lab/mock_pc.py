"""A throwaway "PC" for testing the Android app paired, without touching the owner's real Iris install.

It runs the REAL server app and the REAL local-network listener logic (pairing proof, certificate pin, device keys and
signatures) in a process whose %LOCALAPPDATA% points at a temporary folder, so devices, settings and pairing state are
isolated from the real PC. It listens on loopback only (127.0.0.1) over TLS; the emulator reaches it through
`adb reverse`. Only the network checks of the home-network guard (private address, Windows "Private" profile) are
relaxed, in this process only, because the emulator arrives over loopback.

    python mock_pc.py                 # serve on https://127.0.0.1:18766, code endpoint on http://127.0.0.1:18767/code
    python mock_pc.py --home DIR      # keep state in DIR between runs (default: a fresh temp folder)

Evidence label for anything tested against it: "AI-simulated, emulator, mock PC (real server code, isolated data)".
Never point it at the real LOCALAPPDATA: it refuses.
"""
import argparse
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
REAL = Path(os.environ.get("LOCALAPPDATA", "")) / "OpenJarvisLocal"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", help="folder for this mock PC's state (default: new temp folder)")
    parser.add_argument("--port", type=int, default=18766)
    parser.add_argument("--code-port", type=int, default=18767)
    args = parser.parse_args()

    home = Path(args.home or tempfile.mkdtemp(prefix="iris-mock-pc-")).resolve()
    home.mkdir(parents=True, exist_ok=True)
    if home == REAL.parent or str(home).lower().startswith(str(REAL).lower()):
        sys.exit("Refusing to use the real Iris data folder.")
    os.environ["LOCALAPPDATA"] = str(home)  # jarvis_core.state.ROOT is read from this at import time
    sys.path.insert(0, str(REPO))
    os.chdir(REPO)

    from jarvis_core import connect_lan, connect_pairing, state
    assert Path(state.ROOT).resolve().is_relative_to(home), "state is not isolated"

    # The emulator arrives over loopback: accept it as a home-network client on a Private network (this process only).
    connect_lan.private_address = lambda host: True
    connect_lan.home_addresses = lambda max_age=60: ["127.0.0.1"]

    import uvicorn
    import voice_call_server

    connect_lan.ensure_cert()
    app = connect_lan.LanGuard(voice_call_server.build_app(manage_displays=False))

    class Codes(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/code":
                self.send_error(404)
                return
            issued = connect_pairing.start()
            body = json.dumps({"code": issued["code"], "expires_in": issued["expires_in"],
                               "address": f"https://127.0.0.1:{args.port}",
                               "fingerprint": connect_lan.fingerprint()}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    threading.Thread(target=HTTPServer(("127.0.0.1", args.code_port), Codes).serve_forever, daemon=True).start()
    print(f"mock PC home: {home}", flush=True)
    print(f"serving https://127.0.0.1:{args.port}  (get a code: http://127.0.0.1:{args.code_port}/code)", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning",
                ssl_certfile=str(connect_lan.CERT), ssl_keyfile=str(connect_lan.KEY))


if __name__ == "__main__":
    main()
