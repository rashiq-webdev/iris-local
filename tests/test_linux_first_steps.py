"""scripts/linux/iris.py: the first steps on Linux without the desktop app, against the real server routes. Tailscale, Ollama and
the phone are fakes: nothing is downloaded, published or paired for real."""
import base64
import contextlib
import http.server
import importlib.util
import io
import re
import threading
import unittest
from pathlib import Path
from unittest import mock

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

import ollama_runtime
import voice_call_server as vcs
from jarvis_core import app_devices, connect_pairing, model_downloads, models, remote_access, state, tools_misc
from tests.test_core import IsolatedState
from tests.web_client import TestClient

LINUX = Path(__file__).resolve().parents[1] / "scripts" / "linux"
SPEC = importlib.util.spec_from_file_location("iris_linux_first_steps", LINUX / "iris.py")
iris = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(iris)
PHONE_KEY = base64.b64encode(ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
    serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)).decode()
HOST = "my-pc.example.ts.net"
OURS = {"Web": {f"{HOST}:443": {"Handlers": {"/": {"Proxy": remote_access.SERVER}}}}}


class RealRoutes(iris.Server):
    """The same requests, answered by the real app in memory instead of over a socket."""

    def __init__(self, app):
        super().__init__("http://127.0.0.1:8765")
        self.client = TestClient(app, client=("127.0.0.1", 50123))

    def ask(self, path, body=None, timeout=30):
        headers = {"Authorization": f"Bearer {self.session}"} if self.session else {}
        reply = self.client.request("GET" if body is None else "POST", path, headers=headers, json=body)
        if reply.status_code >= 400:
            raise iris.Stop(reply.json().get("error"))
        return reply.json()


class FirstSteps(IsolatedState):
    def setUp(self):
        super().setUp()
        self.backend, self.serve = "Running", {}
        (self.root / "local-hud-token").write_text("local-token", encoding="utf-8")
        for patch in (mock.patch.object(vcs, "_sessions", vcs._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(vcs, "LOCAL_TOKEN", self.root / "local-hud-token"),
                      mock.patch.dict("os.environ", {"IRIS_DATA_DIR": str(self.root)}),
                      mock.patch.object(remote_access, "_tailscale", return_value="/usr/bin/tailscale"),
                      mock.patch.object(remote_access, "_json", side_effect=self.tailscale)):
            patch.start()
            self.addCleanup(patch.stop)
        self.server = RealRoutes(vcs.build_app())

    def tailscale(self, exe, *args):
        if args[0] == "serve":
            return self.serve
        return {"BackendState": self.backend, "Self": {"DNSName": HOST + ".", "UserID": 7},
                "User": {"7": {"LoginName": "owner@example.com"}}}

    def stop(self, call):
        with self.assertRaises(iris.Stop) as raised, contextlib.redirect_stdout(io.StringIO()):
            call()
        return str(raised.exception)

    def test_every_missing_phone_step_names_the_command_to_run(self):
        with mock.patch.object(remote_access, "_tailscale", return_value=None):
            self.assertIn("sudo tailscale up", self.stop(lambda: iris.pair(self.server, remote_access)))
        self.backend = "NeedsLogin"
        self.assertIn("sudo tailscale up", self.stop(lambda: iris.pair(self.server, remote_access)))
        self.assertFalse(state.load_settings().get("call_tailscale_login"))
        self.backend = "Running"
        said = self.stop(lambda: iris.pair(self.server, remote_access))
        self.assertIn(f"sudo tailscale serve --bg --https=443 {remote_access.SERVER}", said)
        self.assertEqual(state.load_settings()["call_tailscale_login"], "owner@example.com", "limited before anything is published")
        self.serve = {"Web": {f"{HOST}:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:3000"}}}}}
        self.assertIn("Another program", self.stop(lambda: iris.pair(self.server, remote_access)))

    def test_pairing_shows_the_address_and_a_code_that_works(self):
        self.serve, out = OURS, io.StringIO()

        def phone(_seconds):     # what the phone does while the command waits
            code = re.search(r"Type this code:  (\d{3}) (\d{3})", out.getvalue())
            connect_pairing.redeem(code="".join(code.groups()), name="Test phone", public_key=PHONE_KEY)

        with contextlib.redirect_stdout(out), mock.patch.object(iris.time, "sleep", side_effect=phone):
            iris.pair(self.server, remote_access)
        self.assertIn(f"enter this address:  https://{HOST}", out.getvalue())
        self.assertIn("Paired: Test phone", out.getvalue())
        self.assertEqual([item["grants"] for item in app_devices.devices()], [["assistant"]])

    def test_a_model_is_downloaded_only_after_yes_and_then_used(self):
        job = {"running": False, "state": "done"}
        with mock.patch.object(tools_misc, "start_engine"), \
                mock.patch.object(model_downloads, "start") as start, mock.patch.object(model_downloads, "status", return_value=job), \
                mock.patch("jarvis_server.model_manager._installed", return_value={"qwen3.5:4b"}):
            self.assertIn("Nothing", self.stop(lambda: iris.get_model(self.server, "qwen3.5:4b", ask=lambda _q: "")))
            start.assert_not_called()
            with contextlib.redirect_stdout(io.StringIO()):
                iris.get_model(self.server, "qwen3.5:4b", ask=lambda _q: "y")
        start.assert_called_once_with("qwen3.5:4b", confirmed=True)
        self.assertEqual(state.load_settings()["everyday_ollama_model"], "qwen3.5:4b")

    def test_without_the_ai_engine_it_names_the_command_that_installs_it(self):
        with mock.patch.object(ollama_runtime, "ensure_running", side_effect=RuntimeError("missing")), \
                mock.patch.object(ollama_runtime, "installed", return_value=False), mock.patch.object(model_downloads, "start") as start:
            said = self.stop(lambda: iris.get_model(self.server, "qwen3.5:4b", ask=lambda _q: "y"))
        self.assertIn("--install-ollama", said)
        self.assertNotIn("Settings, About", said)
        start.assert_not_called()

    def test_a_refusal_is_shown_in_the_servers_words_and_a_stopped_server_with_the_fix(self):
        class Refuses(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(409)
                self.end_headers()
                self.wfile.write(b'{"error": "Iris is paused. Tap Resume first."}')

            def log_message(self, *args):
                pass

        listener = http.server.HTTPServer(("127.0.0.1", 0), Refuses)
        threading.Thread(target=listener.serve_forever, daemon=True).start()
        server = iris.Server(f"http://127.0.0.1:{listener.server_port}")
        self.assertEqual(self.stop(lambda: server.ask("/x", {})), "Iris is paused. Tap Resume first.")
        listener.shutdown()
        listener.server_close()
        self.assertIn("systemctl --user restart iris-server", self.stop(lambda: server.ask("/x", {}, timeout=5)))

    def test_the_offered_models_are_the_approved_ones(self):
        self.assertEqual(set(iris.MODELS), set(models.MODELS))
        self.assertEqual(iris.pick_model({"recommendations": {"balanced": ["qwen3.5-9b", "qwen3.5-4b"]}}), "qwen3.5:9b")
        self.assertEqual(iris.pick_model({"recommendations": {"balanced": ["qwen3.5-4b", "qwen3.5-9b"]}}), "qwen3.5:4b")
        self.assertEqual(iris.pick_model({}), "qwen3.5:4b")

    def test_the_installer_ends_with_these_steps_not_a_design_document(self):
        summary = (LINUX / "install.sh").read_text(encoding="utf-8").split("summary() {")[1].split("\n}")[0]
        for step in ("open", "model", "pair"):
            self.assertIn(f"$APP/scripts/linux/iris.py {step}", summary)
        self.assertNotIn("ANDROID_FLOW", summary)
        self.assertNotIn("--show-pin", summary)


if __name__ == "__main__":
    unittest.main()
