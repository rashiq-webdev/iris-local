"""Automatic certificate renewal (jarvis_core/cert_renew.py). No real lego, DuckDNS, Let's Encrypt or Credential Manager:
lego is a stub script run as a real child process (so the environment and argv are the real thing), the store is a fake
and the clock is fake. The token is a made-up sentinel, searched for everywhere it must not appear."""
import io
import json
import shutil
import sys
import textwrap
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import cert_renew, connect_vpn, remote_alt, state  # noqa: E402
from tests.test_connect_vpn import DOMAIN, make_certificate  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402
from tests.test_remote_alt import FakeStore, TOKEN  # noqa: E402

STUB = textwrap.dedent('''
    import json, os, shutil, sys
    mode = os.environ["STUB_MODE"]
    record = {"argv": sys.argv[1:], "token_in_env": os.environ.get("DUCKDNS_TOKEN", "")}
    open(os.environ["STUB_RECORD"], "w").write(json.dumps(record))
    print("lego says token=" + os.environ.get("DUCKDNS_TOKEN", ""))
    print("lego says token=" + os.environ.get("DUCKDNS_TOKEN", ""), file=sys.stderr)
    dest = sys.argv[sys.argv.index("--path") + 1] + "/certificates/"
    domain = sys.argv[sys.argv.index("--domains") + 1]
    if mode == "ok":
        for ext in (".crt", ".key"):
            shutil.copy(os.environ["STUB_NEW"] + "/" + domain + ext, dest + domain + ext)
    elif mode == "fail_after_write":
        open(dest + domain + ".crt", "w").write("half written")
        sys.exit(1)
    elif mode == "garbage":
        open(dest + domain + ".crt", "w").write("not a certificate")
    elif mode == "fail":
        sys.exit(1)
''')


class Base(IsolatedState):
    def setUp(self):
        super().setUp()
        self.store = FakeStore()
        self.certs = self.root / "certs" / "production" / "certificates"
        self.new = self.root / "new"
        make_certificate(self.certs, days=10)       # due: 10 days left
        make_certificate(self.new, days=90)
        self.stub = self.root / "stub_lego.py"
        self.stub.write_text(STUB, encoding="utf-8")
        self.record = self.root / "record.json"
        state.save_settings({"connect_vpn_enabled": True, "connect_vpn_domain": DOMAIN, "connect_vpn_cert_dir": str(self.certs)})
        self.mode = "ok"
        self.env = {"STUB_RECORD": str(self.record), "STUB_NEW": str(self.new)}
        for patch in (mock.patch.object(cert_renew, "_store", return_value=self.store),
                      mock.patch.object(remote_alt, "_store", return_value=self.store),
                      mock.patch.object(cert_renew, "lego_command", return_value=[sys.executable, str(self.stub)]),
                      mock.patch.dict("os.environ", self.env)):
            patch.start()
            self.addCleanup(patch.stop)
        self.store.set_secret(remote_alt.SECRET, TOKEN)

    def go(self, mode="ok", **kwargs):
        with mock.patch.dict("os.environ", {"STUB_MODE": mode}):
            return cert_renew.renew(**kwargs)

    def everything(self):
        parts = [p.read_text(encoding="utf-8", errors="ignore") for p in self.root.rglob("*") if p.is_file()
                 and p != self.stub and p != self.record]
        return "".join(parts)


class Status(Base):
    def test_days_left_from_the_certificate_file_with_a_fake_clock(self):
        info = cert_renew.status()
        self.assertEqual((info["domain"], info["present"], info["days_left"], info["due"]), (DOMAIN, True, 9, True))
        self.assertTrue(info["token_stored"])
        later = cert_renew._now() + cert_renew.datetime.timedelta(days=5)
        with mock.patch.object(cert_renew, "_now", return_value=later):
            self.assertEqual(cert_renew.status()["days_left"], 4)

    def test_token_not_stored_is_its_own_state(self):
        self.store.values.clear()
        info = cert_renew.status()
        self.assertFalse(info["token_stored"])
        self.assertIn("Token not stored", cert_renew.describe(info))

    def test_no_certificate_and_no_domain(self):
        shutil.rmtree(self.certs)
        self.assertEqual(cert_renew.status()["problem"], cert_renew.say("no_cert"))
        state.save_settings({"connect_vpn_domain": ""})
        self.assertEqual(cert_renew.status()["problem"], cert_renew.say("no_domain"))

    def test_the_connect_status_carries_it_without_the_token(self):
        with mock.patch.object(remote_alt, "service_state", return_value="missing"), \
                mock.patch.object(remote_alt, "_wireguard_exe", return_value=None), \
                mock.patch("jarvis_core.remote_access.status", return_value={"serving": False}), \
                mock.patch.object(remote_alt, "lan_ip", return_value="192.168.1.2"):
            view = remote_alt.status()
        self.assertEqual(view["certificate"]["days_left"], 9)
        self.assertNotIn(TOKEN, json.dumps(view))


class Renew(Base):
    def test_not_due_does_nothing(self):
        make_certificate(self.certs, days=60)
        before = (self.certs / f"{DOMAIN}.crt").read_bytes()
        result = self.go()
        self.assertEqual(result["code"], "not_due")
        self.assertTrue(result["ok"])
        self.assertFalse(self.record.exists())                      # lego never ran
        self.assertEqual((self.certs / f"{DOMAIN}.crt").read_bytes(), before)

    def test_due_runs_lego_with_the_token_in_the_environment_only(self):
        old = (self.certs / f"{DOMAIN}.crt").read_bytes()
        result = self.go()
        self.assertEqual(result["code"], "renewed")
        record = json.loads(self.record.read_text())
        self.assertEqual(record["token_in_env"], TOKEN)
        self.assertNotIn(TOKEN, " ".join(record["argv"]))
        argv = record["argv"]
        self.assertEqual(argv[0], "run")                            # v5: flags after `run`; there is no `renew` command
        for pair in (("--dns", "duckdns"), ("--domains", DOMAIN), ("--renew-days", "30"), ("--server", "letsencrypt")):
            self.assertEqual(argv[argv.index(pair[0]) + 1], pair[1])
        self.assertEqual(argv[argv.index("--path") + 1], str(self.certs.parent))
        self.assertNotEqual((self.certs / f"{DOMAIN}.crt").read_bytes(), old)
        self.assertGreater(result["days_left"], 80)
        self.assertIn("listener", result["restart"])

    def test_failure_keeps_the_old_certificate(self):
        old = [(self.certs / f"{DOMAIN}{ext}").read_bytes() for ext in (".crt", ".key")]
        for mode in ("fail", "fail_after_write", "garbage"):
            result = self.go(mode)
            self.assertFalse(result["ok"], mode)
            self.assertEqual([(self.certs / f"{DOMAIN}{ext}").read_bytes() for ext in (".crt", ".key")], old, mode)
        self.assertEqual(result["code"], "bad_new_cert")
        self.assertEqual(cert_renew.last_result()["code"], "bad_new_cert")

    def test_missing_token_lego_or_certificate_never_run_lego(self):
        self.store.values.clear()
        self.assertEqual(self.go()["code"], "no_token")
        self.store.set_secret(remote_alt.SECRET, "short")
        self.assertEqual(self.go()["code"], "bad_token")
        self.store.set_secret(remote_alt.SECRET, TOKEN)
        with mock.patch.object(cert_renew, "lego_command", return_value=[str(self.root / "missing.exe")]):
            self.assertEqual(self.go()["code"], "no_lego")
        self.assertFalse(self.record.exists())

    def test_a_running_renewal_blocks_another(self):
        lock = cert_renew._lock()
        self.assertEqual(self.go()["code"], "busy")
        lock.unlink()
        self.assertEqual(self.go()["code"], "renewed")

    def test_the_token_is_in_no_output_audit_or_file(self):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.dict("os.environ", {"STUB_MODE": "ok"}):
            code = cert_renew.main(["renew"])
        self.assertEqual(code, 0)
        make_certificate(self.certs, days=10)                       # due again
        with redirect_stdout(out), mock.patch.dict("os.environ", {"STUB_MODE": "fail"}):
            self.assertEqual(cert_renew.main(["renew"]), 1)
        with redirect_stdout(out):
            cert_renew.main(["status"])
        self.assertNotIn(TOKEN, out.getvalue())
        self.assertNotIn(TOKEN, self.everything())
        self.assertTrue(any(e["kind"] == "cert_renew" for e in state.recent_audit(20)))
        self.assertNotIn(TOKEN, json.dumps(state.recent_audit(50)))

    def test_an_unexpected_error_is_a_fixed_sentence(self):
        with mock.patch.object(cert_renew, "_run_lego", side_effect=RuntimeError(f"boom {TOKEN}")):
            result = self.go()
        self.assertEqual(result["code"], "unexpected")
        self.assertNotIn(TOKEN, json.dumps(result) + self.everything())


class StoreToken(Base):
    def test_valid_token_goes_to_the_shared_secret_only(self):
        self.store.values.clear()
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.object(cert_renew.getpass, "getpass", return_value=TOKEN):
            self.assertEqual(cert_renew.main(["store-token"]), 0)
        self.assertEqual(self.store.values[remote_alt.SECRET], TOKEN)   # the same secret the DuckDNS updater reads
        self.assertNotIn(TOKEN, out.getvalue() + self.everything())

    def test_bad_token_is_refused_without_echo(self):
        self.store.values.clear()
        result = cert_renew.store_token(ask=lambda prompt: "bad token with spaces " + "x" * 3)
        self.assertFalse(result["ok"])
        self.assertEqual(self.store.values, {})
        self.assertNotIn("bad token", result["message"])


class DuckDnsRecordGuard(Base):
    def test_the_certificate_name_is_never_updated_by_any_updater(self):
        state.save_settings({"connect_vpn_domain": "irisconnect.duckdns.org"})
        with mock.patch.object(remote_alt, "_http_get") as call:
            for name in ("irisconnect", "IrisConnect", " irisconnect "):
                self.assertEqual(remote_alt.duckdns_update(name, TOKEN), {"ok": False, "error": "protected"})
            remote_alt.save_config({"subdomain": "irisconnect"})    # an old saved config naming the protected record
            self.assertEqual(remote_alt.update_now()["error"], "protected")
            with self.assertRaises(remote_alt.AltError):
                remote_alt.set_duckdns("irisconnect.duckdns.org")
        call.assert_not_called()

    def test_another_name_still_updates(self):
        state.save_settings({"connect_vpn_domain": "irisconnect.duckdns.org"})
        with mock.patch.object(remote_alt, "_http_get", return_value="OK\n198.51.100.7\n\nUPDATED") as call:
            self.assertTrue(remote_alt.duckdns_update("my-home", TOKEN, "198.51.100.7")["ok"])
        call.assert_called_once()

    def test_renewal_never_calls_the_address_updater(self):
        with mock.patch.object(remote_alt, "duckdns_update") as update, mock.patch.object(remote_alt, "update_now") as now:
            self.assertEqual(self.go()["code"], "renewed")
        update.assert_not_called()
        now.assert_not_called()


class ListenerPickup(Base):
    def test_a_replaced_certificate_makes_the_running_listener_restart(self):
        config = connect_vpn.settings()
        running = {name: config[name] for name in ("bind", "port", "domain", "peers", "cert_dir")}
        running["cert_stamp"] = connect_vpn.cert_stamp(config)
        self.assertTrue(connect_vpn._same(config, running))
        self.go()                                                    # renews: the files change
        self.assertFalse(connect_vpn._same(connect_vpn.settings(), running))
