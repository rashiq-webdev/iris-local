"""Typing that has started stops: Stop / Esc twice / touching the keyboard, a pause, another window coming to the
front, or the focus moving to a password box. What was not typed stays untyped and Enter is never pressed.

The real unicode_type and the real tools run here; only the Windows calls (SendInput, focus, UI Automation) are fakes,
so nothing is typed on the PC. This is unit-test evidence, not a check with real windows."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

if sys.platform != "win32":
    raise unittest.SkipTest("Windows typing")

from jarvis_core import act_modes, remote_screen, router, state, tools_desktop as td  # noqa: E402
from jarvis_core.input_watch import Arbiter  # noqa: E402

WINDOW, OTHER, POPUP = 5, 6, 7


class Screen(unittest.TestCase):
    """A fake keyboard: `sent` is what reached Windows; `at(n, action)` runs something after n characters."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.sent, self.actions, self.enter = [], {}, []
        self.front, self.password, self.paused = WINDOW, False, False
        self.token = state.CancelToken("dashboard")
        state.bind_request(self.token)
        self.addCleanup(state.bind_request, None)
        self.audit = mock.Mock()
        user32 = mock.Mock()
        user32.GetForegroundWindow.side_effect = lambda: self.front
        user32.IsWindow.return_value = True
        dll = mock.Mock()
        dll.SendInput.side_effect = self.send
        for patch in (mock.patch.object(state, "ROOT", Path(folder.name)),
                      mock.patch.object(state, "paused", lambda: self.paused),
                      mock.patch.object(state, "audit", self.audit),
                      mock.patch.object(td, "user32", user32),
                      mock.patch.object(td.ctypes, "WinDLL", return_value=dll),
                      mock.patch.object(td.time, "sleep", self.sleep),
                      mock.patch.object(td, "find_window", return_value=WINDOW),
                      mock.patch.object(td, "_guard", return_value="app.exe"),
                      mock.patch.object(td, "_focus", return_value=True),
                      mock.patch.object(td, "_title", return_value="Window"),
                      mock.patch.object(td, "_pid", lambda hwnd: {WINDOW: 1, POPUP: 1}.get(hwnd, 2)),
                      mock.patch.object(td, "_focused_is_password", lambda: self.password),
                      mock.patch("pywinauto.keyboard.send_keys", side_effect=lambda keys, **_: self.enter.append(keys))):
            patch.start()
            self.addCleanup(patch.stop)
        mode = act_modes.scope("drive")
        mode.__enter__()
        self.addCleanup(mode.__exit__, None, None, None)

    def send(self, count, events, size):
        self.sent.append(events[0].u.ki.wVk or events[0].u.ki.wScan)
        self.run_actions()
        return count

    def sleep(self, seconds):
        if seconds == 0.1:  # the pause between the last character and Enter
            self.actions.pop("before enter", lambda: None)()

    def run_actions(self):
        self.actions.pop(len(self.sent), lambda: None)()

    def at(self, when, **changes):
        self.actions[when] = lambda: [setattr(self, name, value) for name, value in changes.items()]

    @property
    def typed(self):
        return "".join("\n" if code == 0x0D else chr(code) for code in self.sent)

    def stopped(self, result, count):
        self.assertFalse(result["ok"])
        self.assertEqual(result["typed_characters"], count)
        self.assertFalse(result["pressed_enter"])
        self.assertEqual(self.enter, [])


class TypeTextTests(Screen):
    def test_undisturbed_typing_is_complete_and_presses_enter(self):
        result = td.type_text("app", "hello\tworld\nbye", submit=True)
        self.assertTrue(result["ok"])
        self.assertEqual(self.typed, "hello\tworld\nbye")
        self.assertEqual(self.enter, ["{ENTER}"])

    def test_stop_ends_the_typing_and_enter_is_not_pressed(self):
        self.actions[4] = self.token.cancel
        result = td.type_text("app", "a long message", submit=True)
        self.assertEqual(self.typed, "a lo")
        self.stopped(result, 4)
        self.assertIn("4 of 14", result["error"])

    def test_the_users_own_key_press_ends_the_typing(self):
        """The input guard's decision (a real key while Iris types) reaches the typing, through screen_lock.acting()."""
        from jarvis_core import screen_lock

        arbiter = Arbiter(lambda reason: self.token.cancel(), lambda: True, screen_lock.acting)
        self.actions[2] = lambda: arbiter.key(0x41, injected=True)  # Iris's own key: ignored
        self.actions[5] = lambda: arbiter.key(0x41)
        self.stopped(td.type_text("app", "typing over someone"), 5)

    def test_emergency_stop_ends_the_typing(self):
        self.at(3, paused=True)
        self.stopped(td.type_text("app", "abcdef", submit=True), 3)

    def test_another_window_in_front_gets_nothing(self):
        self.at(3, front=OTHER)
        result = td.type_text("app", "abcdef", submit=True)
        self.assertEqual(self.typed, "abc")
        self.stopped(result, 3)
        self.assertIn("another window", result["error"])

    def test_focus_lost_before_the_first_character(self):
        self.front = OTHER
        self.stopped(td.type_text("app", "abc"), 0)
        self.assertEqual(self.sent, [])

    def test_tab_or_enter_into_a_password_box_stops_there(self):
        for separator in "\t\n":
            with self.subTest(separator=separator):
                self.sent.clear()
                self.password = False
                self.at(3, password=True)
                result = td.type_text("app", f"me{separator}hunter2")
                self.assertEqual(self.typed, f"me{separator}")
                self.stopped(result, 3)
                self.assertIn("password", result["error"])

    def test_stop_or_new_window_between_the_text_and_enter(self):
        for change in ({"front": OTHER}, {"paused": True}, {"password": True}):
            with self.subTest(change=change):
                self.front, self.paused, self.password = WINDOW, False, False
                self.at("before enter", **change)
                result = td.type_text("app", "abc", submit=True)
                self.stopped(result, 3)
                self.assertIn("Enter", result["error"])

    def test_neither_the_result_nor_the_log_repeats_the_text(self):
        self.at(6, front=OTHER)
        result = td.type_text("app", "secret plan", submit=True)
        self.assertNotIn("secret", json.dumps(result) + repr(self.audit.call_args_list))
        self.audit.assert_called_once()


class ScreenActTests(Screen):
    def act(self, after_click=lambda: None, **options):
        box = mock.Mock(left=0, right=10, top=0, bottom=10)
        element = mock.Mock()
        element.rectangle.return_value = box
        seen = {"hwnd": WINDOW, "elements": [element], "rows": [{"n": 1, "type": "Edit", "name": "Search"}]}
        with mock.patch.dict(td._SEEN, seen), mock.patch.object(td, "_label", return_value=("Edit", "Search")), \
                mock.patch.object(td, "_is_password", return_value=False), \
                mock.patch.object(remote_screen, "virtual_screen", return_value=(0, 0, 100, 100)), \
                mock.patch.object(remote_screen, "do_input", side_effect=lambda *a: after_click()):
            return td.screen_act(1, action="type", submit=True, **options)

    def test_undisturbed(self):
        self.assertTrue(self.act(text="abc")["ok"])
        self.assertEqual((self.typed, self.enter), ("abc", ["{ENTER}"]))

    def test_stop_ends_the_typing(self):
        self.actions[2] = self.token.cancel
        self.stopped(self.act(text="abcdef"), 2)

    def test_the_click_opened_the_apps_own_popup(self):
        result = self.act(lambda: setattr(self, "front", POPUP), text="abc")
        self.assertTrue(result["ok"])
        self.assertEqual(self.typed, "abc")

    def test_the_click_brought_another_app_to_the_front(self):
        self.stopped(self.act(lambda: setattr(self, "front", OTHER), text="abc"), 0)

    def test_the_click_landed_in_a_password_box(self):
        with self.assertRaises(PermissionError):
            self.act(lambda: setattr(self, "password", True), text="abc")
        self.assertEqual(self.sent, [])


class OtherCallersTests(Screen):
    """The phone's keyboard and the Claude tab type through the same function, for no request of their own."""

    def test_a_stopped_request_does_not_block_the_phones_typing(self):
        self.token.cancel()  # left bound to this (reused) thread
        self.at(1, front=OTHER, password=True)
        self.assertEqual(remote_screen.do_input("type", text="a\tb"), {"ok": True})
        self.assertEqual(self.typed, "a\tb")

    def test_an_emergency_stop_ends_it(self):
        self.at(2, paused=True)
        with self.assertRaises(td.TypingStopped) as caught:
            td.unicode_type("abcdef")
        self.assertEqual((caught.exception.typed, self.typed), (2, "ab"))

    def test_the_guard_does_not_outlive_the_tool(self):
        self.actions[2] = self.token.cancel
        td.type_text("app", "abcdef")
        self.sent.clear()
        td.unicode_type("xyz")
        self.assertEqual(self.typed, "xyz")


class RouterTests(Screen):
    def test_an_interrupted_instant_command_is_explained_not_retyped_by_the_model(self):
        self.at(3, front=OTHER)
        tool = next(tool for tool in td.TOOLS if tool.name == "type_text")
        with mock.patch.object(state, "load_settings", return_value={**state.DEFAULTS, "grants": ["desktop_input"]}), \
                mock.patch.object(router, "_front_window", return_value=str(WINDOW)), \
                mock.patch.object(td, "_process_name", return_value="app.exe"):
            handled = router.handle('type "hello there"', "dashboard", tools=[tool], confirmer=lambda s: True,
                                    cancel=self.token, mode="assistant")
        self.assertIsNotNone(handled)  # None would hand "type hello there" to the model, which types it again
        reply, trace = handled
        self.assertIn("Stopped typing after 3 of 11 characters", reply)
        self.assertNotIn("{", reply)
        self.assertFalse(trace[0]["success"])


if __name__ == "__main__":
    unittest.main()
