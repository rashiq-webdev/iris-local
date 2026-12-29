"""Iris Connect, PC to PC: this PC as a paired device of another PC (jarvis_core/pc_link.py, jarvis_server/other_pcs.py).

The "other PC" is the real server behind the real home-network guard on a real TLS port of this machine, so pairing proofs,
pins, signatures and grants are the real ones. Both ends share one process and one data folder. The vault, the screen, the
mouse, the clipboard and the Downloads folder are stand-ins: nothing real is touched."""
import asyncio
import gzip
import json
import socket
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import uvicorn
from starlette.websockets import WebSocketDisconnect

from jarvis_core import (app_devices, connect_clipboard, connect_files, connect_identity, connect_lan, connect_pairing, connect_vpn,
                         pc_link, permissions, remote_screen, state, tools_files)
from jarvis_server import other_pcs
from tests.test_core import IsolatedState
from tests.web_client import TestClient


class MemoryVault:
    def __init__(self):
        self.kept = {}

    def get(self, pc_id, what):
        return self.kept.get((pc_id, what))

    def put(self, pc_id, what, value):
        self.kept[(pc_id, what)] = value

    def drop(self, pc_id):
        for key in [key for key in self.kept if key[0] == pc_id]:
            del self.kept[key]


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Listener:
    """One TLS port on this machine, in its own thread."""

    def __init__(self, app, cert, key):
        self.port, self.seen = free_port(), []

        async def watched(scope, receive, send):
            if scope["type"] in ("http", "websocket"):
                self.seen.append((scope["path"], {name.decode().lower() for name, _ in scope["headers"]}))
            await app(scope, receive, send)

        self.server = uvicorn.Server(uvicorn.Config(watched, host="127.0.0.1", port=self.port, log_level="critical", lifespan="off",
                                                    ssl_certfile=str(cert), ssl_keyfile=str(key), log_config=None, timeout_graceful_shutdown=1))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        until = time.monotonic() + 15
        while not self.server.started and time.monotonic() < until:
            time.sleep(0.02)

    @property
    def address(self):
        return f"127.0.0.1:{self.port}"

    def stop(self):
        self.server.should_exit = True
        self.thread.join(10)


class PcLinkBase(IsolatedState):
    def setUp(self):
        super().setUp()
        import voice_call_server as server

        folder = self.root / "connect"
        self.vault = MemoryVault()
        self.downloads = self.root / "Downloads"
        self.typed = mock.Mock(return_value={"ok": True})
        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False),
                      mock.patch.object(connect_lan, "FOLDER", folder),
                      mock.patch.object(connect_lan, "CERT", folder / "lan-cert.pem"),
                      mock.patch.object(connect_lan, "KEY", folder / "lan-key.pem"),
                      mock.patch.object(connect_lan, "INSTALL_ID", folder / "install-id"),
                      # this machine stands in for the home network (only here: the real rule refuses loopback, see Addresses)
                      mock.patch.object(connect_lan, "home_addresses", return_value=["127.0.0.1"]),
                      mock.patch.object(connect_lan, "private_address", side_effect=lambda host: host == "127.0.0.1"),
                      mock.patch.object(pc_link, "vault", self.vault),
                      mock.patch.object(pc_link, "_own_fingerprint", return_value=""),
                      mock.patch.object(pc_link, "_looks", {}), mock.patch.object(pc_link, "_good", {}),
                      mock.patch.object(connect_pairing, "_current", {}), mock.patch.object(connect_pairing, "_fails", []),
                      mock.patch.object(connect_pairing, "_nonces", {}),
                      mock.patch("jarvis_core.phone_addresses.known_for_phone", side_effect=lambda: self.told),
                      mock.patch.object(tools_files, "known_folder", return_value=self.downloads),
                      mock.patch.object(remote_screen, "do_input", self.typed)):
            patch.start()
            self.addCleanup(patch.stop)
        connect_identity._seen.clear()
        connect_lan.ensure_cert()
        self.server = server
        self.told = []
        self.other = Listener(connect_lan.LanGuard(server.build_app(manage_displays=False)), connect_lan.CERT, connect_lan.KEY)
        self.addCleanup(self.other.stop)
        token = "desktop-session-for-the-test"
        server._sessions.add(token, time.time() + 600, "desktop")
        self.session = token
        self.app = TestClient(server.build_app(manage_displays=False), client=("127.0.0.1", 50123),
                              headers={"Authorization": f"Bearer {token}"})
        self.app.__enter__()  # one event loop for the whole test, like the real server
        self.addCleanup(self.app.__exit__, None, None, None)

    def pair(self, name="Study PC", address=None):
        code = connect_pairing.start()["code"]
        address = address or self.other.address
        seen = self.app.post("/api/v1/connect/pcs/look", json={"address": address})
        self.assertEqual(seen.status_code, 200, seen.text)
        reply = self.app.post("/api/v1/connect/pcs/pair", json={
            "address": address, "code": code, "name": name, "fingerprint": seen.json()["fingerprint"]})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.pc = reply.json()["pc"]
        self.device = app_devices.devices()[0]["id"]
        return self.pc

    def allow(self, *grants):
        app_devices.update(self.device, grants=list(grants))

    def url(self, rest=""):
        return f"/api/v1/connect/pcs/{self.pc['id']}{rest}"


class Pairing(PcLinkBase):
    def test_pairs_as_a_pc_that_may_only_talk_to_the_assistant(self):
        self.pair()
        device = app_devices.devices()[0]
        self.assertEqual((device["type"], device["grants"]), ("pc", ["assistant"]))
        info = self.app.get(self.url()).json()
        self.assertEqual((info["name"], info["online"], info["way"], info["grants"]), ("Study PC", True, "home", ["assistant"]))

    def test_the_code_the_session_and_our_headers_never_cross(self):
        self.pair()
        self.app.get(self.url())
        for path, headers in self.other.seen:
            self.assertFalse({"authorization", "cookie", "origin", "x-jarvis-sig"} & headers, path)
        keys = json.dumps(sorted(self.vault.kept.values()))
        saved = (self.root / "other-pcs.json").read_text(encoding="utf-8")
        for secret in self.vault.kept.values():
            self.assertNotIn(secret, saved)
        self.assertNotIn(self.session, saved + keys)
        audit = state.AUDIT.read_text(encoding="utf-8")
        self.assertFalse([secret for secret in self.vault.kept.values() if secret in audit])

    def test_looking_sends_no_request_and_the_code_matches_the_other_screen(self):
        reply = self.app.post("/api/v1/connect/pcs/look", json={"address": self.other.address}).json()
        self.assertEqual(self.other.seen, [])
        self.assertEqual(reply["check_code"], connect_pairing.check_code(connect_lan.fingerprint()))

    def test_no_pairing_without_the_compared_certificate(self):
        code = connect_pairing.start()["code"]
        for fingerprint in ("", "AB" * 32):
            reply = self.app.post("/api/v1/connect/pcs/pair", json={"address": self.other.address, "code": code, "fingerprint": fingerprint})
            self.assertEqual((reply.status_code, reply.json()["code"]), (409, "look_again"))
        self.assertEqual(self.other.seen, [])

    def test_a_wrong_code_and_no_open_pairing_say_so_and_save_nothing(self):
        seen = self.app.post("/api/v1/connect/pcs/look", json={"address": self.other.address}).json()
        body = {"address": self.other.address, "fingerprint": seen["fingerprint"]}
        reply = self.app.post("/api/v1/connect/pcs/pair", json={**body, "code": "123456"})
        self.assertEqual(reply.status_code, 409)
        self.assertIn("Pair a new device", reply.json()["error"])
        right = connect_pairing.start()["code"]
        wrong = f"{(int(right) + 1) % 10 ** 6:06d}"
        reply = self.app.post("/api/v1/connect/pcs/pair", json={**body, "code": wrong})
        self.assertEqual((reply.status_code, reply.json()["code"]), (403, "wrong_code"))
        self.assertEqual((pc_link.pcs(), self.vault.kept, app_devices.devices()), ([], {}, []))

    def test_no_vault_means_not_saved(self):
        seen = self.app.post("/api/v1/connect/pcs/look", json={"address": self.other.address}).json()
        with mock.patch.object(self.vault, "put", side_effect=RuntimeError("no vault")):
            reply = self.app.post("/api/v1/connect/pcs/pair", json={"address": self.other.address, "fingerprint": seen["fingerprint"],
                                                                    "code": connect_pairing.start()["code"]})
        self.assertEqual(reply.status_code, 500)
        self.assertEqual(pc_link.pcs(), [])

    def test_this_pc_itself_is_refused(self):
        with mock.patch.object(pc_link, "_own_fingerprint", return_value=connect_lan.fingerprint()):
            reply = self.app.post("/api/v1/connect/pcs/look", json={"address": self.other.address})
        self.assertEqual(reply.status_code, 400)
        self.assertIn("this PC", reply.json()["error"])


class AnotherComputer(PcLinkBase):
    def stranger(self):
        """A server with its own certificate that would answer anything."""
        with mock.patch.object(connect_lan, "CERT", self.root / "x.pem"), mock.patch.object(connect_lan, "KEY", self.root / "x-key.pem"):
            connect_lan.ensure_cert()

        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"{}"})

        listener = Listener(app, self.root / "x.pem", self.root / "x-key.pem")
        self.addCleanup(listener.stop)
        return listener

    def move_to(self, listener):
        items = pc_link._load()
        items[0]["routes"][0]["port"] = listener.port
        pc_link._save(items)

    def test_another_certificate_at_a_saved_address_gets_no_request_at_all(self):
        self.pair()
        self.allow("assistant", "screen.view")
        stranger = self.stranger()
        self.move_to(stranger)
        reply = self.app.get(self.url())
        self.assertEqual((reply.status_code, reply.json()["code"]), (502, "wrong_pc"))
        with self.app.websocket_connect(self.url("/screen")) as live:
            live.send_text(json.dumps({"session": self.session}))
            self.assertIn("Another computer", json.loads(live.receive()["text"])["why"])  # too long for a close reason
            self.assertEqual(live.receive()["type"], "websocket.close")
        self.assertEqual(stranger.seen, [])

    def test_a_certificate_swapped_between_looking_and_pairing_gets_nothing(self):
        stranger = self.stranger()
        seen = self.app.post("/api/v1/connect/pcs/look", json={"address": self.other.address}).json()
        pc_link._looks[("127.0.0.1", stranger.port)] = pc_link._looks[("127.0.0.1", self.other.port)]
        reply = self.app.post("/api/v1/connect/pcs/pair", json={"address": stranger.address, "code": connect_pairing.start()["code"],
                                                                "fingerprint": seen["fingerprint"]})
        self.assertEqual((reply.status_code, reply.json()["code"]), (502, "wrong_pc"))
        self.assertEqual((stranger.seen, pc_link.pcs()), ([], []))

    def test_the_next_address_is_used_when_the_first_does_not_answer(self):
        self.pair()
        items = pc_link._load()
        items[0]["routes"].insert(0, {**items[0]["routes"][0], "port": free_port()})
        pc_link._save(items)
        pc_link._good.clear()
        self.assertTrue(self.app.get(self.url()).json()["online"])

    def test_nobody_there(self):
        self.pair()
        self.other.stop()
        items = pc_link._load()
        items[0]["routes"][0]["port"] = free_port()
        pc_link._save(items)
        reply = self.app.get(self.url())
        self.assertEqual((reply.status_code, reply.json()["code"]), (502, "unreachable"))


class WhoMayUseIt(PcLinkBase):
    def paths(self):
        return [("GET", ""), ("GET", "/files"), ("POST", "/download"), ("POST", "/clipboard"), ("POST", "/change"), ("POST", "/upload")]

    def test_a_paired_phone_never_reaches_the_other_pc_through_this_one(self):
        self.pair()
        app_devices.update(self.device, grants=list(app_devices.CAPABILITIES))
        phone = self.vault.get(self.pc["id"], "device-key")  # a paired device with every ability
        remote = TestClient(self.server.build_app(manage_displays=False), client=("127.0.0.1", 50124), headers={
            "X-Jarvis-Device": phone, "X-Forwarded-For": "100.64.0.9", "Tailscale-User-Login": "owner@example.com"})
        with mock.patch.object(pc_link, "send") as sent, mock.patch.object(pc_link, "open_screen") as opened:
            for method, rest in [*self.paths(), ("GET", "/../pcs")]:
                self.assertEqual(remote.request(method, self.url(rest), json={} if method == "POST" else None).status_code, 403, rest)
            with self.assertRaises(WebSocketDisconnect), remote.websocket_connect(self.url("/screen")) as live:
                live.receive()
            sent.assert_not_called()
            opened.assert_not_called()

    def test_the_home_and_vpn_listeners_close_the_whole_path(self):
        for closed in (connect_lan.CLOSED, connect_vpn.CLOSED):
            self.assertIn("/api/v1/connect/pcs", closed)
            self.assertIn("/api/v1/connect/pcs/", closed)
        self.pair()
        self.allow(*app_devices.CAPABILITIES)

        async def through():
            for rest in ("", "/x", "/x/files"):
                with self.assertRaises(pc_link.LinkError) as caught:
                    await pc_link.call(self.pc["id"], "GET", "/api/v1/connect/pcs" + rest)
                self.assertEqual(caught.exception.status, 403)

        asyncio.run(through())

    def test_the_assistant_has_no_tool_for_it(self):
        for source in Path(pc_link.__file__).parent.glob("tools_*.py"):
            self.assertNotIn("pc_link", source.read_text(encoding="utf-8"), source.name)

    def test_paused_stops_everything_but_removing(self):
        self.pair()
        state.pause()
        self.addCleanup(state.resume)
        self.assertEqual(self.app.post(self.url("/clipboard"), json={"action": "take"}).status_code, 409)
        self.assertEqual(self.app.post("/api/v1/connect/pcs/look", json={"address": self.other.address}).status_code, 409)
        self.assertEqual(self.app.post(self.url("/change"), json={"action": "remove"}).status_code, 200)

    def test_safe_mode_does_not_control_the_other_pc(self):
        here = permissions.Caller("desktop", "", True)
        with mock.patch.object(state, "load_settings", return_value={"mode": "safe"}):
            self.assertIsNotNone(permissions.authorize("connect.pcs.input", {}, here))
            self.assertIsNone(permissions.authorize("connect.pcs.use", {}, here))


class Removing(PcLinkBase):
    def test_removing_here_removes_it_there_and_the_keys(self):
        self.pair()
        self.assertEqual(self.app.post(self.url("/change"), json={"action": "remove"}).json(), {"ok": True, "told": True})
        self.assertEqual((app_devices.devices(), self.vault.kept, pc_link.pcs()), ([], {}, []))

    def test_removed_on_the_other_side_says_so_and_can_still_be_removed_here(self):
        self.pair()
        app_devices.revoke(self.device)
        reply = self.app.get(self.url())
        self.assertEqual((reply.status_code, reply.json()["code"]), (409, "not_paired"))
        self.assertTrue(self.app.post(self.url("/change"), json={"action": "remove"}).json()["told"])

    def test_an_unreachable_pc_can_be_removed_and_that_is_said(self):
        self.pair()
        with mock.patch.object(pc_link, "call", side_effect=pc_link.LinkError("gone", 502, "unreachable")):
            self.assertEqual(self.app.post(self.url("/change"), json={"action": "remove"}).json(), {"ok": True, "told": False})
        self.assertEqual(pc_link.pcs(), [])

    def test_rename(self):
        self.pair()
        self.assertEqual(self.app.post(self.url("/change"), json={"action": "rename", "name": " Living\nroom "}).json()["pc"]["name"], "Living room")
        self.assertEqual(self.app.post(self.url("/change"), json={"action": "rename", "name": " "}).status_code, 400)


class Addresses(IsolatedState):
    def test_only_home_addresses_and_tailscale_names(self):
        self.assertEqual(pc_link.parse_address(" https://192.168.1.20:8766/ "), {"host": "192.168.1.20", "port": 8766, "mode": "pinned"})
        self.assertEqual(pc_link.parse_address("192.168.1.20")["port"], connect_lan.DEFAULT_PORT)
        self.assertEqual(pc_link.parse_address("Study.Tail1234.ts.net"), {"host": "study.tail1234.ts.net", "port": 443, "mode": "ca"})
        for bad in ("", "127.0.0.1", "0.0.0.0", "169.254.169.254", "8.8.8.8", "100.64.0.3", "example.com", "evil.ts.net.example.com",
                    "http://192.168.1.2", "user@192.168.1.2", "192.168.1.2/path", "192.168.1.2:0", "192.168.1.2:99999", "localhost", "[::1]",
                    "a..ts.net", "192.168.1.2:8766?x=1"):
            with self.assertRaises(pc_link.LinkError, msg=bad):
                pc_link.parse_address(bad)

    def test_addresses_the_other_pc_tells_are_held_to_the_same_rule(self):
        item = {"routes": [{"host": "192.168.1.20", "port": 8766, "mode": "pinned", "fingerprint": "AB" * 32, "cert": "x"}]}
        told = [{"address": "https://study.tail1.ts.net", "mode": "ca"}, {"address": "https://evil.example.com", "mode": "ca"},
                {"address": "https://192.168.1.30:8766", "mode": "pinned", "fingerprint": "ab" * 32},
                {"address": "https://192.168.1.31:8766", "mode": "pinned", "fingerprint": "nope"},
                {"address": "https://192.168.1.32:8766", "mode": "ca"}, "junk", {"address": 7}]
        routes = pc_link._learned_routes(item, told)
        self.assertEqual([route["host"] for route in routes], ["192.168.1.30", "study.tail1.ts.net", "192.168.1.20"])
        self.assertEqual(routes[0]["cert"], "x")
        self.assertEqual(pc_link._learned_routes(item, None), item["routes"])


class LiveScreen(PcLinkBase):
    def setUp(self):
        super().setUp()
        picture = ({"w": 4, "h": 4, "full": True, "level": 0, "sharp": False, "tiles": [[0, 0, 4, 4, 3]]}, b"JPG")
        for patch in (mock.patch.object(remote_screen, "shot", return_value=None),
                      mock.patch.object(remote_screen.TileStream, "encode", lambda self_, shot: picture)):
            patch.start()
            self.addCleanup(patch.stop)

    def closing(self, live):
        while True:
            message = live.receive()
            if message["type"] == "websocket.close":
                return message

    def test_not_allowed_names_the_switch_on_the_other_pc(self):
        self.pair()
        with self.app.websocket_connect(self.url("/screen")) as live:
            live.send_text(json.dumps({"session": self.session}))
            closed = self.closing(live)
        self.assertEqual(closed["code"], 4403)

    def test_pictures_come_and_input_goes_in_order(self):
        self.pair()
        self.allow("assistant", "screen.view", "screen.input")
        with self.app.websocket_connect(self.url("/screen")) as live:
            live.send_text(json.dumps({"session": self.session}))
            data = live.receive_bytes()
            size = int.from_bytes(data[:4], "big")
            self.assertEqual((json.loads(data[4:4 + size])["w"], data[4 + size:]), (4, b"JPG"))
            live.send_text("ack")
            for item in ({"action": "down", "x": 0.1, "y": 0.2}, {"action": "move", "x": 5, "y": 0.4}, {"action": "up", "x": 0.3, "y": 0.4},
                         {"action": "type", "text": "vanakkam"}, {"action": "key", "key": "enter"}, {"action": "format_disk"}, {"action": "click"}):
                live.send_text(json.dumps({"type": "input", **item}))
            until = time.monotonic() + 15
            while self.typed.call_count < 5 and time.monotonic() < until:
                time.sleep(0.05)
        done = [call.kwargs for call in self.typed.call_args_list]
        self.assertEqual([item["action"] for item in done], ["down", "move", "up", "type", "key"])
        self.assertEqual((done[1]["x"], done[3]["text"], done[4]["key"]), (1.0, "vanakkam", "enter"))

    def test_view_only_refuses_input_once_in_words(self):
        self.pair()
        self.allow("assistant", "screen.view")
        with self.app.websocket_connect(self.url("/screen")) as live:
            live.send_text(json.dumps({"session": self.session}))
            for _ in range(3):
                live.send_text(json.dumps({"type": "input", "action": "click", "x": 0.5, "y": 0.5}))
            told, until = [], time.monotonic() + 3
            while time.monotonic() < until and not told:
                message = live.receive()
                if message.get("text"):
                    told.append(json.loads(message["text"]))
        self.assertIn("doesn't allow this yet", told[0]["why"])
        self.typed.assert_not_called()

    def test_taking_the_permission_away_ends_it(self):
        self.pair()
        self.allow("assistant", "screen.view")
        with self.app.websocket_connect(self.url("/screen")) as live:
            live.send_text(json.dumps({"session": self.session}))
            live.receive_bytes()
            self.allow("assistant")
            for _ in range(200):
                message = live.receive()
                if message["type"] == "websocket.close":
                    break
                live.send_text("ack")
        self.assertEqual(message["type"], "websocket.close")
        self.assertIn("isn't allowed to see", message["reason"])

    def test_a_wrong_session_gets_nothing(self):
        self.pair()
        self.other.seen.clear()
        with self.app.websocket_connect(self.url("/screen")) as live:
            live.send_text(json.dumps({"session": "guess"}))
            self.assertEqual(self.closing(live)["code"], 4401)
        with self.app.websocket_connect(self.url("/screen")) as live:
            live.send_text("[]")
            self.assertEqual(self.closing(live)["code"], 4400)
        self.assertEqual(self.other.seen, [])


class BadOtherPc(PcLinkBase):
    """A paired PC that misbehaves, and things that go wrong on this side meanwhile."""

    def answer(self, app):
        """From now on `app` answers in the other PC's place, with its certificate."""
        listener = Listener(app, connect_lan.CERT, connect_lan.KEY)
        self.addCleanup(listener.stop)
        items = pc_link._load()
        items[0]["routes"] = [{**items[0]["routes"][0], "port": listener.port}]
        pc_link._save(items)
        pc_link._good.clear()
        return listener

    def http(self, headers, *pieces, wait=0.0, status=200):
        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": status, "headers": headers})
            for piece in pieces:
                await send({"type": "http.response.body", "body": piece, "more_body": True})
                await asyncio.sleep(wait)
            await send({"type": "http.response.body", "body": b""})
        return self.answer(app)

    def copy(self):
        return self.app.post(self.url("/download"), json={"share": "s", "path": "a.bin"})

    def left(self):
        return list(self.downloads.glob("*")) if self.downloads.exists() else []

    def test_a_compressed_answer_is_refused_before_it_is_unpacked(self):
        self.pair()
        squeezed = gzip.compress(gzip.compress(b"0" * 30_000_000))
        self.http([(b"content-encoding", b"gzip, gzip"), (b"content-length", str(len(squeezed)).encode())], squeezed)
        with mock.patch("gzip.decompress", side_effect=AssertionError), mock.patch("zlib.decompressobj", side_effect=AssertionError):
            self.assertEqual(self.app.get(self.url()).status_code, 502)
            self.assertEqual(self.copy().status_code, 502)
        self.assertEqual(self.left(), [])

    def test_a_copy_needs_a_size_and_room_for_it(self):
        self.pair()
        self.http([], b"x" * 100)
        self.assertEqual(self.copy().status_code, 502)
        self.http([(b"content-length", b"900000000000000")], b"x")
        self.assertEqual(self.copy().status_code, 507)
        self.assertEqual(self.left(), [])

    def test_emergency_stop_ends_a_running_copy_and_asks_nobody(self):
        self.pair()
        piece = b"x" * 1024 * 1024
        other = self.http([(b"content-length", str(40 * len(piece)).encode())], *[piece] * 40, wait=0.1)
        self.addCleanup(state.resume)
        timer = threading.Timer(0.6, state.pause)
        timer.start()
        reply = self.copy()
        self.assertEqual((reply.status_code, reply.json()["code"]), (409, "paused"))
        self.assertEqual(self.left(), [])
        other.seen.clear()
        for path in (self.url(), self.url("/files"), "/api/v1/connect/pcs/find"):
            self.assertEqual(self.app.get(path).status_code, 409, path)
        self.assertEqual(other.seen, [])
        self.assertEqual(self.app.get("/api/v1/connect/pcs").status_code, 200)

    def test_emergency_stop_ends_sending_a_file(self):
        self.pair()

        async def call(_pc, _method, path, *_, **__):
            return {"id": "u1", "offset": 0}

        async def pieces():
            state.pause()
            yield b"x" * 10

        self.addCleanup(state.resume)
        with mock.patch.object(pc_link, "call", side_effect=call) as sent, self.assertRaises(pc_link.LinkError) as refused:
            asyncio.run(pc_link.upload(self.pc["id"], "s", "", "a.bin", 10, pieces()))
        self.assertEqual(refused.exception.code, "paused")
        self.assertEqual([c.args[2].rsplit("/", 1)[-1] for c in sent.call_args_list], ["upload", "cancel"])

    def test_the_live_screen_never_follows_a_redirect(self):
        self.pair()
        elsewhere = Listener(None, connect_lan.CERT, connect_lan.KEY)
        self.addCleanup(elsewhere.stop)
        for target in (f"wss://localhost:{elsewhere.port}/x", f"https://localhost:{elsewhere.port}/x", "::"):
            async def app(scope, receive, send, target=target):
                await receive()
                await send({"type": "websocket.http.response.start", "status": 302, "headers": [(b"location", target.encode())]})
                await send({"type": "websocket.http.response.body", "body": b""})
            self.answer(app)
            with self.app.websocket_connect(self.url("/screen")) as live:
                live.send_text(json.dumps({"session": self.session}))
                self.assertEqual(live.receive()["type"], "websocket.close", target)
        self.assertEqual(elsewhere.seen, [])

    def test_an_app_that_goes_away_mid_picture_frees_the_live_screen(self):
        from websockets.sync.client import connect
        self.pair()
        ended = threading.Event()

        async def app(scope, receive, send):
            await receive()
            await send({"type": "websocket.accept"})

            async def feed():
                while True:
                    await send({"type": "websocket.send", "bytes": b"\0" * 4_000_000})
                    await asyncio.sleep(0.01)
            feeding = asyncio.ensure_future(feed())
            while (await receive())["type"] != "websocket.disconnect":
                pass
            feeding.cancel()
            ended.set()

        self.answer(app)
        port = free_port()
        here = uvicorn.Server(uvicorn.Config(self.server.build_app(manage_displays=False), host="127.0.0.1", port=port, lifespan="off",
                                             log_level="critical", log_config=None, timeout_graceful_shutdown=1))
        thread = threading.Thread(target=here.run, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(setattr, here, "should_exit", True)
        while not here.started:
            time.sleep(0.02)
        viewer = connect(f"ws://127.0.0.1:8765{self.url('/screen')}", sock=socket.create_connection(("127.0.0.1", port)), max_size=None,
                         max_queue=1, compression=None)
        viewer.send(json.dumps({"session": self.session}))
        time.sleep(1)  # it has stopped reading
        self.assertEqual(other_pcs._watching["count"], 1)
        viewer.socket.close()
        self.assertTrue(ended.wait(12), "the other PC still has a viewer")
        until = time.monotonic() + 12
        while other_pcs._watching["count"] and time.monotonic() < until:
            time.sleep(0.05)
        self.assertEqual(other_pcs._watching["count"], 0)

    def relay(self, messages, call, after=0.3, turns=1):
        """Run the relay itself with a stand-in app and other PC; `call` plays the inputs."""
        class App:
            async def receive_text(self_):
                for _ in range(turns):
                    if messages:
                        return messages.pop(0)
                    await asyncio.sleep(after)
                raise WebSocketDisconnect(1000)

            async def send_text(self_, _text):
                pass
            send_bytes = send_text

            async def close(self_, **_):
                pass

        class Other:
            def __aiter__(self_):
                return self_

            async def __anext__(self_):
                await asyncio.sleep(60)

        with mock.patch.object(pc_link, "call", side_effect=call):
            asyncio.run(other_pcs._relay(App(), Other(), "a" * 12, lambda: True, permissions.Caller("desktop", "", True)))

    def test_a_pressed_button_is_let_go_when_the_view_ends(self):
        done = []

        async def call(_pc, _method, _path, item, **_):
            done.append(dict(item))

        press = lambda action, x: json.dumps({"type": "input", "action": action, "x": x, "y": 0.5})  # noqa: E731
        self.relay([press("down", 0.1), press("move", 0.4)], call)
        self.assertEqual([item["action"] for item in done], ["down", "move", "up"])
        self.assertEqual(done[-1]["x"], 0.4)
        done.clear()
        self.relay([press("down", 0.1), press("up", 0.1)], call)
        self.assertEqual([item["action"] for item in done], ["down", "up"])

    def test_movement_goes_on_after_the_queue_was_full(self):
        done, waited = [], []
        press = lambda action, x: json.dumps({"type": "input", "action": action, "x": x, "y": 0.5})  # noqa: E731
        messages = [press("click", 0.1)] * 210 + [press("move", 0.2)]  # more than the queue holds while the first one is played

        async def call(_pc, _method, _path, item, **_):
            if not waited:
                waited.append(await asyncio.sleep(0.3))
            done.append(dict(item))
            if len(done) == 200:
                messages.append(press("move", 0.9))

        self.relay(messages, call, after=0.05, turns=20)
        self.assertEqual((done[-1]["action"], done[-1]["x"]), ("move", 0.9))


class KeepingTheList(PcLinkBase):
    def test_a_list_that_cannot_be_saved_leaves_no_keys_and_says_so(self):
        seen = self.app.post("/api/v1/connect/pcs/look", json={"address": self.other.address}).json()
        code = connect_pairing.start()["code"]
        with mock.patch.object(pc_link, "_save", side_effect=OSError("disk full")):
            reply = self.app.post("/api/v1/connect/pcs/pair", json={"address": self.other.address, "code": code,
                                                                    "fingerprint": seen["fingerprint"]})
        self.assertEqual(reply.status_code, 500)
        self.assertIn("Remove this PC there", reply.json()["error"])
        self.assertEqual((self.vault.kept, pc_link.pcs()), ({}, []))

    def test_reading_while_saving_never_fails_or_looks_empty(self):
        self.pair()
        items, stop, seen = pc_link._load(), threading.Event(), []

        def read():
            while not stop.is_set():
                seen.append(len(pc_link.pcs()))

        reader = threading.Thread(target=read)
        reader.start()
        try:
            for _ in range(100):
                with pc_link._lock:
                    pc_link._save(items)
        finally:
            stop.set()
            reader.join()
        self.assertEqual(set(seen), {1})

    def test_an_unreadable_list_is_not_taken_for_an_empty_one(self):
        self.pair()
        with mock.patch.object(Path, "read_text", side_effect=PermissionError), self.assertRaises(pc_link.LinkError):
            pc_link.pcs()

    def test_lost_keys_are_not_reported_as_told(self):
        self.pair()
        self.vault.kept.clear()
        self.assertFalse(self.app.post(self.url("/change"), json={"action": "remove"}).json()["told"])

    def test_the_clipboard_stays_here_while_this_pc_is_locked(self):
        self.pair()
        self.allow("assistant", "clipboard")
        with mock.patch.object(self.server, "pc_locked", return_value=True), mock.patch.object(connect_clipboard, "read_pc") as read:
            self.assertEqual(self.app.post(self.url("/clipboard"), json={"action": "send"}).status_code, 423)
        read.assert_not_called()


class FilesAndClipboard(PcLinkBase):
    def setUp(self):
        super().setUp()
        self.shared = self.root / "shared"
        self.shared.mkdir()
        (self.shared / "note & plan.txt").write_bytes(b"hello from the study")
        entries = {"s1": ({"id": "s1", "name": "Shared", "write": True}, self.shared)}

        def resolve(share_id, rel="", must_exist=True):
            if share_id not in entries:
                raise LookupError("Not shared.")
            entry, root = entries[share_id]
            path = root.joinpath(*connect_files._clean_rel(rel))
            if must_exist and not path.exists():
                raise FileNotFoundError("Not found.")
            return entry, path

        for patch in (mock.patch.object(connect_files, "resolve", resolve),
                      mock.patch.object(connect_files, "UPLOADS", self.root / "uploads"),
                      mock.patch.object(connect_files, "_private", return_value=False),
                      mock.patch.object(connect_files, "public_shares", return_value=[{"id": "s1", "name": "Shared", "write": True}])):
            patch.start()
            self.addCleanup(patch.stop)

    def test_files_need_the_other_pcs_permission(self):
        self.pair()
        reply = self.app.get(self.url("/files"))
        self.assertEqual((reply.status_code, reply.json()["code"]), (403, "not_allowed"))

    def test_list_and_copy_here_without_overwriting(self):
        self.pair()
        self.allow("files.read")
        self.assertEqual(self.app.get(self.url("/files")).json()["shares"][0]["name"], "Shared")
        items = self.app.get(self.url("/files"), params={"share": "s1", "path": ""}).json()["items"]
        self.assertEqual([item["name"] for item in items], ["note & plan.txt"])
        for name in ("note & plan.txt", "note & plan (2).txt"):
            reply = self.app.post(self.url("/download"), json={"share": "s1", "path": "note & plan.txt"})
            self.assertEqual((reply.status_code, reply.json().get("name")), (200, name), reply.text)
            self.assertEqual((self.downloads / name).read_bytes(), b"hello from the study")

    def test_a_missing_file_leaves_nothing_behind(self):
        self.pair()
        self.allow("files.read")
        self.assertEqual(self.app.post(self.url("/download"), json={"share": "s1", "path": "gone.txt"}).status_code, 404)
        self.assertFalse(self.downloads.exists() and list(self.downloads.iterdir()))

    def test_names_from_the_other_pc_cannot_leave_downloads(self):
        for name in ("..\\..\\evil.txt", "C:evil", "NUL", ".hidden", "a/b", ""):
            self.assertEqual(pc_link._place(name).parent, self.downloads, name)

    def test_send_a_file_in_pieces(self):
        self.pair()
        self.allow("files.read", "files.write")
        body = bytes(range(256)) * 400
        with mock.patch.object(pc_link, "UPLOAD_PIECE", 30_000):
            reply = self.app.post(self.url("/upload"), params={"share": "s1", "dir": "", "name": "photo ü.bin"}, content=body)
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual((self.shared / "photo ü.bin").read_bytes(), body)

    def test_an_empty_file_can_be_sent(self):
        self.pair()
        self.allow("files.write")
        reply = self.app.post(self.url("/upload"), params={"share": "s1", "dir": "", "name": "empty.txt"}, content=b"")
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual((self.shared / "empty.txt").read_bytes(), b"")

    def test_an_unfinished_copy_is_never_continued_with_another_file(self):
        self.pair()
        self.allow("files.write")
        begun = connect_files.start_upload("s1", "", "same.bin", 6, "", self.device)
        connect_files.write_chunk(begun["id"], self.device, 0, b"OLD")
        reply = self.app.post(self.url("/upload"), params={"share": "s1", "dir": "", "name": "same.bin"}, content=b"newnew")
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual((self.shared / "same.bin").read_bytes(), b"newnew")

    def test_clipboard_both_ways_and_held_text(self):
        self.pair()
        self.allow("clipboard")
        with mock.patch.object(connect_clipboard, "read_pc", return_value={"text": "bus at 5"}), \
                mock.patch.object(connect_clipboard, "write_pc") as wrote:
            self.assertEqual(self.app.post(self.url("/clipboard"), json={"action": "take"}).json(), {"ok": True, "length": 8})
            self.assertEqual(self.app.post(self.url("/clipboard"), json={"action": "send"}).json(), {"ok": True, "length": 8})
            self.assertEqual([call.args for call in wrote.call_args_list], [("bus at 5",), ("bus at 5",)])
        with mock.patch.object(connect_clipboard, "read_pc", return_value={"held": "looks like a password"}):
            reply = self.app.post(self.url("/clipboard"), json={"action": "send"})
        self.assertEqual((reply.status_code, reply.json()["code"]), (409, "held"))


if __name__ == "__main__":
    unittest.main()
