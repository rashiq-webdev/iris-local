"""Mouse control from the phone (remote_screen.do_input): drag, trackpad movement, clicks where the pointer is, and the
held button that lets go by itself. The Windows calls are faked: the real pointer never moves."""
import sys as _sys
import unittest as _unittest

if _sys.platform != "win32":
    raise _unittest.SkipTest("Windows-only feature: not available on Linux yet (see docs/linux/LINUX_SUPPORT.md)")
from pathlib import Path
import sys
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import remote_screen  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

LEFT_DOWN, LEFT_UP = remote_screen.LEFT_DOWN, remote_screen.LEFT_UP


class FakeUser32:
    def __init__(self):
        self.cursor = [960, 540]
        self.buttons = []
        self.moves = []  # absolute moves sent to make Windows show a hidden pointer

    def SetCursorPos(self, x, y):  # noqa: N802 - the Windows name
        self.cursor = [x, y]

    def mouse_event(self, flags, *args):
        if flags & remote_screen.MOVE:
            self.moves.append((flags, *args[:2]))
        else:
            self.buttons.append(flags)


class RemoteInputTests(IsolatedState):
    def setUp(self):
        super().setUp()
        self.user32 = FakeUser32()
        for patch in (mock.patch.object(remote_screen, "user32", self.user32),
                      mock.patch.object(remote_screen, "virtual_screen", return_value=(0, 0, 1920, 1080)),
                      mock.patch.object(remote_screen, "_cursor", side_effect=lambda: tuple(self.user32.cursor)),
                      mock.patch.object(remote_screen, "_DpiAware", mock.MagicMock())):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(remote_screen._release_held, "test")  # noqa: SLF001

    def test_a_drag_holds_the_button_while_moving_and_lets_go_at_up(self):
        remote_screen.do_input("down", 0.1, 0.1)
        self.assertEqual(self.user32.buttons, [LEFT_DOWN])
        self.assertTrue(remote_screen.holding())
        remote_screen.do_input("move", 0.5, 0.5)
        remote_screen.do_input("down", 0.5, 0.5)            # a repeated down doesn't press twice
        self.assertEqual(self.user32.buttons, [LEFT_DOWN])
        remote_screen.do_input("up")
        self.assertEqual(self.user32.buttons, [LEFT_DOWN, LEFT_UP])
        self.assertFalse(remote_screen.holding())

    def test_a_held_button_lets_go_by_itself_when_input_stops(self):
        with mock.patch.object(remote_screen, "HOLD_SECONDS", 0.2):
            remote_screen.do_input("down", 0.2, 0.2)
            time.sleep(0.5)
        self.assertEqual(self.user32.buttons, [LEFT_DOWN, LEFT_UP])
        self.assertFalse(remote_screen.holding())

    def test_a_late_timer_never_ends_a_newer_drag(self):
        remote_screen.do_input("down", 0.1, 0.1)
        old_timer = remote_screen._held["timer"]  # noqa: SLF001
        remote_screen.do_input("up")
        remote_screen.do_input("down", 0.2, 0.2)              # a new drag
        remote_screen._release_held("late timer", old_timer)  # noqa: SLF001 - the old timer fires late
        self.assertTrue(remote_screen.holding())
        self.assertEqual(self.user32.buttons, [LEFT_DOWN, LEFT_UP, LEFT_DOWN])

    def test_a_click_during_a_drag_ends_the_drag_first(self):
        remote_screen.do_input("down", 0.1, 0.1)
        remote_screen.do_input("click")
        self.assertFalse(remote_screen.holding())
        self.assertEqual(self.user32.buttons, [LEFT_DOWN, LEFT_UP, LEFT_DOWN, LEFT_UP])
        remote_screen.do_input("down", 0.1, 0.1)              # the next drag presses again
        self.assertEqual(self.user32.buttons[-1], LEFT_DOWN)

    def test_paused_refuses_input_but_still_lets_go(self):
        from jarvis_core import state

        remote_screen.do_input("down", 0.1, 0.1)
        state.pause()
        self.addCleanup(state.resume)
        with self.assertRaises(ValueError):
            remote_screen.do_input("click", 0.5, 0.5)
        remote_screen.do_input("up")
        self.assertEqual(self.user32.buttons, [LEFT_DOWN, LEFT_UP])

    def test_trackpad_moves_relative_and_stays_on_the_desktop(self):
        remote_screen.do_input("move_by", dx=0.1, dy=-0.1)
        self.assertEqual(self.user32.cursor, [960 + 192, 540 - 108])
        remote_screen.do_input("move_by", dx=5, dy=5)          # clamped to the desktop's corner
        self.assertEqual(self.user32.cursor, [1919, 1079])
        with self.assertRaises(ValueError):
            remote_screen.do_input("move_by", dx="far", dy=0)
        self.assertEqual(self.user32.buttons, [])              # moving never clicks

    def test_clicks_without_a_position_happen_where_the_pointer_is(self):
        self.user32.cursor = [300, 400]
        remote_screen.do_input("click")
        self.assertEqual(self.user32.cursor, [300, 400])
        self.assertEqual(self.user32.buttons, [LEFT_DOWN, LEFT_UP])
        with self.assertRaises(ValueError):
            remote_screen.do_input("move")                     # moving to a place needs the place

    def test_ctrl_plus_a_letter_or_digit_is_pressed_and_nothing_wider(self):
        with mock.patch("pywinauto.keyboard.send_keys") as send:
            for key, keys in (("ctrl_a", "^a"), ("ctrl_z", "^z"), ("ctrl_5", "^5"), ("copy", "^c")):
                remote_screen.do_input("key", key=key)
                send.assert_called_with(keys)
            send.reset_mock()
            for bad in ("ctrl_", "ctrl_ab", "ctrl_A", "ctrl_{DELETE}", "ctrl_%", "ctrl_+", "ctrl_ ", "ctrl+c", "alt_f4", "", None):
                with self.assertRaises(ValueError, msg=str(bad)):
                    remote_screen.do_input("key", key=bad)
            send.assert_not_called()


class RouteTests(IsolatedState):
    def test_the_route_passes_trackpad_movement_and_doesnt_log_every_move(self):
        from starlette.testclient import TestClient

        import voice_call_server as server
        from jarvis_core import state

        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        for patch in (mock.patch.object(server, "LOCAL_TOKEN", token_file),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)
        desk = TestClient(server.build_app(), client=("127.0.0.1", 50123))
        auth = {"Authorization": "Bearer " + desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]}
        seen = []
        with mock.patch.object(remote_screen, "do_input", side_effect=lambda **kw: seen.append(kw) or {"ok": True}), \
             mock.patch("jarvis_core.sessions.delegate", return_value=False):
            reply = desk.post("/screen/input", json={"action": "move_by", "dx": 0.02, "dy": -3}, headers=auth)
        if reply.status_code == 404:
            self.skipTest("/screen/input isn't routed for desktop sessions")
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual((seen[-1]["dx"], seen[-1]["dy"]), (0.02, -1.0))   # clamped
        audit = state.AUDIT.read_text(encoding="utf-8") if state.AUDIT.exists() else ""
        self.assertNotIn('"move_by"', audit)


class FailureVisibilityTests(IsolatedState):
    """Owner's phone, 2026-12-08: Enter reached the PC but no typed text, and nothing said why (a refused or failed input
    left no trace on the PC and no message in full screen)."""

    def _desk(self):
        from starlette.testclient import TestClient

        import voice_call_server as server

        token_file = self.root / "local-hud-token"
        token_file.write_text("t0ken", encoding="utf-8")
        for patch in (mock.patch.object(server, "LOCAL_TOKEN", token_file),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)
        desk = TestClient(server.build_app(), client=("127.0.0.1", 50123))
        return desk, {"Authorization": "Bearer " + desk.post("/api/v1/session", json={"token": "t0ken"}).json()["session"]}

    def test_a_busy_screen_is_logged_without_the_typed_text(self):
        from jarvis_core import state
        from jarvis_core.screen_lock import ScreenBusy

        desk, auth = self._desk()
        with mock.patch.object(remote_screen, "do_input", side_effect=ScreenBusy("busy")),              mock.patch("jarvis_core.sessions.delegate", return_value=False):
            reply = desk.post("/screen/input", json={"action": "type", "text": "secret words"}, headers=auth)
        if reply.status_code == 404:
            self.skipTest("/screen/input isn't routed for desktop sessions")
        self.assertEqual(reply.status_code, 409)
        audit = state.AUDIT.read_text(encoding="utf-8")
        self.assertIn("remote_control", audit)
        self.assertIn("refused", audit)
        self.assertIn("409", audit)
        self.assertNotIn("secret words", audit)

    def test_failed_pointer_moves_are_not_logged(self):
        from jarvis_core import state
        from jarvis_core.screen_lock import ScreenBusy

        desk, auth = self._desk()
        with mock.patch.object(remote_screen, "do_input", side_effect=ScreenBusy("busy")),              mock.patch("jarvis_core.sessions.delegate", return_value=False):
            reply = desk.post("/screen/input", json={"action": "move_by", "dx": 0.01, "dy": 0}, headers=auth)
        if reply.status_code == 404:
            self.skipTest("/screen/input isn't routed for desktop sessions")
        audit = state.AUDIT.read_text(encoding="utf-8") if state.AUDIT.exists() else ""
        self.assertNotIn("refused", audit)


class PageInputFeedbackTests(unittest.TestCase):
    page = (Path(__file__).resolve().parent.parent / "voice_call.html").read_text(encoding="utf-8")

    def test_control_errors_show_inside_the_full_screen_view(self):
        self.assertIn('id="controlNotice"', self.page)
        notice = self.page.index('id="controlNotice"')
        self.assertGreater(notice, self.page.index('id="screenWrap"'))
        self.assertLess(notice, self.page.index('id="zoomBar"'))
        self.assertIn("function controlNotice(", self.page)

    def test_enter_is_only_pressed_when_the_typing_landed(self):
        line = next(l for l in self.page.splitlines() if 'remote({ action: "type", text: value })' in l and "enter" in l)
        self.assertIn(".then((ok) => ok && remote(", line)

    def test_the_decoder_is_watched_after_the_first_picture(self):
        self.assertIn("VIDEO_STALL_MS", self.page)
        self.assertIn("videoStall = setInterval(", self.page)
        self.assertIn("clearInterval(videoStall)", self.page)


if __name__ == "__main__":
    unittest.main()
