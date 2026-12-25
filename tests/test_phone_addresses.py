"""The "Phone addresses" list (jarvis_core/phone_addresses.py): what the PC can be reached at, which entries the phone app
can take, the owner's custom list, and the live check. Every network call is replaced; nothing is opened."""
import socket
from unittest import mock

from jarvis_core import connect_lan, connect_vpn, permissions, phone_addresses, remote_access, remote_alt, state
from tests.test_core import IsolatedState
from tests.test_models_recommendation import SignedIn

LAN = {"enabled": True, "running": True, "port": 8766, "addresses": ["192.168.1.20"], "fingerprint": "AB" * 32,
       "discovery": False, "error": ""}
VPN = {"enabled": True, "running": True, "bind": "10.77.0.2", "port": 443, "domain": "app-name.duckdns.org",
       "address": "https://app-name.duckdns.org", "error": ""}


def patches(test, tailscale=None, lan=LAN, vpn=VPN):
    for patch in (mock.patch.object(remote_access, "status", return_value=tailscale or {
                      "address": "https://my-pc.example-tailnet.ts.net", "next": []}),
                  mock.patch.object(connect_lan, "status", return_value=lan),
                  mock.patch.object(connect_vpn, "status", return_value=vpn),
                  mock.patch.object(connect_lan, "fingerprint", return_value="AB" * 32),
                  mock.patch.object(remote_alt, "lan_ip", return_value="192.168.1.20")):
        patch.start()
        test.addCleanup(patch.stop)


class Normalize(IsolatedState):
    def test_accepts_what_the_app_accepts(self):
        for text, expected in (("my-pc.example.net", "https://my-pc.example.net"),
                               ("HTTPS://My-PC.example.net:8443/", "https://my-pc.example.net:8443"),
                               ("10.77.0.2", "https://10.77.0.2")):
            self.assertEqual(phone_addresses.normalize(text), expected)

    def test_refuses_what_the_app_refuses(self):
        for bad in ("", "http://10.0.0.1", "a b", "host/path", "x..y", "-a.com", "1.2.3", "1.2.3.999", "host:0", "host:70000",
                    "ünï.com", "0x7f.1", "999.1.1.1"):
            with self.assertRaises(phone_addresses.AddressError, msg=bad):
                phone_addresses.normalize(bad)

    def test_http_gets_its_own_sentence(self):
        with self.assertRaises(phone_addresses.AddressError) as caught:
            phone_addresses.normalize("http://192.168.1.20:8766")
        self.assertIn("https", str(caught.exception))


class Custom(IsolatedState):
    def test_add_list_remove(self):
        self.assertEqual(phone_addresses.add_custom("My.Name.example.net"), "https://my.name.example.net")
        self.assertEqual(phone_addresses.custom_addresses(), ["https://my.name.example.net"])
        with self.assertRaises(phone_addresses.AddressError):
            phone_addresses.add_custom("my.name.example.net")           # a duplicate
        phone_addresses.remove_custom("https://my.name.example.net")
        self.assertEqual(phone_addresses.custom_addresses(), [])
        with self.assertRaises(phone_addresses.AddressError):
            phone_addresses.remove_custom("my.name.example.net")

    def test_the_list_is_capped(self):
        for number in range(phone_addresses.MAX_CUSTOM):
            phone_addresses.add_custom(f"h{number}.example.net")
        with self.assertRaises(phone_addresses.AddressError):
            phone_addresses.add_custom("one-more.example.net")

    def test_a_damaged_setting_is_an_empty_list(self):
        state.save_settings({phone_addresses.SETTING: "not a list"})
        self.assertEqual(phone_addresses.custom_addresses(), [])


class Candidates(IsolatedState):
    def setUp(self):
        super().setUp()
        patches(self)

    def by_id(self, **kw):
        return {item["id"]: item for item in phone_addresses.candidates(**kw)}

    def test_every_route_is_listed_with_what_the_phone_can_do(self):
        items = self.by_id(qr=lambda text: "<svg>" + text)
        self.assertEqual(items["tailscale"]["phone_entry"], "yes")
        self.assertEqual(items["lan:192.168.1.20"]["address"], "https://192.168.1.20:8766")
        self.assertEqual(items["lan:192.168.1.20"]["phone_entry"], "yes")    # self-signed: pairs pinned to its fingerprint
        self.assertEqual((items["lan:192.168.1.20"]["pair_here"], items["lan:192.168.1.20"]["pair_mode"]), ("yes", "pinned"))
        self.assertEqual(items["lan:192.168.1.20"]["fingerprint"], "AB" * 32)
        self.assertEqual(items["lan:192.168.1.20"]["check_code"], "ABAB-ABAB-ABAB-ABAB-ABAB")
        self.assertEqual((items["tailscale"]["pair_here"], items["tailscale"]["pair_mode"]), ("yes", "ca"))
        self.assertEqual(items["tunnel"]["pair_here"], "no")                 # closed on the VPN listener, on purpose
        self.assertEqual(items["tunnel"]["pair_mode"], "")
        self.assertEqual(items["tunnel"]["phone_entry"], "after_pairing")    # the VPN listener refuses pairing on purpose
        self.assertEqual(items["tunnel"]["address"], "https://app-name.duckdns.org")
        self.assertTrue(items["tailscale"]["qr_svg"].startswith("<svg"))
        lan_qr = items["lan:192.168.1.20"]["qr_svg"]
        self.assertTrue(lan_qr.startswith("<svg>jarvis-connect://pair?v=2"))
        self.assertIn("fp=" + "AB" * 32, lan_qr)                              # the QR carries the certificate fingerprint
        self.assertIn("a=192.168.1.20%3A8766", lan_qr)
        self.assertNotIn("&s=", lan_qr)                                        # never a secret: the code is made at the PC
        self.assertNotIn("fp=", items["tailscale"]["qr_svg"])                  # a normal certificate needs no pin
        self.assertEqual(items["tunnel"]["qr_svg"], "")

    def test_a_listener_that_is_off_is_listed_as_unavailable_with_the_reason(self):
        patches(self, tailscale={"address": "", "next": ["Sign in to Tailscale."]},
                lan={**LAN, "running": False, "addresses": []}, vpn={**VPN, "running": False, "address": "", "error": "no cert"})
        items = self.by_id()
        self.assertFalse(items["tailscale"]["available"])
        self.assertFalse(items["lan"]["available"])
        self.assertFalse(items["tunnel"]["available"])
        self.assertIn("no cert", items["tunnel"]["why"])

    def test_the_public_name_is_never_offered_as_the_address_to_type(self):
        remote_alt.save_config({"subdomain": "my-home"})
        item = self.by_id()["endpoint"]
        self.assertEqual((item["address"], item["phone_entry"], item["qr_svg"]), ("https://my-home.duckdns.org", "no", ""))
        self.assertIn("only finds your router", item["why"])
        self.assertIn("in-tunnel address", phone_addresses.view()["notes"][0])

    def test_custom_addresses_are_included(self):
        phone_addresses.add_custom("pc.example.net:8443")
        item = self.by_id()["custom:https://pc.example.net:8443"]
        self.assertTrue(item["custom"])

    def test_the_tunnel_ip_is_information_only(self):
        remote_alt._dir().mkdir(parents=True, exist_ok=True)
        remote_alt.server_conf_path().write_text("x", encoding="utf-8")
        item = self.by_id()["tunnel-ip"]
        self.assertEqual((item["address"], item["phone_entry"]), ("https://10.77.0.2", "no"))

    def test_nothing_in_the_list_holds_a_secret(self):
        text = repr(phone_addresses.view())
        for word in ("PrivateKey", "token", "device_key"):
            self.assertNotIn(word, text)


class Check(IsolatedState):
    def setUp(self):
        super().setUp()
        patches(self)

    def check(self, item_id, outcome):
        with mock.patch.object(phone_addresses, "fetch_health", return_value=outcome) as ask:
            return phone_addresses.check(item_id), ask

    def test_ok_says_what_it_cannot_prove(self):
        result, ask = self.check("tailscale", "ok")
        self.assertEqual(result["state"], "ok")
        self.assertIn("another network can still fail", result["detail"])
        self.assertEqual(ask.call_args.args[:2], ("my-pc.example-tailnet.ts.net", 443))

    def test_the_home_listener_is_checked_against_its_own_certificate_pin(self):
        _, ask = self.check("lan:192.168.1.20", "ok")
        self.assertEqual(ask.call_args.args, ("192.168.1.20", 8766, "AB" * 32))

    def test_each_failure_has_a_plain_sentence(self):
        for outcome, expected in (("dns", "fail"), ("refused", "fail"), ("timeout", "fail"), ("cert", "warn"),
                                  ("not_iris", "warn"), ("pin", "fail")):
            result, _ = self.check("tailscale", outcome)
            self.assertEqual(result["state"], expected, outcome)
            self.assertTrue(result["detail"])

    def test_a_website_host_is_called_out(self):
        result, _ = self.check("tailscale", "not_iris")
        self.assertIn("website host", result["detail"])

    def test_the_public_name_is_not_probed(self):
        remote_alt.save_config({"subdomain": "my-home"})
        with mock.patch.object(phone_addresses, "fetch_health") as ask:
            result = phone_addresses.check("endpoint")
        ask.assert_not_called()
        self.assertEqual(result["state"], "unknown")

    def test_an_unlisted_id_is_refused_and_an_empty_entry_says_why(self):
        with self.assertRaises(phone_addresses.AddressError):
            phone_addresses.check("nope")

    def test_an_entry_that_is_off_says_why_instead_of_probing(self):
        patches(self, lan={**LAN, "running": False, "addresses": []})
        with mock.patch.object(phone_addresses, "fetch_health") as ask:
            result = phone_addresses.check("lan")
        ask.assert_not_called()
        self.assertEqual(result["state"], "unknown")
        self.assertIn("Off", result["detail"])

    def test_tunnel_ip_is_a_plain_connection_test(self):
        remote_alt._dir().mkdir(parents=True, exist_ok=True)
        remote_alt.server_conf_path().write_text("x", encoding="utf-8")
        with mock.patch.object(phone_addresses, "_tcp", return_value=True):
            self.assertEqual(phone_addresses.check("tunnel-ip")["state"], "ok")
        with mock.patch.object(phone_addresses, "_tcp", return_value=False):
            self.assertEqual(phone_addresses.check("tunnel-ip")["state"], "fail")


class FetchHealth(IsolatedState):
    def test_a_new_pc_that_has_not_stored_the_authorities_yet_still_trusts_a_good_certificate(self):
        import ssl

        empty = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)      # what create_default_context gives on such a PC
        with mock.patch.object(phone_addresses.ssl, "create_default_context", return_value=empty), \
                mock.patch.object(phone_addresses.http.client, "HTTPSConnection") as made:
            made.return_value.connect.side_effect = ConnectionRefusedError
            self.assertEqual(phone_addresses.fetch_health("my-pc.example.ts.net", 443), "refused")
        used = made.call_args.kwargs["context"]
        self.assertTrue(any("ISRG Root X1" in str(item["subject"]) for item in used.get_ca_certs()))
        self.assertTrue(used.check_hostname and used.verify_mode == ssl.CERT_REQUIRED)

    class Conn:
        sock = mock.Mock(getpeercert=lambda binary_form=False: b"cert")

        def __init__(self, behaviour):
            self.behaviour = behaviour

        def connect(self):
            if isinstance(self.behaviour, BaseException):
                raise self.behaviour

        def request(self, *a):
            pass

        def getresponse(self):
            return mock.Mock(status=200, read=lambda n: self.behaviour)

        def close(self):
            pass

    def run_with(self, behaviour, pin=""):
        with mock.patch("http.client.HTTPSConnection", lambda *a, **k: self.Conn(behaviour)):
            return phone_addresses.fetch_health("host.example.net", 443, pin)

    def test_outcomes(self):
        import ssl

        self.assertEqual(self.run_with(b'{"ok": true, "api": 1, "build": "x"}'), "ok")
        self.assertEqual(self.run_with(b'{"hello": 1}'), "not_iris")
        self.assertEqual(self.run_with(b"<html>"), "other")
        self.assertEqual(self.run_with(ssl.SSLCertVerificationError()), "cert")
        self.assertEqual(self.run_with(ConnectionRefusedError()), "refused")
        self.assertEqual(self.run_with(socket.gaierror()), "dns")
        self.assertEqual(self.run_with(socket.timeout()), "timeout")

    def test_a_pin_must_match(self):
        import hashlib

        right = hashlib.sha256(b"cert").hexdigest().upper()
        good = b'{"ok": true, "build": "x"}'
        self.assertEqual(self.run_with(good, pin=right), "ok")
        self.assertEqual(self.run_with(good, pin="00" * 32), "pin")


class Routes(SignedIn):
    BASE = "/api/v1/connect/addresses"

    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(state, "paused", return_value=False))
        patches(self)

    def post(self, path, **body):
        return self.desk.post(f"{self.BASE}/{path}", headers=self.auth, json=body)

    def test_classified_and_this_pc_only(self):
        for path, action in (("check", "connect.addresses.check"), ("custom", "connect.addresses.custom")):
            self.assertEqual(permissions.ROUTES[f"{self.BASE}/{path}"], action)
            self.assertTrue(permissions.ACTIONS[action].needs_this_pc({}))
        rule = permissions.ACTIONS["connect.addresses.custom"]
        self.assertTrue(rule.allowed_paused({"action": "remove"}))
        self.assertFalse(rule.allowed_paused({"action": "add"}))
        self.assertFalse(rule.allowed_paused({}))

    def test_anonymous_and_remote_callers_are_refused(self):
        from starlette.testclient import TestClient
        import voice_call_server as server

        self.assertEqual(self.desk.get(self.BASE).status_code, 401)
        self.assertIn(self.desk.post(self.BASE + "/custom", json={"action": "add", "address": "a.example.net"}).status_code, (401, 403))
        remote = TestClient(server.build_app(), client=("203.0.113.9", 50123))
        self.addCleanup(remote.close)
        self.assertIn(remote.get(self.BASE, headers=self.auth).status_code, (401, 403))
        self.assertIn(remote.post(self.BASE + "/custom", headers=self.auth,
                                  json={"action": "add", "address": "a.example.net"}).status_code, (401, 403))
        self.assertEqual(phone_addresses.custom_addresses(), [])

    def test_list_add_check_remove(self):
        listing = self.desk.get(self.BASE, headers=self.auth)
        self.assertEqual(listing.status_code, 200)
        self.assertIn("tailscale", [item["id"] for item in listing.json()["addresses"]])
        self.assertEqual(self.post("custom", action="add", address="pc.example.net").json()["address"], "https://pc.example.net")
        self.assertEqual(self.post("custom", action="add", address="http://pc.example.net").status_code, 400)
        with mock.patch.object(phone_addresses, "_probe", return_value=("ok", "", {"ok": True, "pair": True})):
            checked = self.post("check", id="custom:https://pc.example.net").json()
        self.assertEqual((checked["state"], checked["pair_here"], checked["pair_mode"]), ("ok", "yes", "ca"))
        self.assertIn("<svg", checked["qr_svg"])
        self.assertEqual(self.post("check", id="nope").status_code, 400)
        self.assertEqual(self.post("custom", action="remove", address="pc.example.net").status_code, 200)
        self.assertEqual(self.post("custom", action="bogus").status_code, 400)

    def test_while_paused_only_removing_works(self):
        phone_addresses.add_custom("pc.example.net")
        with mock.patch.object(state, "paused", return_value=True):
            self.assertNotEqual(self.post("custom", action="add", address="b.example.net").status_code, 200)
            self.assertEqual(self.post("custom", action="remove", address="pc.example.net").status_code, 200)
