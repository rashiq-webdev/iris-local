"""Password boxes are never listed, read or acted on, and a control that changed is not clicked."""
import sys
import unittest
from unittest import mock

if sys.platform != "win32":
    raise unittest.SkipTest("Windows UI Automation")

from jarvis_core import tools_desktop as td  # noqa: E402


class Fake:
    def __init__(self, kind="Button", name="Search", password=False, box=(0, 0, 50, 20)):
        self.element_info = mock.Mock(control_type=kind, name=name)
        self.element_info.name = name
        self.element_info.element = mock.Mock(CurrentIsPassword=password)
        self._box = box

    def rectangle(self):
        left, top, right, bottom = self._box
        return mock.Mock(left=left, top=top, right=right, bottom=bottom, width=lambda: right - left,
                         height=lambda: bottom - top)


class PasswordTests(unittest.TestCase):
    def _type(self, focused_password):
        typed = []
        with mock.patch.object(td, "find_window", return_value=1), mock.patch.object(td, "_guard", return_value="x.exe"), \
                mock.patch.object(td, "_focus", return_value=True), mock.patch.object(td, "_title", return_value="Login"), \
                mock.patch.object(td, "_focused_is_password", return_value=focused_password), \
                mock.patch.object(td, "unicode_type", side_effect=typed.append), mock.patch.object(td.time, "sleep"):
            try:
                return typed, td.type_text("Login", "hunter2")
            except PermissionError as error:
                return typed, error

    def test_typing_into_a_focused_password_box_is_refused(self):
        typed, outcome = self._type(True)
        self.assertIsInstance(outcome, PermissionError)
        self.assertEqual(typed, [])

    def test_typing_into_an_ordinary_focused_control_still_works(self):
        typed, outcome = self._type(False)
        self.assertEqual(typed, ["hunter2"])
        self.assertTrue(outcome["ok"])

    def test_focused_password_lookup(self):
        import pywinauto.uia_defines as ud
        with mock.patch.object(ud, "IUIA") as iuia:
            iuia.return_value.get_focused_element.return_value = mock.Mock(CurrentIsPassword=True)
            self.assertTrue(td._focused_is_password())
            iuia.return_value.get_focused_element.side_effect = OSError
            self.assertFalse(td._focused_is_password())

    def test_password_property(self):
        self.assertTrue(td._is_password(Fake("Edit", "Password", password=True)))
        self.assertFalse(td._is_password(Fake("Edit", "Search")))

    def test_unreadable_property_is_an_ordinary_control(self):
        broken = Fake()
        broken.element_info.element = None
        self.assertFalse(td._is_password(broken))

    def test_password_box_is_not_listed(self):
        root = mock.Mock()
        root.rectangle.return_value = Fake(box=(0, 0, 500, 500)).rectangle()
        root.descendants.return_value = [Fake("Edit", "Email", box=(10, 10, 200, 40)),
                                         Fake("Edit", "Password", password=True, box=(10, 50, 200, 80)),
                                         Fake("Button", "Sign in", box=(10, 90, 100, 120))]
        with mock.patch.object(td, "find_window", return_value=1), mock.patch.object(td, "_guard", return_value="x.exe"), \
                mock.patch.object(td, "_uia", return_value=root), mock.patch.object(td, "_title", return_value="Login"):
            listed = td.screen_elements("Login")
        self.assertEqual([row["name"] for row in listed["elements"]], ["Email", "Sign in"])

    def test_password_value_is_not_read(self):
        secret = Fake("Edit", "Password", password=True)
        secret.iface_value = mock.Mock(CurrentValue="hunter2")
        plain = Fake("Edit", "Email")
        plain.iface_value = mock.Mock(CurrentValue="me@example.com")
        root = mock.Mock()
        root.descendants.return_value = [plain, secret]
        with mock.patch.object(td, "find_window", return_value=1), mock.patch.object(td, "_process_name", return_value="x"), \
                mock.patch.object(td, "_pid", return_value=1), mock.patch.object(td, "_uia", return_value=root), \
                mock.patch.object(td, "_title", return_value="Login"):
            read = td.read_window("Login")
        self.assertIn("me@example.com", read["text"])
        self.assertNotIn("hunter2", read["text"])


class ActTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(td._SEEN.update, hwnd=None, elements=[], rows=[])

    def seen(self, element, kind="Button", name="Search"):
        td._SEEN.update(hwnd=99, elements=[element], rows=[{"n": 1, "type": kind, "name": name}])

    def run_act(self):
        user32 = mock.Mock()
        user32.IsWindow.return_value = True
        with mock.patch.object(td, "user32", user32), mock.patch.object(td, "_guard", return_value="x.exe"), \
                mock.patch.object(td, "_focus", return_value=True), mock.patch.object(td.time, "sleep"), \
                mock.patch("jarvis_core.remote_screen.virtual_screen", return_value=(0, 0, 1000, 1000)), \
                mock.patch("jarvis_core.remote_screen.do_input") as click:
            return td.screen_act(1), click

    def test_unchanged_control_is_clicked(self):
        self.seen(Fake("Button", "Search"))
        result, click = self.run_act()
        self.assertTrue(result["ok"])
        click.assert_called_once()

    def test_a_control_that_changed_is_refused(self):
        self.seen(Fake("Button", "Delete everything"))      # listed as "Search"
        with self.assertRaises(LookupError):
            self.run_act()

    def test_a_control_that_became_another_kind_is_refused(self):
        self.seen(Fake("Hyperlink", "Search"))
        with self.assertRaises(LookupError):
            self.run_act()

    def test_a_control_that_turned_into_a_password_box_is_refused(self):
        self.seen(Fake("Edit", "Search", password=True), kind="Edit")
        with self.assertRaises(PermissionError):
            self.run_act()

    def test_unnamed_box_keeps_its_placeholder_label(self):
        self.seen(Fake("Edit", ""), kind="Edit", name="(edit box)")
        result, _ = self.run_act()
        self.assertTrue(result["ok"])


if __name__ == "__main__":
    unittest.main()
