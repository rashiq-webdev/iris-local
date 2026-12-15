"""Unlocking from the phone right after Privacy Mode locked the PC: never type the PIN before the PIN box is there
(2026-12-01: the PIN went into an undrawn sign-in screen, counted as wrong, and three taps locked unlocking out)."""
import sys as _sys
import unittest as _unittest

if _sys.platform != "win32":
    raise _unittest.SkipTest("Windows-only feature: not available on Linux yet (see docs/linux/LINUX_SUPPORT.md)")
import importlib.util
import time as real_time
import types
import unittest
from pathlib import Path
from unittest import mock


@unittest.skipUnless(importlib.util.find_spec("unlock_agent"), "the unlock helper is in the owner's private build only")
class PinBoxTests(unittest.TestCase):
    def setUp(self):
        import unlock_agent

        self.agent = unlock_agent
        self.now = [1000.0]
        clock = types.SimpleNamespace(monotonic=lambda: self.now[0], time=real_time.time,
                                      sleep=lambda s: self.now.__setitem__(0, self.now[0] + s))
        self.enterContext(mock.patch.object(unlock_agent, "time", clock))
        self.enterContext(mock.patch.object(unlock_agent, "_follow_input_desktop", return_value=True))
        self.enterContext(mock.patch.object(unlock_agent, "log"))
        self.enterContext(mock.patch.object(unlock_agent, "pin_file_for", return_value=Path(__file__)))
        self.unprotect = self.enterContext(mock.patch.object(unlock_agent, "unprotect", return_value=b"2468"))
        self.typed = self.enterContext(mock.patch.object(unlock_agent, "_type_char"))
        self.pressed = self.enterContext(mock.patch.object(unlock_agent, "_press"))
        self.desktop = self.enterContext(mock.patch.object(unlock_agent, "input_desktop_name", return_value="winlogon"))
        self.locked = self.enterContext(mock.patch.object(unlock_agent, "screen_locked", return_value=True))

    def test_an_undrawn_sign_in_screen_gets_no_pin_and_is_not_a_wrong_pin(self):
        with mock.patch.object(self.agent, "_state", return_value=("winlogon", "")), \
                mock.patch.object(self.agent, "_focus_pin_box") as focus:
            result = self.agent.type_pin()
        self.assertFalse(result["ok"])
        self.assertFalse(result.get("typed"))  # the request loop only counts typed attempts
        self.assertIn("wasn't ready", result["detail"])
        self.typed.assert_not_called()
        self.unprotect.assert_not_called()  # the PIN isn't even decrypted
        focus.assert_not_called()

    def test_the_pin_goes_in_once_the_box_is_there_after_clearing_it(self):
        states = iter([("winlogon", "")] * 5)
        order = []
        self.pressed.side_effect = lambda vk: order.append(("press", vk))
        self.typed.side_effect = lambda c: order.append(("type", c))

        def unlocked_after_typing(*_):
            return not any(kind == "type" for kind, _ in order)

        self.locked.side_effect = unlocked_after_typing
        with mock.patch.object(self.agent, "_state", side_effect=lambda: next(states, ("winlogon", "logonui.exe"))), \
                mock.patch.object(self.agent, "_focus_pin_box", return_value=True):
            result = self.agent.type_pin()
        self.assertEqual(result, {"ok": True, "typed": True, "detail": "unlocked"})
        first_type = next(i for i, (kind, _) in enumerate(order) if kind == "type")
        self.assertIn(("press", 0x08), order[:first_type])  # cleared before typing
        self.assertEqual([c for kind, c in order if kind == "type"], list("2468"))

    def test_a_box_automation_cant_see_still_gets_the_pin_once_logonui_settles(self):
        # The plain unlock never used automation to find the box; it must keep working if the box is hidden from it.
        self.locked.side_effect = [True] + [False] * 20
        self.desktop.return_value = "default"
        with mock.patch.object(self.agent, "_state", return_value=("winlogon", "logonui.exe")), \
                mock.patch.object(self.agent, "_focus_pin_box", return_value=False):
            started = self.now[0]
            result = self.agent.type_pin()
        self.assertTrue(result["ok"])
        self.assertEqual([c.args[0] for c in self.typed.call_args_list], list("2468"))
        self.assertNotIn(mock.call(0x0D), self.pressed.call_args_list)  # no stray Enter
        self.assertLess(self.now[0] - started, self.agent.LOGONUI_SETTLE + 6)

    def test_the_wait_fits_inside_the_unlock_request_timeout(self):
        from jarvis_core import unlock

        self.assertLess(self.agent.PIN_BOX_WAIT + 20, unlock.request_unlock.__defaults__[0])


if __name__ == "__main__":
    unittest.main()
