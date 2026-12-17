import unittest

from jarvis_core import desktop_platform as desktop
from jarvis_core.desktop_platform import NotAvailableHere, session, x11


class FakeServer:
    """Stands in for xlib.XServer: records synthetic events and lets a test play the real user."""

    def __init__(self, monitors=None, root=(1920, 1080)):
        self._monitors, self.root, self.events = monitors if monitors is not None else [], root, []
        self.pointer = (0, 0)
        self.mask = 0
        self.held = []
        self.title = ""
        self.image = None
        self.keysyms = {"Return": 0xFF0D, "Tab": 0xFF09, "Shift_L": 0xFFE1, "Control_L": 0xFFE3, "Escape": 0xFF1B,
                        "Delete": 0xFFFF, "Alt_L": 0xFFE9, "F5": 0xFFC2}

    def monitors(self):
        return self._monitors

    def root_size(self):
        return self.root

    def get_image(self, x, y, w, h):
        self.events.append(("grab", x, y, w, h))
        return self.image

    def query_pointer(self):
        return self.pointer[0], self.pointer[1], self.mask

    def keys_down(self):
        return list(self.held)

    def fake_motion(self, x, y):
        self.events.append(("move", x, y))
        self.pointer = (x, y)

    def fake_button(self, button, press):
        self.events.append(("button", button, press))

    def fake_key(self, code, press):
        self.events.append(("key", code, press))

    def sync(self):
        pass

    def keysym_from_name(self, name):
        return self.keysyms.get(name, 0)

    def keycode_for(self, keysym):
        return keysym & 0xFFFF, keysym == ord("A")  # "A" needs shift, everything else does not

    def active_window_title(self):
        return self.title


TWO = [{"name": "A", "x": 0, "y": 0, "width": 1920, "height": 1080, "primary": False},
       {"name": "B", "x": 1920, "y": 0, "width": 1280, "height": 1024, "primary": True}]


def make_input(server, paused=False):
    return x11.X11Input(server, paused=lambda: paused, pace=0, sleep=lambda _s: None)


class Session(unittest.TestCase):
    def test_detection(self):
        self.assertEqual(session.detect_session({"XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": "wayland-0",
                                                 "DISPLAY": ":0"})["type"], "wayland")
        self.assertEqual(session.detect_session({"WAYLAND_DISPLAY": "wayland-0"})["type"], "wayland")
        self.assertEqual(session.detect_session({"XDG_SESSION_TYPE": "x11", "DISPLAY": ":0"})["type"], "x11")
        self.assertEqual(session.detect_session({"DISPLAY": ":77"})["type"], "x11")
        self.assertEqual(session.detect_session({"XDG_SESSION_TYPE": "x11", "WAYLAND_DISPLAY": "w", "DISPLAY": ":0"})["type"], "x11")
        self.assertEqual(session.detect_session({})["type"], "none")

    def test_require_x11_messages(self):
        with self.assertRaises(NotAvailableHere) as caught:
            session.require_x11({"XDG_SESSION_TYPE": "wayland", "DISPLAY": ":0"})
        self.assertIn("xdg-desktop-portal", str(caught.exception))
        self.assertIn("not implemented yet", str(caught.exception))
        with self.assertRaises(NotAvailableHere) as caught:
            session.require_x11({})
        self.assertIn("No display", str(caught.exception))
        self.assertEqual(session.require_x11({"DISPLAY": ":77"}), ":77")


class PlatformWiring(unittest.TestCase):
    def build(self, flags, env, made=None):
        def factory(display):
            if made is not None:
                made.append(display)
            return FakeServer(TWO)
        return desktop.get_platform("linux", flags=flags, env=env, server_factory=factory)

    def test_flag_off_refuses_before_connecting(self):
        made = []
        platform = self.build({}, {"DISPLAY": ":0"}, made)
        for call in (platform.capture.grab, lambda: platform.input.pointer("click", 0.5, 0.5)):
            with self.assertRaises(NotAvailableHere) as caught:
                call()
            self.assertIn("turned off", str(caught.exception))
        self.assertEqual(made, [])

    def test_wayland_refuses_even_with_flag_and_display(self):
        made = []
        platform = self.build({"linux_capture": True, "linux_input": True},
                              {"XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": "wayland-0", "DISPLAY": ":0"}, made)
        for call in (platform.capture.grab, lambda: platform.input.type_text("", "x")):
            with self.assertRaises(NotAvailableHere) as caught:
                call()
            self.assertIn("xdg-desktop-portal", str(caught.exception))
        self.assertEqual(made, [])

    def test_one_shared_connection(self):
        made = []
        platform = self.build({"linux_capture": True, "linux_input": True}, {"DISPLAY": ":77"}, made)
        platform.capture.virtual_screen()
        platform.input.pointer("move", 0.0, 0.0)
        self.assertEqual(made, [":77"])
        self.assertEqual(platform.capture.virtual_screen(), (0, 0, 3200, 1080))

    def test_other_groups_still_closed(self):
        platform = self.build({"linux_input": True}, {"DISPLAY": ":77"})
        with self.assertRaises(NotAvailableHere) as caught:
            platform.elements.elements()
        self.assertIn("linux_a11y", str(caught.exception))


class Capture(unittest.TestCase):
    def pixels(self, w, h, rgb):
        return bytes([rgb[2], rgb[1], rgb[0], 0]) * (w * h)

    def test_to_image_bgrx(self):
        image = x11.to_image(self.pixels(3, 2, (10, 20, 30)), 12, 32, (0xFF0000, 0xFF00, 0xFF), 0, (3, 2))
        self.assertEqual(image.mode, "RGB")
        self.assertEqual(image.size, (3, 2))
        self.assertEqual(image.getpixel((2, 1)), (10, 20, 30))

    def test_to_image_honours_stride_padding(self):
        row = bytes([30, 20, 10, 0]) * 2 + b"\x00" * 4  # 2 pixels plus 4 bytes of row padding
        image = x11.to_image(row * 2, 12, 32, (0xFF0000, 0xFF00, 0xFF), 0, (2, 2))
        self.assertEqual(image.getpixel((1, 1)), (10, 20, 30))

    def test_unknown_format_refused(self):
        with self.assertRaises(NotAvailableHere):
            x11.to_image(b"", 0, 16, (0xF800, 0x7E0, 0x1F), 0, (1, 1))

    def test_grab_whole_desktop_and_monitor(self):
        server = FakeServer(TWO)
        server.image = (self.pixels(3200, 1080, (1, 2, 3)), 3200 * 4, 32, (0xFF0000, 0xFF00, 0xFF), 0)
        capture = x11.X11Capture(server)
        self.assertEqual(capture.grab().size, (3200, 1080))
        self.assertEqual(server.events[-1], ("grab", 0, 0, 3200, 1080))
        server.image = (self.pixels(1280, 1024, (1, 2, 3)), 1280 * 4, 32, (0xFF0000, 0xFF00, 0xFF), 0)
        self.assertEqual(capture.grab("primary").size, (1280, 1024))
        self.assertEqual(server.events[-1], ("grab", 1920, 0, 1280, 1024))
        self.assertEqual(capture.primary_monitor()["name"], "B")
        with self.assertRaises(ValueError):
            capture.grab(5)

    def test_no_randr_falls_back_to_root(self):
        capture = x11.X11Capture(FakeServer([], root=(800, 600)))
        self.assertEqual(capture.virtual_screen(), (0, 0, 800, 600))
        self.assertEqual(capture.monitors()[0]["primary"], True)


class Pointer(unittest.TestCase):
    def test_click_maps_fractions_over_all_monitors(self):
        server = FakeServer(TWO)
        make_input(server).pointer("click", 1.0, 0.5)
        self.assertEqual(server.events, [("move", 3199, 539), ("button", 1, True), ("button", 1, False)])

    def test_double_right_scroll(self):
        server = FakeServer(TWO)
        pointer = make_input(server)
        pointer.pointer("double", 0.0, 0.0)
        self.assertEqual([e for e in server.events if e[0] == "button"], [("button", 1, True), ("button", 1, False)] * 2)
        del server.events[:]
        pointer.pointer("right")
        self.assertEqual(server.events, [("button", 3, True), ("button", 3, False)])
        del server.events[:]
        pointer.pointer("scroll", amount=2)
        pointer.pointer("scroll", amount=-1)
        self.assertEqual([e[1] for e in server.events if e[2]], [4, 4, 5])

    def test_bad_inputs(self):
        pointer = make_input(FakeServer(TWO))
        for args in (("nope",), ("move",), ("move", "a", "b")):
            with self.assertRaises(ValueError):
                pointer.pointer(*args)

    def test_drag_down_up(self):
        server = FakeServer(TWO)
        pointer = make_input(server)
        pointer.pointer("down", 0.1, 0.1)
        server.mask = 0x100  # the server now reports Iris's own held button; that is not "the user"
        pointer.pointer("move", 0.2, 0.2)
        pointer.pointer("up")
        buttons = [e for e in server.events if e[0] == "button"]
        self.assertEqual(buttons, [("button", 1, True), ("button", 1, False)])

    def test_up_is_allowed_while_paused(self):
        server = FakeServer(TWO)
        make_input(server, paused=True).pointer("up")
        self.assertEqual(server.events, [("button", 1, False)])
        with self.assertRaises(ValueError):
            make_input(server, paused=True).pointer("click", 0.5, 0.5)


class Guard(unittest.TestCase):
    def test_modifier_held_refuses_and_sends_nothing(self):
        for mask in (x11.SHIFT, x11.CONTROL, x11.MOD1, x11.MOD4):
            server = FakeServer(TWO)
            server.mask = mask
            with self.assertRaises(x11.UserActive):
                make_input(server).pointer("click", 0.5, 0.5)
            with self.assertRaises(x11.UserActive):
                make_input(server).type_text("", "hi")
            self.assertEqual(server.events, [])

    def test_caps_and_numlock_do_not_count(self):
        server = FakeServer(TWO)
        server.mask = 0x2 | 0x10
        make_input(server).pointer("click", 0.5, 0.5)
        self.assertTrue(server.events)

    def test_mouse_button_or_key_held(self):
        for attr, value in (("mask", 0x100), ("held", [38])):
            server = FakeServer(TWO)
            setattr(server, attr, value)
            with self.assertRaises(x11.UserActive):
                make_input(server).hotkey("", "ctrl+a")
            self.assertEqual(server.events, [])

    def test_user_moving_pointer_stops_next_action(self):
        server = FakeServer(TWO)
        pointer = make_input(server)
        pointer.pointer("move", 0.5, 0.5)
        server.pointer = (10, 10)  # the person grabs the mouse
        with self.assertRaises(x11.UserActive):
            pointer.pointer("click")
        del server.events[:]
        pointer.pointer("click")  # the guard re-baselines once it has refused
        self.assertEqual(len(server.events), 2)

    def test_own_motion_is_not_the_user(self):
        server = FakeServer(TWO)
        pointer = make_input(server)
        pointer.pointer("move", 0.5, 0.5)
        pointer.pointer("click")
        pointer.pointer("click")
        self.assertEqual(len([e for e in server.events if e[0] == "button"]), 4)


class Keyboard(unittest.TestCase):
    def test_types_latin_and_unicode_keysyms(self):
        server = FakeServer(TWO)
        sent = []
        server.keycode_for = lambda keysym: (sent.append(keysym) or 100 + len(sent), False)
        make_input(server).type_text("", "a\u00e9\u20ac\u0b95\n", submit=True)
        self.assertEqual(sent, [0x61, 0xE9, 0x01000000 + 0x20AC, 0x01000000 + 0x0B95, 0xFF0D, 0xFF0D])

    def test_shift_wraps_uppercase(self):
        server = FakeServer(TWO)
        make_input(server).type_text("", "A")
        shift = 0xFFE1 & 0xFFFF
        key = ord("A")
        self.assertEqual(server.events, [("key", shift, True), ("key", key, True), ("key", key, False), ("key", shift, False)])

    def test_type_limits(self):
        pointer = make_input(FakeServer(TWO))
        for text in ("", "x" * 2001, None):
            with self.assertRaises(ValueError):
                pointer.type_text("", text)

    def test_hotkey_order_and_release(self):
        server = FakeServer(TWO)
        make_input(server).hotkey("", "Ctrl+Shift+t")
        ctrl, shift, t = 0xFFE3 & 0xFFFF, 0xFFE1 & 0xFFFF, ord("t")
        self.assertEqual(server.events, [("key", ctrl, True), ("key", shift, True), ("key", t, True), ("key", t, False),
                                         ("key", shift, False), ("key", ctrl, False)])

    def test_hotkey_releases_on_failure(self):
        server = FakeServer(TWO)
        with self.assertRaises(ValueError):
            make_input(server).hotkey("", "ctrl+nosuchkey")
        self.assertEqual(server.events[-1], ("key", 0xFFE3 & 0xFFFF, False))

    def test_hotkey_refusals(self):
        pointer = make_input(FakeServer(TWO))
        for keys in ("ctrl+alt+delete", "ctrl+alt+del", "", "a+b"):
            with self.assertRaises(ValueError):
                pointer.hotkey("", keys)

    def test_window_must_be_in_front(self):
        server = FakeServer(TWO)
        server.title = "Untitled - Notepad"
        make_input(server).type_text("notepad", "x")
        with self.assertRaises(ValueError):
            make_input(server).type_text("firefox", "x")


if __name__ == "__main__":
    unittest.main()
