"""Fixes from the second security review (2026-11-28): each check below failed before its fix."""
import json
from pathlib import Path
import struct
import sys
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import app_devices, tools_files  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402


class MirrorFrameTests(unittest.TestCase):
    def test_a_frame_header_must_be_an_object(self):
        from jarvis_server import mirror

        def frame(header):
            raw = json.dumps(header).encode()
            return struct.pack(">I", len(raw)) + raw + b"payload"

        self.assertEqual(mirror._unpack(frame({"key": True}))[0], {"key": True})  # noqa: SLF001
        for bad in ([1, 2], "text", 7, None):
            with self.assertRaises(ValueError, msg=repr(bad)):
                mirror._unpack(frame(bad))  # noqa: SLF001


class ProtectedFolderTests(IsolatedState):
    def test_a_folder_that_contains_a_protected_folder_cannot_be_moved_or_deleted(self):
        protected = self.root / "home" / "Documents" / "WindowsPowerShell"
        protected.mkdir(parents=True)
        with mock.patch.object(tools_files, "protected_dirs", return_value=[protected]):
            for above in (self.root / "home", self.root / "home" / "Documents"):
                with self.assertRaises(PermissionError, msg=str(above)):
                    tools_files.check_contains_nothing_protected(above)
            tools_files.check_contains_nothing_protected(self.root / "home" / "Music")  # unrelated: fine


class RouteTests(IsolatedState):
    def setUp(self):
        super().setUp()
        from tests.web_client import TestClient

        import voice_call_server as server

        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)
        self.key = app_devices.register("Pixel")
        self.device_id = app_devices.devices()[0]["id"]
        app_devices.update(self.device_id, grants=["screen.view", "screen.input", "assistant"])
        self.phone = TestClient(server.build_app(), base_url="https://jarvis-pc.example.ts.net")

    def test_a_key_for_a_removed_device_is_refused_not_treated_as_no_device(self):
        from jarvis_server import web

        request = mock.Mock()
        request.headers = {"x-jarvis-device": "some-key"}
        with mock.patch.object(web, "caller", return_value=mock.Mock(device="", channel="phone")):
            refused = web.capability_refused(request, "screen.view")
        self.assertIsNotNone(refused)
        self.assertEqual(refused.status_code, 403)

    def test_screen_input_must_be_json(self):
        from jarvis_core import remote_screen

        with mock.patch.object(remote_screen, "do_input", return_value={"ok": True}) as played:
            reply = self.phone.post("/screen/input", content=json.dumps({"action": "click", "x": 0.5, "y": 0.5}),
                                    headers={"X-Jarvis-Device": self.key, "Content-Type": "text/plain"})
        self.assertEqual(reply.status_code, 415)
        played.assert_not_called()


if __name__ == "__main__":
    unittest.main()


class AndroidFileRiskTests(unittest.TestCase):
    """Audit L10: sending a PC file to the phone is asked first (or a standing grant); bringing one in stays routine."""

    def test_push_asks_and_pull_is_routine(self):
        from jarvis_core import state, tools_android

        tools = {tool.name: tool for tool in tools_android.TOOLS}
        push = tools["android_push_file"].assess({"path": "C:/x/report.pdf"})
        self.assertEqual((push.risk, push.grant), ("consequential", "android_files"))
        self.assertIn("report.pdf", push.summary)
        self.assertEqual(tools["android_pull_file"].assess({"phone_path": "/sdcard/Download/a.jpg"}).risk, "routine")
        self.assertIn("android_files", state.GRANTABLE)


class ClaudeCommandTests(unittest.TestCase):
    """Audit L5: task text never goes through cmd.exe (a claude.cmd shim from npm would let & | > run commands)."""

    def setUp(self):
        import tempfile
        from pathlib import Path

        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.dir, True)

    def command(self, which, native=False):
        from jarvis_core import tools_misc

        home = self.dir / ("home-native" if native else "home-plain")
        if native:
            (home / ".local" / "bin").mkdir(parents=True)
            (home / ".local" / "bin" / "claude.exe").write_bytes(b"")
        with mock.patch.object(tools_misc.shutil, "which", lambda name: which.get(name)), \
                mock.patch.object(tools_misc.Path, "home", lambda: home):
            return tools_misc._claude_command()

    def test_an_exe_is_used_as_is(self):
        self.assertEqual(self.command({"claude": "C:/tools/claude.exe"}), ["C:/tools/claude.exe"])

    def test_a_cmd_shim_runs_its_script_with_node_instead(self):
        npm = self.dir / "npm"
        script = npm / "node_modules" / "@anthropic-ai" / "claude-code" / "cli.js"
        script.parent.mkdir(parents=True)
        script.write_text("", encoding="utf-8")
        command = self.command({"claude": str(npm / "claude.cmd"), "node": "C:/node/node.exe"})
        self.assertEqual(command, ["C:/node/node.exe", str(script)])

    def test_a_shim_without_its_script_falls_back_to_native_or_refuses(self):
        shim = {"claude": str(self.dir / "claude.CMD"), "node": "C:/node/node.exe"}
        self.assertTrue(self.command(shim, native=True)[0].endswith("claude.exe"))
        with self.assertRaisesRegex(FileNotFoundError, "cmd.exe"):
            self.command(shim)


class LongPollThreadTests(unittest.TestCase):
    """Audit L9: waiting long-polls use their own threads, so they can't take the ones every other request needs."""

    def test_long_polls_do_not_use_the_shared_pool(self):
        import anyio
        import threading

        from jarvis_server import web

        async def scenario():
            web._long_polls = None
            limiter = web.long_poll_limiter()
            shared = anyio.to_thread.current_default_thread_limiter()
            shared.total_tokens = 2           # a small shared pool makes starvation easy to see
            release = threading.Event()
            async with anyio.create_task_group() as group:
                for _ in range(4):            # more waiting long-polls than the shared pool has threads
                    group.start_soon(lambda: anyio.to_thread.run_sync(release.wait, 5, limiter=limiter))
                await anyio.sleep(0.2)
                self.assertEqual(shared.borrowed_tokens, 0)
                with anyio.fail_after(2):     # an ordinary request still gets a thread at once
                    self.assertEqual(await anyio.to_thread.run_sync(lambda: "chat"), "chat")
                release.set()
            web._long_polls = None

        anyio.run(scenario)


class SessionCookieSecurityTests(unittest.TestCase):
    def test_pin_login_cookie_secure_follows_request(self):
        from http.cookies import SimpleCookie

        from starlette.applications import Starlette
        from starlette.routing import Route
        from tests.web_client import TestClient

        from jarvis_server import pages

        app = Starlette(routes=[Route("/login", pages.login, methods=["POST"])])
        cases = (
            ("plain loopback", "http", {}, False),
            ("spoofed scheme on loopback", "http", {"x-forwarded-proto": "https"}, False),
            ("Tailscale login", "http", {"tailscale-user-login": "user@example.com"}, True),
            ("forwarded address", "http", {"x-forwarded-for": "100.101.102.103"}, True),
            ("HTTPS", "https", {}, True),
        )
        with mock.patch.object(pages.srv, "_sessions", {}), \
                mock.patch.object(pages.srv, "_login_guard", mock.Mock(attempt=lambda who: (True, None))), \
                mock.patch.object(pages.srv, "settings", return_value={"call_pin": "1234"}), \
                mock.patch.object(pages.state, "audit"):
            for name, scheme, headers, secure in cases:
                with self.subTest(name=name):
                    with TestClient(app, base_url=f"{scheme}://127.0.0.1",
                                    client=("127.0.0.1", 50123)) as client:
                        response = client.post("/login", json={"pin": "1234"}, headers=headers)
                    self.assertEqual(response.status_code, 200)
                    cookie = SimpleCookie()
                    cookie.load(response.headers["set-cookie"])
                    session = cookie["jarvis_call"]
                    self.assertEqual(bool(session["secure"]), secure)
                    self.assertTrue(session["httponly"])
                    self.assertEqual(session["samesite"], "strict")
