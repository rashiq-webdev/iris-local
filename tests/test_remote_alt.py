"""Other ways to connect (jarvis_core/remote_alt.py): the guided WireGuard + DuckDNS setup.

Nothing real is touched: DuckDNS, DNS, the Windows service query, icacls and Credential Manager are all replaced (a fake
store, canned answers). The token and key values are made-up sentinels, searched for everywhere they must not appear."""
import asyncio
import base64
import json
import socket
import struct
import sys
import unittest
from unittest import mock

from jarvis_core import connect_vpn, permissions, remote_alt, state
from tests.test_core import IsolatedState
from tests.test_models_recommendation import SignedIn

REAL_LOCK_DOWN, REAL_SERVICE_STATE = remote_alt._lock_down, remote_alt.service_state  # before Base replaces them
TOKEN = "12345678-aaaa-bbbb-cccc-0123456789ab"   # a made-up token (sentinel)
PUBLIC = "198.51.100.7"                          # documentation addresses only
OTHER = "203.0.113.50"


class FakeStore:
    def __init__(self):
        self.values = {}

    def set_secret(self, name, value):
        self.values[name] = value

    def get_secret(self, name):
        return self.values.get(name)

    def delete_secret(self, name):
        return self.values.pop(name, None) is not None

    def has_secret(self, name):
        return bool(self.values.get(name))


class Base(IsolatedState):
    def setUp(self):
        super().setUp()
        self.store = FakeStore()
        self.locked = []
        for patch in (mock.patch.object(remote_alt, "_store", return_value=self.store),
                      mock.patch.object(remote_alt, "_lock_down", side_effect=self.locked.append),
                      mock.patch.object(remote_alt, "lan_ip", return_value="192.168.1.20"),
                      mock.patch.object(remote_alt, "service_state", return_value="missing"),
                      mock.patch.object(remote_alt, "_wireguard_exe", return_value=None),
                      mock.patch("jarvis_core.remote_access.status", return_value={"serving": False, "next": []}),  # never the real Tailscale
                      mock.patch.object(connect_vpn, "address_up", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)


def keys_in(text):
    return [line.split("=", 1)[1].strip() + "=" for line in text.splitlines() if line.startswith(("PrivateKey", "PresharedKey"))]


class Names(Base):
    def test_clean_name(self):
        self.assertEqual(remote_alt.clean_name(" My-Home.duckdns.org "), "my-home")
        for bad in ("", "my home", "a.b", "-x", "x-", "x" * 64, "ünï"):
            with self.assertRaises(remote_alt.AltError):
                remote_alt.clean_name(bad)

    def test_clean_token_and_port(self):
        self.assertEqual(remote_alt.clean_token(" " + TOKEN + "\n"), TOKEN)
        with self.assertRaises(remote_alt.AltError):
            remote_alt.clean_token("short")
        self.assertEqual(remote_alt.clean_port(None), 51820)
        for bad in ("x", 80, 70000):
            with self.assertRaises(remote_alt.AltError):
                remote_alt.clean_port(bad)


class Keys(Base):
    def test_keypair_is_a_valid_x25519_pair(self):
        private, public = remote_alt.make_keypair()
        self.assertEqual(len(base64.b64decode(private)), 32)
        self.assertEqual(len(base64.b64decode(public)), 32)
        self.assertNotEqual(remote_alt.make_keypair()[0], private)

    def test_generate_needs_a_name_first(self):
        with self.assertRaises(remote_alt.AltError):
            remote_alt.generate()

    def test_generate_writes_the_pc_config_and_returns_the_phone_config_once(self):
        remote_alt.set_duckdns("my-home", None, None)
        result = remote_alt.generate(51821)
        phone = result["phone_config"]
        self.assertIn("Endpoint = my-home.duckdns.org:51821", phone)
        self.assertIn("Address = 10.77.0.3/32", phone)
        self.assertIn("AllowedIPs = 10.77.0.2/32", phone)          # only the PC's tunnel address, never all traffic
        server = remote_alt.server_conf_path().read_text(encoding="utf-8")
        self.assertIn("ListenPort = 51821", server)
        self.assertIn("Address = 10.77.0.2/24", server)
        self.assertIn("AllowedIPs = 10.77.0.3/32", server)
        phone_private = keys_in(phone)[0]
        self.assertNotIn(phone_private, server)                    # the phone's private key never reaches the PC's file
        self.assertEqual(keys_in(phone)[1], keys_in(server)[1])    # both ends share the preshared key
        for path in (remote_alt.server_conf_path().parent,):
            self.assertIn(str(path), [str(item) for item in self.locked])
        everything = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in self.root.rglob("*") if p.is_file())
        self.assertNotIn(phone_private, everything)                # not in config.json, settings or audit either
        self.assertEqual(remote_alt.status()["wireguard"]["generated"], True)
        self.assertNotIn("phone_config", json.dumps(remote_alt.status()))

    def test_the_tunnel_addresses_follow_the_private_vpn_listener(self):
        state.save_settings({"connect_vpn_bind": "10.99.0.2", "connect_vpn_peers": ["10.99.0.3"]})
        remote_alt.set_duckdns("my-home", None, None)
        result = remote_alt.generate()
        self.assertIn("Address = 10.99.0.3/32", result["phone_config"])

    def test_the_endpoint_name_cannot_be_the_apps_certificate_name(self):
        state.save_settings({"connect_vpn_domain": "app-name.duckdns.org"})
        with self.assertRaises(remote_alt.AltError):
            remote_alt.set_duckdns("app-name", None, None)
        remote_alt.save_config({"subdomain": "app-name"})
        with self.assertRaises(remote_alt.AltError):
            remote_alt.generate()

    def test_an_existing_tunnel_with_the_same_address_is_not_clashed_with(self):
        remote_alt.set_duckdns("my-home", None, None)
        with mock.patch.object(connect_vpn, "address_up", return_value=True):
            with self.assertRaises(remote_alt.AltError):
                remote_alt.generate()                       # someone else's tunnel owns 10.77.0.2
        remote_alt.generate()
        with mock.patch.object(connect_vpn, "address_up", return_value=True):
            self.assertTrue(remote_alt.generate()["ok"])    # our own file exists: that tunnel is ours, replace it

    def test_lock_down_asks_icacls_for_user_only_access(self):
        calls = []
        with mock.patch.object(remote_alt, "_lock_down", REAL_LOCK_DOWN),                 mock.patch.object(remote_alt, "_owner_sid", return_value="S-1-5-21-1-2-3-1001"),                 mock.patch.object(remote_alt, "_run", side_effect=lambda command, **kw: calls.append(command) or mock.Mock(returncode=0)):
            remote_alt._lock_down(self.root)
        self.assertEqual(len(calls), 1)
        self.assertIn("/inheritance:r", calls[0])
        self.assertIn("*S-1-5-21-1-2-3-1001:(OI)(CI)F", calls[0])


class RealLockDown(IsolatedState):
    """The one test that runs the real icacls, on a temp folder: the ACL is read back, and a failure refuses the write."""

    @unittest.skipUnless(sys.platform == "win32", "runs the real Windows icacls")
    def test_the_folder_ends_up_user_only(self):
        import subprocess
        folder = self.root / "locked"
        folder.mkdir()
        REAL_LOCK_DOWN(folder)
        shown = subprocess.run(["icacls", str(folder)], capture_output=True, text=True).stdout
        for broad in ("Everyone", "BUILTIN" + chr(92) + "Users", "Authenticated Users"):
            self.assertNotIn(broad, shown)
        subprocess.run(["icacls", str(folder), "/reset"], capture_output=True)  # so the temp cleanup can always remove it

    def test_a_failed_lock_down_writes_no_key(self):
        target = self.root / "remote_alt" / "x.conf"
        failed = mock.Mock(returncode=5, stdout="", stderr="")
        with mock.patch.object(remote_alt, "_lock_down", REAL_LOCK_DOWN),                 mock.patch.object(remote_alt, "_owner_sid", return_value="S-1-5-21-1-2-3-1001"),                 mock.patch.object(remote_alt, "_run", return_value=failed):
            with self.assertRaises(remote_alt.AltError):
                remote_alt._private_write(target, "PrivateKey = SENTINEL")
        self.assertFalse(target.exists())
        self.assertEqual([p for p in target.parent.glob("*") if p.is_file()], [])


class DuckDns(Base):
    def test_token_goes_to_the_store_and_nowhere_else(self):
        view = remote_alt.set_duckdns("my-home", TOKEN, True)
        self.assertEqual(view, {"subdomain": "my-home", "token_stored": True, "updater": True})
        self.assertEqual(self.store.values["duckdns_token"], TOKEN)
        everything = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in self.root.rglob("*") if p.is_file())
        self.assertNotIn(TOKEN, everything)

    def test_update_detects_the_address_and_sends_it(self):
        remote_alt.set_duckdns("my-home", TOKEN, True)
        seen = []
        with mock.patch.object(remote_alt, "dns_query", return_value=[PUBLIC]), \
                mock.patch.object(remote_alt, "_http_get", side_effect=lambda url: seen.append(url) or f"OK\n{PUBLIC}\n\nUPDATED"):
            result = remote_alt.update_now()
        self.assertTrue(result["ok"] and result["changed"])
        self.assertIn(f"domains=my-home&token={TOKEN}", seen[0])
        self.assertIn(f"ip={PUBLIC}", seen[0])
        self.assertNotIn(TOKEN, json.dumps(result))

    def test_update_failures_are_fixed_sentences_without_the_token(self):
        remote_alt.set_duckdns("my-home", TOKEN, True)
        boom = OSError(f"https://www.duckdns.org/update?token={TOKEN} failed")
        with mock.patch.object(remote_alt, "dns_query", side_effect=remote_alt.DnsError("timeout")), \
                mock.patch.object(remote_alt, "_http_get", side_effect=boom):
            result = remote_alt.update_now()
        self.assertEqual(result["error"], "unreachable")
        with mock.patch.object(remote_alt, "dns_query", return_value=[PUBLIC]), \
                mock.patch.object(remote_alt, "_http_get", return_value="KO"):
            self.assertEqual(remote_alt.update_now()["error"], "refused")
        everything = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in self.root.rglob("*") if p.is_file())
        self.assertNotIn(TOKEN, everything)

    def test_update_without_a_name_or_token_does_not_call_out(self):
        with mock.patch.object(remote_alt, "_http_get") as call:
            self.assertEqual(remote_alt.update_now()["error"], "no_name")
        call.assert_not_called()

    def test_forget_removes_the_token_and_stops_the_updater(self):
        remote_alt.set_duckdns("my-home", TOKEN, True)
        self.assertTrue(remote_alt.forget_duckdns()["removed"])
        self.assertFalse(self.store.has_secret("duckdns_token"))
        self.assertFalse(remote_alt.updater_wanted())

    def test_the_background_loop_updates_only_while_wanted(self):
        calls = []

        async def run():
            rounds = []

            async def sleep(_seconds):
                rounds.append(1)
                if len(rounds) >= 2:
                    raise asyncio.CancelledError

            with mock.patch.object(remote_alt, "update_now", side_effect=lambda: calls.append(1) or {}):
                try:
                    await remote_alt.supervise(interval=300, sleep=sleep)
                except asyncio.CancelledError:
                    pass

        asyncio.run(run())
        self.assertEqual(calls, [])                          # off: nothing
        remote_alt.set_duckdns("my-home", TOKEN, True)
        asyncio.run(run())
        self.assertEqual(len(calls), 2)                      # on: once per round
        self.assertEqual(remote_alt.UPDATE_SECONDS, 300)


def dns_answer(ident, addresses, rcode=0):
    head = ident + struct.pack(">HHHHH", 0x8180 | rcode, 1, len(addresses), 0, 0)
    question = b"\x02my\x07duckdns\x03org\x00" + struct.pack(">HH", 1, 1)
    answers = b"".join(b"\xc0\x0c" + struct.pack(">HHIH", 1, 1, 60, 4) + socket.inet_aton(a) for a in addresses)
    return head + question + answers


class FakeSocket:
    reply = None

    def __init__(self, *a, **k):
        self.sent = b""

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def settimeout(self, _):
        pass

    def sendto(self, data, _where):
        self.sent = data

    def recvfrom(self, _n):
        return FakeSocket.reply(self.sent[:2]), ("x", 53)


class DnsClient(Base):
    def ask(self, addresses, rcode=0):
        FakeSocket.reply = lambda ident: dns_answer(ident, addresses, rcode)
        with mock.patch.object(socket, "socket", FakeSocket):
            return remote_alt.dns_query("9.9.9.9", "my.duckdns.org")

    def test_parses_answers(self):
        self.assertEqual(self.ask([PUBLIC, OTHER]), [PUBLIC, OTHER])
        self.assertEqual(self.ask([]), [])

    def test_nxdomain_is_a_typo_signal(self):
        with self.assertRaises(remote_alt.DnsError) as caught:
            self.ask([], rcode=3)
        self.assertEqual(caught.exception.kind, "nxdomain")

    def test_a_reply_for_another_question_is_rejected(self):
        FakeSocket.reply = lambda ident: dns_answer(b"\x00\x00" if ident != b"\x00\x00" else b"\x01\x01", [PUBLIC])
        with mock.patch.object(socket, "socket", FakeSocket), self.assertRaises(remote_alt.DnsError):
            remote_alt.dns_query("9.9.9.9", "my.duckdns.org")


class Diagnostics(Base):
    def setUp(self):
        super().setUp()
        remote_alt.set_duckdns("my-home", TOKEN, True)
        self.answers = {remote_alt.ECHO_RESOLVER: [PUBLIC], "ns": [PUBLIC], "1.1.1.1": [PUBLIC]}
        self.open_ports = set()
        for patch in (mock.patch.object(remote_alt, "dns_query", side_effect=self.query),
                      mock.patch.object(remote_alt, "resolve_host", return_value="203.0.113.1"),
                      mock.patch.object(remote_alt, "port_open", side_effect=lambda ip, port, timeout=2: (ip, port) in self.open_ports),
                      mock.patch.object(remote_alt, "_wireguard_exe", return_value="wireguard.exe")):
            patch.start()
            self.addCleanup(patch.stop)

    def query(self, server, name, timeout=3.0):
        key = "ns" if server == "203.0.113.1" else server
        answer = self.answers[key]
        if isinstance(answer, remote_alt.DnsError):
            raise answer
        return answer

    def rows(self):
        return {row["id"]: row for row in remote_alt.diagnose()["rows"]}

    def test_all_good(self):
        rows = self.rows()
        self.assertEqual((rows["public_ip"]["state"], rows["record"]["state"], rows["cache"]["state"]), ("ok", "ok", "ok"))

    def test_typo_nxdomain(self):
        self.answers["ns"] = remote_alt.DnsError("nxdomain")
        row = self.rows()["record"]
        self.assertEqual(row["state"], "fail")
        self.assertIn("typo", row["detail"])

    def test_wrong_ip(self):
        self.answers["ns"] = [OTHER]
        row = self.rows()["record"]
        self.assertEqual(row["state"], "fail")
        self.assertIn("out of date or was typed wrongly", row["detail"])

    def test_points_at_a_website_host(self):
        self.answers["ns"] = [OTHER]
        self.open_ports = {(OTHER, 443)}
        self.assertIn("website host", self.rows()["record"]["detail"])

    def test_points_at_a_private_address(self):
        self.answers["ns"] = ["10.77.0.2"]
        self.assertIn("private address", self.rows()["record"]["detail"])

    def test_cache_lag_is_called_out(self):
        self.answers["1.1.1.1"] = [OTHER]
        rows = self.rows()
        self.assertEqual(rows["record"]["state"], "ok")
        self.assertEqual(rows["cache"]["state"], "warn")
        self.assertIn("cache lag", rows["cache"]["detail"])

    def test_carrier_grade_nat(self):
        self.answers[remote_alt.ECHO_RESOLVER] = ["100.72.1.1"]
        self.assertEqual(self.rows()["public_ip"]["state"], "fail")

    def test_offline_is_unknown_not_a_guess(self):
        for key in self.answers:
            self.answers[key] = remote_alt.DnsError("timeout")
        rows = self.rows()
        self.assertEqual((rows["public_ip"]["state"], rows["record"]["state"]), ("unknown", "unknown"))

    def test_udp_reachability_is_never_claimed(self):
        result = remote_alt.diagnose()
        remote_alt.generate()
        rows = {row["id"]: row for row in remote_alt.diagnose()["rows"]}
        self.assertEqual(rows["udp"]["state"], "unknown")
        self.assertTrue(any("forwards UDP port" in item for item in result["not_verified"]))

    def test_service_states(self):
        remote_alt.generate()
        for service, expected in (("running", "ok"), ("stopped", "fail"), ("missing", "warn")):
            with mock.patch.object(remote_alt, "service_state", return_value=service):
                self.assertEqual(self.rows()["wireguard"]["state"], expected)

    def test_wireguard_not_installed(self):
        with mock.patch.object(remote_alt, "_wireguard_exe", return_value=None):
            self.assertEqual(self.rows()["wireguard"]["state"], "fail")

    def test_the_check_shows_no_token_or_key(self):
        remote_alt.generate()
        text = json.dumps(remote_alt.diagnose())
        self.assertNotIn(TOKEN, text)
        self.assertNotIn("PrivateKey", text)

    def test_service_state_parser(self):
        for out, expected in (("STATE              : 4  RUNNING", "running"), ("STATE : 1  STOPPED", "stopped"), ("", "missing")):
            with mock.patch.object(remote_alt, "_run", return_value=mock.Mock(stdout=out)):
                self.assertEqual(REAL_SERVICE_STATE(), expected)


class Router(Base):
    def test_instruction_has_the_pcs_address_and_the_port(self):
        info = remote_alt.router_instruction(51820)
        self.assertEqual((info["lan_ip"], info["port"], info["protocol"]), ("192.168.1.20", 51820, "UDP"))
        self.assertIn("UDP port 51820", info["text"])
        self.assertIn("192.168.1.20", info["text"])


class Routes(SignedIn):
    BASE = "/api/v1/connect/alt"

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(state, "paused", return_value=False))
        self.store = FakeStore()
        for patch in (mock.patch.object(remote_alt, "_store", return_value=self.store),
                      mock.patch.object(remote_alt, "_lock_down"),
                      mock.patch.object(remote_alt, "lan_ip", return_value="192.168.1.20"),
                      mock.patch.object(remote_alt, "service_state", return_value="missing"),
                      mock.patch.object(remote_alt, "_wireguard_exe", return_value=None),
                      mock.patch.object(connect_vpn, "address_up", return_value=False),
                      mock.patch("jarvis_core.remote_access.status", return_value={"serving": False, "next": []})):
            patch.start()
            self.addCleanup(patch.stop)

    def post(self, path, **body):
        return self.desk.post(f"{self.BASE}/{path}", headers=self.auth, json=body)

    def everything(self):
        files = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in self.root.rglob("*") if p.is_file())
        return files

    def test_every_route_is_classified_and_this_pc_only(self):
        for path, action in (("duckdns", "connect.alt.duckdns"), ("forget", "connect.alt.forget"),
                             ("wireguard", "connect.alt.wireguard"), ("check", "connect.alt.check")):
            self.assertEqual(permissions.ROUTES[f"{self.BASE}/{path}"], action)
            self.assertTrue(permissions.ACTIONS[action].needs_this_pc({}))
        self.assertTrue(permissions.ACTIONS["connect.alt.wireguard"].needs_confirm({}))
        self.assertTrue(permissions.ACTIONS["connect.alt.forget"].allowed_paused({}))
        self.assertFalse(permissions.ACTIONS["connect.alt.wireguard"].allowed_paused({}))

    def test_anonymous_and_remote_callers_are_refused(self):
        from starlette.testclient import TestClient
        import voice_call_server as server

        self.assertEqual(self.desk.get(self.BASE).status_code, 401)
        self.assertIn(self.desk.post(self.BASE + "/check", json={}).status_code, (401, 403))
        remote = TestClient(server.build_app(), client=("203.0.113.9", 50123))
        self.addCleanup(remote.close)
        self.assertIn(remote.get(self.BASE, headers=self.auth).status_code, (401, 403))
        self.assertIn(remote.post(self.BASE + "/duckdns", headers=self.auth, json={"token": TOKEN}).status_code, (401, 403))
        self.assertEqual(self.store.values, {})

    def test_status_has_both_methods_and_no_secrets(self):
        self.post("duckdns", subdomain="my-home", token=TOKEN, updater=True)
        reply = self.desk.get(self.BASE, headers=self.auth)
        self.assertEqual(reply.status_code, 200)
        view = reply.json()
        self.assertEqual([m["id"] for m in view["methods"]], ["tailscale", "wireguard"])
        self.assertTrue(view["methods"][0]["recommended"])
        self.assertTrue(view["duckdns"]["token_stored"])
        self.assertNotIn(TOKEN, reply.text)

    def test_the_token_never_comes_back_or_reaches_a_file_or_the_audit_log(self):
        reply = self.post("duckdns", subdomain="my-home", token=TOKEN, updater=True)
        self.assertEqual(reply.status_code, 200)
        self.assertNotIn(TOKEN, reply.text)
        self.assertEqual(self.store.values["duckdns_token"], TOKEN)
        self.assertNotIn(TOKEN, self.everything())
        bad = self.post("duckdns", token="x " * 20)
        self.assertEqual(bad.status_code, 400)
        self.assertNotIn("x x x", bad.text)

    def test_a_bad_name_and_an_empty_body_are_400(self):
        self.assertEqual(self.post("duckdns", subdomain="not valid!").status_code, 400)
        self.assertEqual(self.post("duckdns").status_code, 400)

    def test_wireguard_needs_confirmation_then_returns_the_phone_config_once(self):
        self.post("duckdns", subdomain="my-home")
        refused = self.post("wireguard")
        self.assertNotEqual(refused.status_code, 200)               # not confirmed
        reply = self.post("wireguard", confirmed=True)
        self.assertEqual(reply.status_code, 200, reply.text)
        body = reply.json()
        self.assertIn("Endpoint = my-home.duckdns.org:51820", body["phone_config"])
        self.assertTrue(body["qr_svg"].startswith("<svg"))
        self.assertEqual(reply.headers["cache-control"], "no-store")
        phone_private = keys_in(body["phone_config"])[0]
        self.assertNotIn(phone_private, self.desk.get(self.BASE, headers=self.auth).text)
        self.assertNotIn(phone_private, self.everything())

    def test_wireguard_without_a_name_is_a_plain_400(self):
        reply = self.post("wireguard", confirmed=True)
        self.assertEqual(reply.status_code, 400)
        self.assertIn("DuckDNS name", reply.json()["error"])

    def test_check_runs_the_diagnostics(self):
        with mock.patch.object(remote_alt, "diagnose", return_value={"rows": [], "not_verified": ["x"]}):
            self.assertEqual(self.post("check").json()["not_verified"], ["x"])

    def test_forget_needs_confirmation_and_removes_the_token(self):
        self.post("duckdns", subdomain="my-home", token=TOKEN)
        self.assertNotEqual(self.post("forget").status_code, 200)
        self.assertTrue(self.store.has_secret("duckdns_token"))
        self.assertEqual(self.post("forget", confirmed=True).status_code, 200)
        self.assertFalse(self.store.has_secret("duckdns_token"))

    def test_bodies_follow_the_shared_reader(self):
        raw = self.desk.post(self.BASE + "/duckdns", headers={**self.auth, "Content-Type": "text/plain"}, content="x")
        self.assertEqual(raw.status_code, 415)
