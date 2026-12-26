"""Wrong call PINs (security review item 2): counted per caller, kept on disk, with longer and longer locks."""
import json
import threading
import time
import unittest
from unittest import mock

from tests.web_client import TestClient

import voice_call_server as server
from jarvis_core import state
from tests.test_core import IsolatedState

OWNER, OTHER = {"tailscale-user-login": "Owner@Example.com"}, {"tailscale-user-login": "other@example.com"}
PIN = "48291637"


class LoginGuardTests(IsolatedState):
    def setUp(self):
        super().setUp()
        state.save_settings({"call_pin": PIN})
        for patch in (mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "_login_guard", self.new_guard())):
            patch.start()
            self.addCleanup(patch.stop)
        self.remote = TestClient(server.build_app(), client=("127.0.0.1", 50123))
        self.now = time.time()

    def new_guard(self):
        from jarvis_core.login_guard import LoginGuard

        return LoginGuard(self.root / "login-failures.json")

    def login(self, pin="00000000", headers=OWNER):
        return self.remote.post("/login", json={"pin": pin}, headers=headers).status_code

    def at(self, seconds):
        return mock.patch("jarvis_core.login_guard.now", lambda: self.now + seconds)

    def audited(self, outcome):
        lines = [json.loads(line) for line in state.AUDIT.read_text(encoding="utf-8").splitlines()]
        return [line for line in lines if line.get("outcome") == outcome]

    def test_a_restart_does_not_reset_the_count(self):
        for _ in range(5):
            self.assertEqual(self.login(), 403)
        server._login_guard = self.new_guard()  # what a restarted server starts with
        self.assertEqual(self.login(PIN), 429)

    def test_the_locks_get_longer_and_the_last_one_waits_for_the_owner(self):
        when = 0
        for wait in (300, 1800):
            with self.at(when):
                for _ in range(5):
                    self.assertEqual(self.login(), 403)
                self.assertEqual(self.login(PIN), 429)
            with self.at(when + wait - 5):
                self.assertEqual(self.login(PIN), 429)
            when += wait + 5
        with self.at(when):
            for _ in range(5):
                self.assertEqual(self.login(), 403)
        with self.at(when + 90 * 86400):
            self.assertEqual(self.login(PIN), 429)
            server._login_guard.reset()
            self.assertEqual(self.login(PIN), 200)

    def test_one_login_never_locks_out_another_or_this_pc(self):
        for _ in range(6):
            self.login(headers=OTHER)
        self.assertEqual(self.login(PIN, OTHER), 429)
        self.assertEqual(self.login(PIN, OWNER), 200)
        self.assertEqual(self.login(PIN, {}), 200)  # this PC

    def test_the_case_of_the_login_does_not_give_more_tries(self):
        for name in ("a@x.com", "A@x.com", " a@X.com", "a@x.COM", "A@X.COM"):
            self.login(headers={"tailscale-user-login": name})
        self.assertEqual(self.login(PIN, {"tailscale-user-login": "a@x.com"}), 429)

    def test_the_right_pin_starts_the_count_again(self):
        for _ in range(4):
            self.login()
        self.assertEqual(self.login(PIN), 200)
        for _ in range(4):
            self.assertEqual(self.login(), 403)
        self.assertEqual(self.login(PIN), 200)

    def test_a_flood_of_different_logins_is_bounded(self):
        """A program on this PC can write any login header: it must not get five new tries for each name forever."""
        with mock.patch.object(state, "audit"):
            answers = [self.login(headers={"tailscale-user-login": f"u{n}@example.com"}) for n in range(80)]
        self.assertIn(429, answers)
        saved = json.loads((self.root / "login-failures.json").read_text(encoding="utf-8"))
        self.assertLessEqual(len(saved["callers"]), 51)

    def test_a_damaged_file_stops_other_devices_but_never_this_pc(self):
        for damaged in ("{not json", "[]", '{"callers": {"login:owner@example.com": {"wrong": "x"}}}', '{"callers": 3}'):
            (self.root / "login-failures.json").write_text(damaged, encoding="utf-8")
            server._login_guard = self.new_guard()
            self.assertEqual(self.login(PIN), 429, damaged)
            self.assertEqual(self.login(PIN, {}), 200, damaged)
            server._login_guard = self.new_guard()  # still locked for the others after a restart
            self.assertEqual(self.login(PIN), 429, damaged)
            server._login_guard.reset()
            self.assertEqual(self.login(PIN), 200, damaged)

    def test_a_clock_set_back_does_not_lock_for_longer_than_the_longest_wait(self):
        for _ in range(5):
            self.login()
        with self.at(-10 * 86400):
            self.assertEqual(self.login(PIN), 429)
        with self.at(-10 * 86400 + 1900):
            self.assertEqual(self.login(PIN), 200)

    def test_tries_at_the_same_moment_are_all_counted(self):
        guard = server._login_guard
        allowed = []
        start = threading.Barrier(20)

        def attempt():
            start.wait()
            allowed.append(guard.attempt("login:x")[0])

        threads = [threading.Thread(target=attempt) for _ in range(20)]
        [thread.start() for thread in threads]
        [thread.join() for thread in threads]
        self.assertEqual(allowed.count(True), 5)

    def test_it_still_counts_when_the_file_cannot_be_written(self):
        with mock.patch.object(state, "atomic_write", side_effect=OSError("disk full")):
            for _ in range(5):
                self.login()
            self.assertEqual(self.login(PIN), 429)

    def test_a_reset_by_another_program_reaches_a_running_server(self):
        for _ in range(5):
            self.login()
        self.new_guard().reset()  # iris-settings remote-pin unlock
        self.assertEqual(self.login(PIN), 200)

    def test_wrong_pins_and_the_lock_are_audited_without_flooding(self):
        for _ in range(60):
            self.login()
        self.assertEqual(len([row for row in self.audited("login_denied") if "wrong PIN'" in str(row["details"]) or '"wrong PIN"' in str(row["details"])]), 5)
        self.assertEqual(len(self.audited("login_locked")), 1)
        self.assertLessEqual(len(self.audited("login_denied")), 5 + state.AUDIT_CAP)
        self.assertNotIn("00000000", state.AUDIT.read_text(encoding="utf-8"))

    def test_iris_desktop_can_sign_in_while_the_pin_is_locked(self):
        token = self.root / "local-hud-token"
        token.write_text("local-secret", encoding="utf-8")
        for _ in range(16):
            self.login(headers={})
        self.assertEqual(self.login(PIN, {}), 429)
        with mock.patch.object(server, "LOCAL_TOKEN", token):
            reply = self.remote.post("/api/v1/session", json={"token": "local-secret"})
            self.assertEqual(reply.status_code, 200, reply.text)


class DataFolderTests(IsolatedState):
    def test_the_servers_own_guard_follows_the_data_folder(self):
        """Its path was fixed at import, so a test that signed in wrote to the owner's real data folder."""
        self.assertEqual(server._login_guard.path, self.root / "login-failures.json")


class PinLengthTests(IsolatedState):
    def test_a_new_pin_has_eight_digits_and_an_old_one_is_kept(self):
        self.assertRegex(server.settings()["call_pin"], r"^\d{8}$")
        state.save_settings({"call_pin": "482916"})
        self.assertEqual(server.settings()["call_pin"], "482916")

    def test_an_old_six_digit_pin_still_signs_in(self):
        state.save_settings({"call_pin": "482916"})
        with mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")):
            client = TestClient(server.build_app(), client=("127.0.0.1", 50123))
            self.assertEqual(client.post("/login", json={"pin": "482916"}).status_code, 200)

    def test_the_command_line_makes_eight_digits_and_refuses_a_short_pin(self):
        import contextlib
        import io

        def run(*args):
            out = io.StringIO()
            with mock.patch("sys.argv", ["voice_call_server.py", *args]), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(io.StringIO()):
                server.main()
            return json.loads(out.getvalue())["pin"]

        with mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")):
            self.assertRegex(run("--new-pin"), r"^\d{8}$")
            self.assertEqual(run("--set-pin", "1234567890"), "1234567890")
            for bad in ("482916", "1234567", "1234567a", "1" * 13):
                with self.assertRaises(SystemExit):
                    run("--set-pin", bad)

    def test_the_sign_in_page_takes_the_longer_pin(self):
        page = server.PAGE.read_text(encoding="utf-8")
        self.assertIn('id="pin" inputmode="numeric" autocomplete="one-time-code" maxlength="12"', page)


class PinPanelTests(IsolatedState):
    """Iris Desktop > My devices > Pair: change an old PIN, and let a locked caller try again."""

    def setUp(self):
        super().setUp()
        state.save_settings({"call_pin": "482916"})
        store = server._SessionStore(self.root / "web-sessions.json")
        from jarvis_core.login_guard import LoginGuard

        guard = LoginGuard(self.root / "login-failures.json")
        for patch in (mock.patch.object(server, "_sessions", store), mock.patch.object(server, "_login_guard", guard)):
            patch.start()
            self.addCleanup(patch.stop)
        store.add("desk", time.time() + 60, device="desktop")
        self.pc = TestClient(server.build_app(), client=("127.0.0.1", 50123), headers={"Authorization": "Bearer desk"})

    def test_an_old_short_pin_is_pointed_out_but_never_sent(self):
        reply = self.pc.get("/api/v1/connect/pin")
        self.assertTrue(reply.json()["short_pin"])
        self.assertNotIn("482916", reply.text)
        state.save_settings({"call_pin": PIN})
        self.assertFalse(self.pc.get("/api/v1/connect/pin").json()["short_pin"])

    def test_a_new_pin_needs_a_yes_because_it_unpairs_every_phone(self):
        from jarvis_core import app_devices

        key = app_devices.register("Pixel")
        reply = self.pc.post("/api/v1/connect/pin", json={"new_pin": True})
        self.assertEqual(reply.status_code, 400, reply.text)
        self.assertEqual(state.load_settings()["call_pin"], "482916")
        reply = self.pc.post("/api/v1/connect/pin", json={"new_pin": True, "confirmed": True})
        self.assertRegex(reply.json()["pin"], r"^\d{8}$")
        self.assertEqual(state.load_settings()["call_pin"], reply.json()["pin"])
        self.assertFalse(app_devices.check(key))

    def test_locked_callers_are_listed_and_can_be_let_in_again(self):
        for _ in range(5):
            self.pc.post("/login", json={"pin": "1"}, headers={"tailscale-user-login": "owner@example.com"})
        self.assertEqual([row["who"] for row in self.pc.get("/api/v1/connect/pin").json()["locked"]], ["owner@example.com"])
        reply = self.pc.post("/api/v1/connect/pin", json={"unlock": True})
        self.assertEqual((reply.status_code, reply.json()["locked"]), (200, []))

    def test_only_this_pc_can_unlock_or_change_the_pin(self):
        away = TestClient(server.build_app())
        away.post("/login", json={"pin": "482916"})
        for change in ({"unlock": True}, {"new_pin": True, "confirmed": True}):
            self.assertEqual(away.post("/api/v1/connect/pin", json=change).status_code, 403)
        self.assertEqual(state.load_settings()["call_pin"], "482916")


if __name__ == "__main__":
    unittest.main()
