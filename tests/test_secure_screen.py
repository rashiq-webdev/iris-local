"""View-only lock screen / UAC access: the helper's policy, the server's client, and the routes."""
import sys as _sys
import unittest as _unittest

if _sys.platform != "win32":
    raise _unittest.SkipTest("Windows-only feature: not available on Linux yet (see docs/linux/LINUX_SUPPORT.md)")
import importlib.util
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_core import app_devices, permissions, secure_screen, state  # noqa: E402
from jarvis_core.unlock import sign  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402
from tests.test_local_only import device_patches  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0fake-jpeg-bytes"


class FakeHelper:
    """Plays the SYSTEM helper: watches requests\\, checks the signature, answers into results\\ and shots\\."""

    def __init__(self, home, key=b"k" * 32, answer=None):
        self.home, self.key, self.answer = Path(home), key, answer
        for name in ("requests", "results", "shots"):
            (self.home / name).mkdir(parents=True, exist_ok=True)
        (self.home / "key").write_bytes(key)
        self.seen, self.stop = [], threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        while not self.stop.is_set():
            for path in sorted((self.home / "requests").glob("*.json")):
                request = json.loads(path.read_text())
                path.unlink()
                ok = request["mac"] == sign(self.key, request["nonce"], request["time"], request["action"],
                                            request["account"], request["tile"])
                self.seen.append((request["action"], ok))
                nonce = request["nonce"]
                result = self.answer(nonce, self.home) if self.answer and ok else {"ok": False, "detail": "bad signature"}
                (self.home / "results" / f"{nonce}.json").write_text(json.dumps(result))
            time.sleep(0.02)

    def close(self):
        self.stop.set()
        self.thread.join(2)


def frame(nonce, home, bytes_=JPEG, desktop="Winlogon"):
    (home / "shots" / f"{nonce}.jpg").write_bytes(bytes_)
    return {"ok": True, "desktop": desktop, "w": 1280, "h": 720, "file": f"{nonce}.jpg", "detail": "frame saved"}


@unittest.skipUnless(importlib.util.find_spec("unlock_agent"), "the unlock helper is in the owner's private build only")
class HelperPolicy(unittest.TestCase):
    """unlock_agent is Windows-only code, but its policy functions are plain Python."""

    @classmethod
    def setUpClass(cls):
        import unlock_agent

        cls.agent = unlock_agent

    def test_only_the_lock_screen_or_a_secure_prompt_may_be_captured(self):
        allowed = self.agent.shot_allowed
        self.assertTrue(allowed("Winlogon", False))      # sign-in box, UAC prompt
        self.assertTrue(allowed("winlogon", False))
        self.assertTrue(allowed("Default", True))        # the lock screen's curtain (LockApp in front)
        self.assertFalse(allowed("Default", False))      # the normal desktop: never through the SYSTEM helper
        self.assertFalse(allowed("", False))
        self.assertFalse(allowed("Screen-saver", False))

    def test_a_frame_file_is_named_by_hex_only(self):
        valid = self.agent.valid_nonce
        self.assertTrue(valid("0123456789abcdef0123456789abcdef"))
        for bad in ("", "short", "../../Windows/x" + "a" * 20, "g" * 32, "A" * 32, "a" * 65, "a" * 15, "a/b" + "a" * 20):
            self.assertFalse(valid(bad), bad)

    def test_handle_shot_refuses_a_bad_nonce_before_touching_anything(self):
        with mock.patch.object(self.agent, "run_shot_in_session", side_effect=AssertionError("must not run")):
            self.assertEqual(self.agent.handle_shot("../x")["detail"], "unknown request")

    def test_uncollected_frames_are_deleted(self):
        with tempfile.TemporaryDirectory() as folder:
            old, new = Path(folder, "old.jpg"), Path(folder, "new.jpg")
            old.write_bytes(b"x")
            new.write_bytes(b"x")
            now = time.time()
            import os
            os.utime(old, (now - 60, now - 60))
            with mock.patch.object(self.agent, "SHOTS", Path(folder)):
                self.agent.clean_shots(now)
            self.assertFalse(old.exists())
            self.assertTrue(new.exists())

    def _shot(self, tmp, **fakes):
        return self.agent.take_shot(str(Path(tmp, "r.json")), str(Path(tmp, "f.jpg")), **fakes)

    def test_review_f1_a_frame_is_discarded_if_the_pc_was_unlocked_while_it_was_copied(self):
        calls = []

        def lockapp():  # the curtain is up for the first check and gone for the second
            calls.append(1)
            return len(calls) == 1

        with tempfile.TemporaryDirectory() as tmp:
            result = self._shot(tmp, follow=lambda: True, desktop_name=lambda: "Default", lockapp=lockapp,
                                capture=lambda: (4, 2, bytes(4 * 2 * 4)))
            self.assertEqual((result["ok"], result["reason"]), (False, "not_locked"))
            self.assertFalse(Path(tmp, "f.jpg").exists())
            self.assertEqual(len(calls), 2)

    def test_review_f1_a_normal_desktop_is_never_captured(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self._shot(tmp, follow=lambda: True, desktop_name=lambda: "Default", lockapp=lambda: False,
                                capture=lambda: (_ for _ in ()).throw(AssertionError("must not capture")))
            self.assertEqual(result["reason"], "not_locked")

    def test_a_locked_screen_is_saved_as_a_jpeg(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self._shot(tmp, follow=lambda: True, desktop_name=lambda: "Winlogon", lockapp=lambda: False,
                                capture=lambda: (8, 4, bytes(8 * 4 * 4)))
            self.assertTrue(result["ok"])
            self.assertTrue(Path(tmp, "f.jpg").read_bytes().startswith(bytes([0xFF, 0xD8])))

    def test_review_f3_a_path_in_the_nonce_is_never_valid_for_any_action(self):
        from jarvis_core import unlock

        key, stamp = b"k" * 32, time.time()
        for action in ("unlock", "switch", "shot"):
            for nonce in ("..\..\..\Windows\Temp\\" + "a" * 16, "../" * 3 + "a" * 16, "A" * 32, "g" * 32):
                request = {"nonce": nonce, "time": stamp, "action": action, "account": "", "tile": "",
                           "mac": unlock.sign(key, nonce, stamp, action, "", "")}
                self.assertFalse(self.agent.valid(request, key, {}), (action, nonce))
        good = "a" * 32
        request = {"nonce": good, "time": stamp, "action": "shot", "account": "", "tile": "",
                   "mac": unlock.sign(key, good, stamp, "shot", "", "")}
        self.assertTrue(self.agent.valid(request, key, {}))

    def test_review_f4_unlock_requests_are_served_before_shots(self):
        with tempfile.TemporaryDirectory() as folder:
            for index, action in enumerate(["shot", "shot", "unlock", "shot", "switch"]):
                Path(folder, f"{index:02d}.json").write_text(json.dumps({"action": action, "n": index}))
            with mock.patch.object(self.agent, "REQUESTS", Path(folder)):
                order = [(r["action"], r["n"]) for r in self.agent.pending_requests()]
            self.assertEqual(order, [("unlock", 2), ("switch", 4), ("shot", 0), ("shot", 1), ("shot", 3)])
            self.assertEqual(list(Path(folder).glob("*.json")), [])  # each was consumed

    def test_review_f4_a_garbage_request_file_cannot_break_the_queue(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "a.json").write_text("not json")
            Path(folder, "b.json").write_text("[1, 2]")
            with mock.patch.object(self.agent, "REQUESTS", Path(folder)):
                self.assertEqual(self.agent.pending_requests(), [{}, {}])

    def test_review_f6_stale_answers_are_pruned_too(self):
        import os

        with tempfile.TemporaryDirectory() as shots, tempfile.TemporaryDirectory() as results:
            old, fresh = Path(results, "old.json"), Path(results, "fresh.json")
            old.write_text("{}")
            fresh.write_text("{}")
            now = time.time()
            os.utime(old, (now - 3600, now - 3600))
            with mock.patch.object(self.agent, "SHOTS", Path(shots)), mock.patch.object(self.agent, "RESULTS", Path(results)):
                self.agent.clean_shots(now)
            self.assertFalse(old.exists())
            self.assertTrue(fresh.exists())


class Client(IsolatedState):
    def setUp(self):
        super().setUp()
        gap = mock.patch.object(secure_screen, "MIN_GAP", 0)  # the cooldown has its own test (Cooldown)
        gap.start()
        self.addCleanup(gap.stop)
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.home = Path(self.folder.name)

    def test_a_signed_request_gets_the_frame(self):
        helper = FakeHelper(self.home, answer=frame)
        self.addCleanup(helper.close)
        result = secure_screen.request_shot(5, self.home)
        self.assertTrue(result["ok"])
        self.assertEqual((result["jpeg"], result["w"], result["h"], result["desktop"]), (JPEG, 1280, 720, "Winlogon"))
        self.assertEqual(helper.seen, [("shot", True)])

    def test_the_normal_desktop_is_reported_not_captured(self):
        helper = FakeHelper(self.home, answer=lambda n, h: {"ok": False, "reason": "not_locked", "detail": "not locked"})
        self.addCleanup(helper.close)
        result = secure_screen.request_shot(5, self.home)
        self.assertEqual((result["ok"], result["reason"]), (False, "not_locked"))

    def test_not_installed_and_old_helper_are_explained(self):
        self.assertEqual(secure_screen.request_shot(1, self.home)["reason"], "not_installed")
        (self.home / "key").write_bytes(b"k" * 32)  # a key but no shots folder: an older helper
        result = secure_screen.request_shot(1, self.home)
        self.assertEqual(result["reason"], "not_installed")
        # A button, never a script to run; the public build has no helper to install and says so.
        private = (Path(__file__).resolve().parents[1] / "scripts" / "setup-unlock.ps1").is_file()
        self.assertIn("press the unlock button" if private else "doesn't include it", result["detail"])
        self.assertFalse(secure_screen.available(self.home))

    def test_no_answer_times_out_and_withdraws_the_request(self):
        for name in ("requests", "results", "shots"):
            (self.home / name).mkdir()
        (self.home / "key").write_bytes(b"k" * 32)
        result = secure_screen.request_shot(0.3, self.home)
        self.assertEqual(result["reason"], "no_answer")
        self.assertEqual(list((self.home / "requests").glob("*")), [])

    def test_a_helper_that_names_another_file_is_not_believed(self):
        def wrong(nonce, home):
            (home / "shots" / "other.jpg").write_bytes(JPEG)
            return {"ok": True, "desktop": "Winlogon", "w": 1, "h": 1, "file": "other.jpg"}

        helper = FakeHelper(self.home, answer=wrong)
        self.addCleanup(helper.close)
        self.assertFalse(secure_screen.request_shot(5, self.home)["ok"])

    def test_a_frame_that_is_not_a_jpeg_or_is_huge_is_refused(self):
        for payload in (b"not a jpeg", b"\xff\xd8" + b"0" * (secure_screen.MAX_FRAME_BYTES + 1)):
            helper = FakeHelper(self.home, answer=lambda n, h, p=payload: frame(n, h, p))
            result = secure_screen.request_shot(5, self.home)
            helper.close()
            self.assertFalse(result["ok"])

    def test_a_forged_signature_is_not_served(self):
        helper = FakeHelper(self.home, key=b"a" * 32, answer=frame)
        self.addCleanup(helper.close)
        (self.home / "key").write_bytes(b"b" * 32)  # this side signs with a different key
        self.assertEqual(secure_screen.request_shot(5, self.home)["detail"], "bad signature")


class Cooldown(IsolatedState):
    def test_review_f4_a_second_request_inside_the_gap_is_refused_without_touching_the_helper(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            helper = FakeHelper(home, answer=frame)
            self.addCleanup(helper.close)
            secure_screen._last[0] = 0.0
            first = secure_screen.request_shot(5, home)
            second = secure_screen.request_shot(5, home)
            self.assertTrue(first["ok"])
            self.assertEqual((second["ok"], second["reason"]), (False, "too_fast"))
            self.assertEqual(len(helper.seen), 1)


class Routes(IsolatedState):
    SHOT = "/api/v1/screen/secure"
    SETTING = "/api/v1/settings/secure-screen"
    PHONE = {"X-Jarvis-Device": "phone"}

    def setUp(self):
        super().setUp()
        import voice_call_server as server
        from tests.web_client import TestClient

        self.client = TestClient(server.build_app(), client=("127.0.0.1", 50123), raise_server_exceptions=False)
        for patch in device_patches():
            patch.start()
            self.addCleanup(patch.stop)

    def desktop(self, this_pc=True):
        from jarvis_server import web

        for patch in (mock.patch.object(web, "authorized", return_value=True),
                      mock.patch.object(web, "caller", return_value=permissions.Caller("desktop", "", this_pc))):
            patch.start()
            self.addCleanup(patch.stop)

    def turn_on(self):
        state.save_settings({"secure_screen_view": True})

    def test_the_grant_exists_and_is_off_by_default(self):
        self.assertIn("screen.secure", app_devices.CAPABILITIES)
        self.assertNotIn("screen.secure", app_devices.DEFAULT_GRANTS)
        self.assertFalse(state.load_settings()["secure_screen_view"])

    def test_signed_out_is_401(self):
        self.assertEqual(self.client.get(self.SHOT).status_code, 401)
        self.assertEqual(self.client.get(self.SETTING).status_code, 401)
        self.assertEqual(self.client.post(self.SETTING, json={"on": True, "confirmed": True}).status_code, 401)

    def test_off_by_default_even_for_this_pc(self):
        self.desktop()
        reply = self.client.get(self.SHOT)
        self.assertEqual((reply.status_code, reply.json()["reason"]), (403, "off"))

    def test_a_phone_without_the_secure_grant_is_refused(self):
        self.turn_on()
        with mock.patch.object(app_devices, "allowed", side_effect=lambda d, grant: grant != "screen.secure"):
            reply = self.client.get(self.SHOT, headers=self.PHONE)
        self.assertEqual(reply.status_code, 403)

    def test_a_phone_with_only_the_secure_grant_but_no_screen_view_is_refused(self):
        self.turn_on()
        with mock.patch.object(app_devices, "allowed", side_effect=lambda d, grant: grant == "screen.secure"):
            reply = self.client.get(self.SHOT, headers=self.PHONE)
        self.assertEqual(reply.status_code, 403)

    def test_review_f2_a_pin_browser_session_has_no_grants_and_is_refused(self):
        from jarvis_server import web

        self.turn_on()
        for patch in (mock.patch.object(web, "authorized", return_value=True),
                      mock.patch.object(web, "caller", return_value=permissions.Caller("web", "", False))):
            patch.start()
            self.addCleanup(patch.stop)
        with mock.patch.object(secure_screen, "request_shot", side_effect=AssertionError("must not ask the helper")):
            self.assertEqual(self.client.get(self.SHOT).status_code, 403)

    def test_too_fast_is_429_with_retry_after(self):
        self.desktop()
        self.turn_on()
        slow = {"ok": False, "reason": "too_fast", "detail": "Slow down"}
        with mock.patch.object(secure_screen, "available", return_value=True),                 mock.patch.object(secure_screen, "request_shot", return_value=slow):
            reply = self.client.get(self.SHOT)
        self.assertEqual((reply.status_code, reply.headers["retry-after"]), (429, "1"))

    def test_paused_refuses(self):
        self.desktop()
        self.turn_on()
        with mock.patch.object(state, "paused", return_value=True):
            self.assertEqual(self.client.get(self.SHOT).status_code, 409)

    def test_not_installed_is_503(self):
        self.desktop()
        self.turn_on()
        with mock.patch.object(secure_screen, "available", return_value=False):
            reply = self.client.get(self.SHOT)
        self.assertEqual((reply.status_code, reply.json()["reason"]), (503, "not_installed"))

    def test_a_frame_is_served_as_a_jpeg_and_logged_without_the_picture(self):
        self.desktop()
        self.turn_on()
        good = {"ok": True, "jpeg": JPEG, "w": 1280, "h": 720, "desktop": "Winlogon"}
        with mock.patch.object(secure_screen, "available", return_value=True), \
                mock.patch.object(secure_screen, "request_shot", return_value=good):
            reply = self.client.get(self.SHOT)
        self.assertEqual((reply.status_code, reply.content), (200, JPEG))
        self.assertEqual(reply.headers["content-type"], "image/jpeg")
        self.assertEqual(reply.headers["cache-control"], "no-store")
        self.assertEqual(reply.headers["x-jarvis-desktop"], "Winlogon")
        audit = state.AUDIT.read_text(encoding="utf-8")
        self.assertIn("secure_screen", audit)
        self.assertNotIn("jpeg", audit.lower().replace("image/jpeg", ""))

    def test_the_normal_desktop_is_409_not_locked(self):
        self.desktop()
        self.turn_on()
        no = {"ok": False, "reason": "not_locked", "detail": "not locked"}
        with mock.patch.object(secure_screen, "available", return_value=True), \
                mock.patch.object(secure_screen, "request_shot", return_value=no):
            reply = self.client.get(self.SHOT)
        self.assertEqual((reply.status_code, reply.json()["reason"]), (409, "not_locked"))

    def test_turning_it_on_needs_this_pc_and_a_confirmation(self):
        self.assertEqual(self.client.post(self.SETTING, json={"on": True, "confirmed": True}, headers=self.PHONE).status_code, 403)
        self.assertFalse(state.load_settings()["secure_screen_view"])
        self.desktop()
        self.assertEqual(self.client.post(self.SETTING, json={"on": True}).status_code, 400)
        self.assertFalse(state.load_settings()["secure_screen_view"])
        reply = self.client.post(self.SETTING, json={"on": True, "confirmed": True})
        self.assertEqual((reply.status_code, reply.json()["on"]), (200, True))
        self.assertTrue(state.load_settings()["secure_screen_view"])

    def test_a_phone_can_turn_it_off_even_while_paused(self):
        self.turn_on()
        with mock.patch.object(state, "paused", return_value=True):
            reply = self.client.post(self.SETTING, json={"on": False}, headers=self.PHONE)
        self.assertEqual(reply.status_code, 200)
        self.assertFalse(state.load_settings()["secure_screen_view"])

    def test_the_value_must_be_a_real_boolean(self):
        self.desktop()
        for bad in ({"on": "yes", "confirmed": True}, {"on": 1, "confirmed": True}, {}, []):
            self.assertEqual(self.client.post(self.SETTING, json=bad).status_code, 400, bad)


class UnlockSetup(Routes):
    """Install / repair the unlock helper from the app (2026-12-09: the Windows task was lost and Unlock PC silently did nothing)."""
    URL = "/api/v1/settings/unlock-setup"

    def test_a_phone_cannot_start_an_administrator_install(self):
        self.assertEqual(self.client.post(self.URL, json={"confirmed": True}, headers=self.PHONE).status_code, 403)

    def test_it_needs_a_confirmation_and_this_pc(self):
        self.desktop(this_pc=True)
        with mock.patch("jarvis_core.unlock.launch_setup", return_value={"ok": True, "detail": "x"}) as launched:
            self.assertEqual(self.client.post(self.URL, json={}).status_code, 400)
            launched.assert_not_called()
            reply = self.client.post(self.URL, json={"confirmed": True})
        self.assertEqual(reply.status_code, 200)
        launched.assert_called_once()

    def test_a_failed_launch_is_reported(self):
        self.desktop(this_pc=True)
        with mock.patch("jarvis_core.unlock.launch_setup", return_value={"ok": False, "detail": "no script"}):
            reply = self.client.post(self.URL, json={"confirmed": True})
        self.assertEqual(reply.status_code, 500)
        self.assertEqual(reply.json()["detail"], "no script")

    def test_the_status_route_reports_the_helper(self):
        self.desktop(this_pc=True)
        with mock.patch("jarvis_core.unlock.helper_state", return_value="missing"):
            self.assertEqual(self.client.get(self.SETTING).json()["helper"], "missing")


class HelperState(unittest.TestCase):
    def run_with(self, returncode, stdout="", error=None, stderr=""):
        from jarvis_core import unlock

        unlock._helper["at"] = -1e9
        patch = mock.patch("subprocess.run", side_effect=error) if error else mock.patch(
            "subprocess.run", return_value=mock.Mock(returncode=returncode, stdout=stdout, stderr=stderr))
        with patch:
            return unlock.helper_state()

    def test_missing_stopped_running(self):
        self.assertEqual(self.run_with(1), "missing")
        self.assertEqual(self.run_with(0, "TaskName: x\nStatus: Ready"), "stopped")
        self.assertEqual(self.run_with(0, "TaskName: x\nStatus: Running"), "running")

    def test_access_denied_for_a_standard_user_means_the_system_task_exists(self):
        self.assertEqual(self.run_with(1, stderr="ERROR: Access is denied."), "running")
        self.assertEqual(self.run_with(1, stderr="ERROR: The system cannot find the file specified."), "missing")

    def test_an_unreadable_task_list_counts_as_missing_never_as_running(self):
        self.assertEqual(self.run_with(0, error=OSError("no schtasks")), "missing")

    def test_the_answer_is_cached_so_the_snapshot_does_not_spawn_a_process_every_poll(self):
        from jarvis_core import unlock

        unlock._helper["at"] = -1e9
        with mock.patch("subprocess.run", return_value=mock.Mock(returncode=0, stdout="Status: Running")) as run:
            unlock.helper_state(); unlock.helper_state(); unlock.helper_state()
        self.assertEqual(run.call_count, 1)

    def test_ready_needs_the_files_and_the_task(self):
        from jarvis_core import unlock

        with mock.patch.object(unlock, "available", return_value=True), mock.patch.object(unlock, "helper_state", return_value="missing"):
            self.assertFalse(unlock.ready())
        with mock.patch.object(unlock, "available", return_value=True), mock.patch.object(unlock, "helper_state", return_value="stopped"):
            self.assertTrue(unlock.ready())

    @unittest.skipUnless((Path(__file__).resolve().parents[1] / "scripts" / "setup-unlock.ps1").is_file(),
                         "the unlock setup script stays out of the public repository")
    def test_setup_uses_update_only_when_a_pin_is_already_saved(self):
        from jarvis_core import unlock

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(unlock, "HOME", Path(folder)), \
                mock.patch("subprocess.Popen") as popen:
            self.assertTrue(unlock.launch_setup()["ok"])
            self.assertNotIn("-Update", popen.call_args.args[0])
            (Path(folder) / "pin.dat").write_text("x")
            unlock.launch_setup()
            self.assertIn("-Update", popen.call_args.args[0])


class NeverPublic(unittest.TestCase):
    def test_the_helper_and_probe_stay_out_of_the_public_repo_and_the_installer(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        import export_public_repo
        import stage_payload

        self.assertIn("unlock_agent.py", export_public_repo.PRIVATE)
        self.assertIn("unlock_agent.py", stage_payload.FORBIDDEN)
        self.assertNotIn("unlock_agent.py", stage_payload.selected(stage_payload.tracked()))


if __name__ == "__main__":
    unittest.main()


class PhoneViewWiring(IsolatedState):
    """The phone page's 'View lock screen' button: what the server tells it, and that the page asks only the one route."""

    def test_status_is_two_booleans_and_follows_the_setting(self):
        self.assertEqual(set(secure_screen.status()), {"on", "installed", "control", "helper"})
        self.assertFalse(secure_screen.status()["on"])
        state.save_settings({"secure_screen_view": True})
        self.assertTrue(secure_screen.status()["on"])

    def test_the_live_snapshot_carries_it(self):
        from jarvis_server import live

        self.assertEqual(set(live.snapshot()["secure_screen"]), {"on", "installed", "control", "helper"})
        with mock.patch.object(secure_screen, "status", side_effect=RuntimeError("boom")):
            self.assertEqual(live.snapshot()["secure_screen"], {"on": False, "installed": False, "control": False})  # never breaks the snapshot

    def test_the_page_wires_the_viewer_and_the_behaviour_is_tested_for_real(self):
        """The loop's behaviour (double tap, Hide mid-request, 429, 403, 5xx, non-image, hidden page, hung request) is tested by
        running the page's own code in desktop/src/lockView.test.ts. Here: only that the page offers it under the right conditions
        and asks nothing but the one route."""
        page = (Path(__file__).resolve().parents[1] / "voice_call.html").read_text(encoding="utf-8")
        self.assertIn("lockViewOffered = Boolean(live.locked && signedIn && secure.on && secure.installed)", page)
        self.assertEqual(page.count("api/v1/screen/secure"), 1)
        self.assertTrue((Path(__file__).resolve().parents[1] / "desktop" / "src" / "lockView.test.ts").is_file())
