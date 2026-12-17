import sys
import types
import unittest
from unittest import mock

from jarvis_core import desktop_platform as desktop
from jarvis_core import state
from jarvis_core.desktop_platform import NotAvailableHere

GROUPS = {
    "capture": ("grab", "virtual_screen"),
    "elements": ("list_windows", "elements"),
    "input": ("pointer", "type_text", "hotkey"),
    "clipboard": ("read", "write"),
    "system": ("press_media", "lock", "power", "cancel_power"),
}


def call(group, name):
    method = getattr(group, name)
    args = {"pointer": ("click",), "type_text": ("w", "t"), "hotkey": ("w", "k"), "write": ("t",),
            "press_media": ("mute",), "power": ("shutdown",)}.get(name, ())
    return method(*args)


class FlagsAndSelector(unittest.TestCase):
    def test_flags_default_off(self):
        for flag in ("linux_capture", "linux_input", "linux_a11y"):
            self.assertIs(state.DEFAULTS[flag], False)

    def test_selects_by_platform_name(self):
        self.assertEqual(desktop.get_platform("win32").name, "windows")
        self.assertEqual(desktop.get_platform("linux", flags={}).name, "linux")
        self.assertEqual(desktop.get_platform("darwin").name, "unsupported")

    def test_default_is_current_platform(self):
        expected = "windows" if sys.platform == "win32" else "linux" if sys.platform.startswith("linux") else "unsupported"
        self.assertEqual(desktop.get_platform().name, expected)

    def test_linux_reads_saved_flags(self):
        with mock.patch.object(state, "load_settings", return_value={"linux_capture": True}):
            platform = desktop.get_platform("linux", env={})
        with self.assertRaises(NotAvailableHere) as caught:
            platform.capture.grab()
        self.assertIn("No display", str(caught.exception))

    def test_linux_unreadable_settings_stay_off(self):
        with mock.patch.object(state, "load_settings", side_effect=OSError("boom")):
            platform = desktop.get_platform("linux", env={})
        with self.assertRaises(NotAvailableHere) as caught:
            platform.capture.grab()
        self.assertIn("turned off", str(caught.exception))


class FailClosed(unittest.TestCase):
    def check(self, platform, skip=()):
        for group, names in GROUPS.items():
            if group in skip:
                continue
            for name in names:
                with self.subTest(group=group, name=name):
                    with self.assertRaises(NotAvailableHere):
                        call(getattr(platform, group), name)

    def test_linux_flags_off(self):
        self.check(desktop.get_platform("linux", flags={}))

    def test_linux_flags_on_still_closed(self):
        from jarvis_core.desktop_platform import atspi_dbus
        # linux_a11y has a real backend (tests/test_linux_atspi.py); with no accessibility bus it still fails closed.
        with mock.patch.object(atspi_dbus, "open_source", side_effect=NotAvailableHere("no bus")):
            self.check(desktop.get_platform("linux", flags={"linux_capture": True, "linux_input": True, "linux_a11y": True},
                                            env={}), skip=("clipboard", "system"))

    def test_message_names_flag(self):
        platform = desktop.get_platform("linux", flags={})
        for group, name, flag in (("elements", "elements", "linux_a11y"), ("input", "hotkey", "linux_input"),
                                  ("clipboard", "read", "linux_input"), ("capture", "grab", "linux_capture")):
            with self.assertRaises(NotAvailableHere) as caught:
                call(getattr(platform, group), name)
            self.assertIn(flag, str(caught.exception))

    def test_unsupported(self):
        self.check(desktop.get_platform("darwin"))

    def test_error_is_oserror(self):
        self.assertTrue(issubclass(NotAvailableHere, OSError))


class WindowsAdapterWraps(unittest.TestCase):
    """Fake the wrapped modules: the adapter must pass arguments through and return results untouched."""

    def fakes(self, **modules):
        return mock.patch.dict(sys.modules, modules)

    def test_capture(self):
        import jarvis_core
        misc = types.SimpleNamespace(grab_screen=mock.Mock(return_value="IMG"))
        screen = types.SimpleNamespace(virtual_screen=mock.Mock(return_value=(0, 0, 10, 10)))
        platform = desktop.get_platform("win32")
        with mock.patch.multiple(jarvis_core, create=True, tools_misc=misc, remote_screen=screen):
            self.assertEqual(platform.capture.grab(), "IMG")
            self.assertEqual(platform.capture.virtual_screen(), (0, 0, 10, 10))

    def test_other_groups(self):
        fake_desktop = types.SimpleNamespace(
            list_windows=mock.Mock(return_value=["w"]), screen_elements=mock.Mock(return_value=["e"]),
            type_text=mock.Mock(return_value="typed"), hotkey=mock.Mock(return_value="hk"))
        fake_screen = types.SimpleNamespace(do_input=mock.Mock(return_value={"ok": True}))
        fake_clip = types.SimpleNamespace(read_pc=mock.Mock(return_value={"text": "a"}), write_pc=mock.Mock(return_value="w"))
        fake_system = types.SimpleNamespace(
            press_media=mock.Mock(return_value="m"), lock_computer=mock.Mock(return_value="l"),
            power=mock.Mock(return_value="p"), cancel_shutdown=mock.Mock(return_value="c"))
        import jarvis_core
        names = {"tools_desktop": fake_desktop, "remote_screen": fake_screen, "connect_clipboard": fake_clip,
                 "tools_system": fake_system}
        platform = desktop.get_platform("win32")
        with mock.patch.multiple(jarvis_core, create=True, **names):
            self.assertEqual(platform.elements.list_windows("x"), ["w"])
            fake_desktop.list_windows.assert_called_with("x")
            self.assertEqual(platform.elements.elements("w", "c"), ["e"])
            fake_desktop.screen_elements.assert_called_with("w", "c")
            self.assertEqual(platform.input.type_text("w", "t", True), "typed")
            fake_desktop.type_text.assert_called_with("w", "t", True)
            self.assertEqual(platform.input.hotkey("w", "k"), "hk")
            self.assertEqual(platform.input.pointer("click", 1, 2, amount=3), {"ok": True})
            fake_screen.do_input.assert_called_with("click", x=1, y=2, amount=3)
            self.assertEqual(platform.clipboard.read(), {"text": "a"})
            platform.clipboard.write("hi")
            fake_clip.write_pc.assert_called_with("hi")
            self.assertEqual(platform.system.press_media("mute", 2), "m")
            fake_system.press_media.assert_called_with("mute", 2)
            self.assertEqual(platform.system.lock(), "l")
            self.assertEqual(platform.system.power("restart", 5), "p")
            fake_system.power.assert_called_with("restart", 5)
            self.assertEqual(platform.system.cancel_power(), "c")


class CallSite(unittest.TestCase):
    def test_capture_png_goes_through_layer(self):
        try:
            from PIL import Image
            from jarvis_core import tools_misc
        except ImportError as error:
            self.skipTest(f"not importable here: {error}")
        fake = types.SimpleNamespace(capture=types.SimpleNamespace(grab=lambda: Image.new("RGB", (4, 4))))
        with mock.patch.object(tools_misc, "_remote_capture", return_value=None), \
                mock.patch("jarvis_core.desktop_platform.get_platform", return_value=fake):
            self.assertTrue(tools_misc.capture_png(100))

    def test_capture_png_windows_uses_grab_screen(self):
        if sys.platform != "win32":
            self.skipTest("Windows adapter only")
        try:
            from PIL import Image
            from jarvis_core import tools_misc
        except ImportError as error:
            self.skipTest(f"not importable here: {error}")
        with mock.patch.object(tools_misc, "_remote_capture", return_value=None), \
                mock.patch.object(tools_misc, "grab_screen", return_value=Image.new("RGB", (4, 4))) as grab:
            tools_misc.capture_png(100)
        grab.assert_called_once()


if __name__ == "__main__":
    unittest.main()
