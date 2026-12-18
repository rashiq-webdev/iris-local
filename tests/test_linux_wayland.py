"""Wayland portal backends against a fake D-Bus portal (no compositor, no jeepney needed)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import desktop_platform as desktop
from jarvis_core import state
from jarvis_core.desktop_platform import NotAvailableHere, portal, wayland

SESSION = "/org/freedesktop/portal/desktop/session/1_42/iris_s1"
SECRET = "tok_SECRET-123"
WAYLAND_ENV = {"XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": "wayland-0"}
ONE = [(57, {"position": ("(ii)", (0, 0)), "size": ("(ii)", (1920, 1080))})]
TWO = [(57, {"position": (0, 0), "size": (1920, 1080)}), (58, {"position": (1920, 0), "size": (1280, 1024)})]


class FakePortal:
    """Records every call; `codes` maps method -> response code (default 0); `fail_notify` raises like a closed session."""

    def __init__(self, streams=ONE, devices=3, token=SECRET, codes=None, fail_notify=False, uri=None):
        self.streams, self.devices, self.token, self.codes = streams, devices, token, codes or {}
        self.fail_notify, self.uri = fail_notify, uri
        self.requests, self.calls = [], []

    def request(self, interface, method, signature, args, options, timeout):
        self.requests.append((interface.rsplit(".", 1)[-1], method, signature, tuple(args), dict(options), timeout))
        code = self.codes.get(method, 0)
        if code:
            return code, {}
        if method == "CreateSession":
            return 0, {"session_handle": ("s", SESSION)}
        if method == "Start":
            results = {"streams": ("a(ua{sv})", self.streams), "devices": ("u", self.devices)}
            if self.token:
                results["restore_token"] = ("s", self.token)
            return 0, results
        if method == "Screenshot":
            return 0, {"uri": ("s", self.uri)}
        return 0, {}

    def call(self, interface, method, signature, body, timeout, path=None):
        if self.fail_notify and method.startswith("Notify"):
            raise OSError("org.freedesktop.DBus.Error.UnknownObject")
        self.calls.append((method, signature, tuple(body[2:]) if method.startswith("Notify") else tuple(body)))
        return ()

    def notifies(self):
        return [(m, a) for m, _s, a in self.calls if m.startswith("Notify")]


def make_input(fake, tmp, **options):
    store = portal.TokenStore(Path(tmp) / "token.json")
    options.setdefault("paused", lambda: False)
    options.setdefault("pace", 0)
    options.setdefault("sleep", lambda _s: None)
    return wayland.WaylandInput(bus_factory=lambda: fake, store=store, **options), store


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(lambda: [s.close() for s in list(portal._live)])


class SessionTests(Base):
    def test_full_handshake_stores_token_and_streams(self):
        fake = FakePortal(streams=TWO)
        store = portal.TokenStore(Path(self.tmp.name) / "t.json")
        session = portal.PortalSession(fake, store).start()
        self.assertTrue(session.alive)
        self.assertEqual([(r[0], r[1]) for r in fake.requests],
                         [("RemoteDesktop", "CreateSession"), ("ScreenCast", "SelectSources"),
                          ("RemoteDesktop", "SelectDevices"), ("RemoteDesktop", "Start")])
        sources = fake.requests[1][4]
        self.assertEqual(sources["types"], ("u", 3))
        self.assertEqual(sources["cursor_mode"], ("u", 2))
        self.assertEqual(fake.requests[2][4]["types"], ("u", 3))
        self.assertEqual(fake.requests[2][4]["persist_mode"], ("u", 2))
        self.assertEqual(session.streams[1], {"node": 58, "x": 1920, "y": 0, "width": 1280, "height": 1024})
        self.assertEqual(store.load(), SECRET)

    def test_capture_only_session_uses_screencast(self):
        fake = FakePortal(devices=0)
        portal.PortalSession(fake, portal.TokenStore(Path(self.tmp.name) / "t.json"), want_input=False).start()
        self.assertEqual([r[0] for r in fake.requests], ["ScreenCast"] * 3)
        self.assertEqual(fake.requests[1][4]["persist_mode"], ("u", 2))

    def test_saved_token_is_offered_back(self):
        store = portal.TokenStore(Path(self.tmp.name) / "t.json")
        store.save("abc_DEF-9")
        fake = FakePortal()
        portal.PortalSession(fake, store).start()
        self.assertEqual(fake.requests[2][4]["restore_token"], ("s", "abc_DEF-9"))

    def test_cancelled_dialog_fails_closed_and_closes(self):
        fake = FakePortal(codes={"Start": 1})
        with self.assertRaises(NotAvailableHere) as caught:
            portal.PortalSession(fake, portal.TokenStore(Path(self.tmp.name) / "t.json")).start()
        self.assertIn("not granted", str(caught.exception))
        self.assertIn(("Close", "", ()), fake.calls)
        self.assertEqual(portal._live, [])

    def test_partial_device_grant_is_refused(self):
        fake = FakePortal(devices=2)  # pointer only
        with self.assertRaises(NotAvailableHere):
            portal.PortalSession(fake, portal.TokenStore(Path(self.tmp.name) / "t.json")).start()

    def test_no_streams_refused(self):
        with self.assertRaises(NotAvailableHere):
            portal.PortalSession(FakePortal(streams=[]), portal.TokenStore(Path(self.tmp.name) / "t.json")).start()

    def test_transport_failure_never_leaks_token(self):
        class Boom(FakePortal):
            def request(self, *args):
                raise RuntimeError(f"explode {SECRET}")
        store = portal.TokenStore(Path(self.tmp.name) / "t.json")
        store.save("saved-token-1")
        with self.assertRaises(NotAvailableHere) as caught:
            portal.PortalSession(Boom(), store).start()
        self.assertNotIn(SECRET, str(caught.exception))
        self.assertNotIn("saved-token-1", str(caught.exception))

    def test_open_pipewire_remote(self):
        class Fd:
            def to_raw_fd(self):
                return 9
        fake = FakePortal()
        fake.call = lambda *a, **k: (Fd(),)
        session = portal.PortalSession(fake, portal.TokenStore(Path(self.tmp.name) / "t.json")).start()
        self.assertEqual(session.open_pipewire_remote(), 9)


class TokenStoreTests(Base):
    def test_save_load_clear_and_shape_check(self):
        store = portal.TokenStore(Path(self.tmp.name) / "sub" / "t.json")
        self.assertIsNone(store.load())
        self.assertTrue(store.save("good_token-1"))
        self.assertEqual(store.load(), "good_token-1")
        self.assertFalse(store.save("bad token with spaces"))
        self.assertFalse(store.save("x" * 500))
        self.assertEqual(store.load(), "good_token-1")
        self.assertTrue(store.clear())
        self.assertFalse(store.clear())
        self.assertIsNone(store.load())

    @unittest.skipIf(sys.platform == "win32", "POSIX permissions")
    def test_file_is_owner_only(self):
        store = portal.TokenStore(Path(self.tmp.name) / "t.json")
        store.save("good_token-1")
        self.assertEqual(os.stat(store.path).st_mode & 0o777, 0o600)
        self.assertEqual([p.name for p in Path(self.tmp.name).iterdir()], ["t.json"])

    def test_default_path_is_in_data_dir(self):
        with mock.patch.dict(os.environ, {"IRIS_DATA_DIR": self.tmp.name}):
            self.assertEqual(portal.TokenStore().path, Path(self.tmp.name) / portal.TOKEN_FILE)

    def test_corrupt_file_reads_as_none(self):
        path = Path(self.tmp.name) / "t.json"
        path.write_text("not json", encoding="utf-8")
        self.assertIsNone(portal.TokenStore(path).load())

    def test_revoke_permission_clears_token_and_closes_sessions(self):
        fake = FakePortal()
        store = portal.TokenStore(Path(self.tmp.name) / "t.json")
        session = portal.PortalSession(fake, store).start()
        self.assertTrue(store.path.exists())
        result = portal.revoke_permission(store)
        self.assertEqual(result, {"token_removed": True, "sessions_closed": 1})
        self.assertFalse(session.alive)
        self.assertFalse(store.path.exists())
        self.assertIn(("Close", "", ()), fake.calls)

    def test_token_not_in_any_repr_or_log(self):
        fake = FakePortal()
        with self.assertLogs(level="DEBUG") as logs:
            import logging
            logging.getLogger().debug("probe")
            portal.PortalSession(fake, portal.TokenStore(Path(self.tmp.name) / "t.json")).start()
        self.assertNotIn(SECRET, "\n".join(logs.output))


class InputTests(Base):
    def test_click_maps_to_stream_coordinates(self):
        fake = FakePortal(streams=TWO)
        inp, _ = make_input(fake, self.tmp.name)
        inp.pointer("click", x=1.0, y=0.0)  # right edge of the combined desktop = second monitor's right edge
        move, button1, button2 = fake.notifies()
        self.assertEqual(move[0], "NotifyPointerMotionAbsolute")
        self.assertEqual(move[1][0], 58)
        self.assertAlmostEqual(move[1][1], 1279.0)
        self.assertEqual(move[1][2], 0.0)
        self.assertEqual((button1[1], button2[1]), ((0x110, 1), (0x110, 0)))
        inp.pointer("move", x=0.0, y=0.5)
        self.assertEqual(fake.notifies()[-1][1][0], 57)

    def test_right_double_scroll_and_move_by(self):
        fake = FakePortal()
        inp, _ = make_input(fake, self.tmp.name)
        inp.pointer("right")
        inp.pointer("double")
        inp.pointer("scroll", amount=3)
        inp.pointer("move_by", dx=0.5, dy=-0.25)
        names = [n for n, _ in fake.notifies()]
        self.assertEqual(names.count("NotifyPointerButton"), 6)
        self.assertEqual(fake.notifies()[0][1], (0x111, 1))
        self.assertIn(("NotifyPointerAxisDiscrete", (0, -3)), fake.notifies())
        self.assertEqual(fake.notifies()[-1], ("NotifyPointerMotion", (960.0, -270.0)))

    def test_drag_down_up_releases(self):
        fake = FakePortal()
        inp, _ = make_input(fake, self.tmp.name)
        inp.pointer("down", x=0.5, y=0.5)
        inp.pointer("up")
        buttons = [a for n, a in fake.notifies() if n == "NotifyPointerButton"]
        self.assertEqual(buttons, [(0x110, 1), (0x110, 0)])
        inp.close()

    def test_up_with_nothing_held_opens_no_dialog(self):
        fake = FakePortal()
        inp, _ = make_input(fake, self.tmp.name)
        inp.pointer("up")
        self.assertEqual(fake.requests, [])

    def test_type_text_uses_keysyms(self):
        fake = FakePortal()
        inp, _ = make_input(fake, self.tmp.name)
        inp.type_text("", "Aé€\n", submit=True)
        pressed = [a[0] for n, a in fake.notifies() if a[1] == 1]
        self.assertEqual(pressed, [0x41, 0xE9, 0x01000000 + 0x20AC, 0xFF0D, 0xFF0D])

    def test_hotkey_releases_modifiers_even_on_failure(self):
        fake = FakePortal()
        inp, _ = make_input(fake, self.tmp.name)
        inp.hotkey("", "ctrl+shift+t")
        events = [a for _n, a in fake.notifies()]
        self.assertEqual(events, [(0xFFE3, 1), (0xFFE1, 1), (0x74, 1), (0x74, 0), (0xFFE1, 0), (0xFFE3, 0)])
        for bad in ("ctrl+alt+delete", "ctrl+nope+x", "a+b+c+d+e+f"):
            with self.assertRaises(ValueError):
                inp.hotkey("", bad)
        count = len(fake.calls)
        with self.assertRaises(ValueError):
            inp.hotkey("", "ctrl+bogusname")
        self.assertEqual(len(fake.calls), count)  # validated before anything was pressed

    def test_named_window_refused_without_a_title_source(self):
        fake = FakePortal()
        inp, _ = make_input(fake, self.tmp.name)
        with self.assertRaises(NotAvailableHere):
            inp.type_text("Notes", "hi")
        self.assertEqual(fake.requests, [])
        inp2, _ = make_input(fake, self.tmp.name, active_title=lambda: "Notes - Editor")
        inp2.type_text("notes", "hi")
        with self.assertRaises(ValueError):
            inp2.type_text("Other", "hi")

    def test_paused_blocks_everything_but_release(self):
        fake = FakePortal()
        paused = [False]
        inp, _ = make_input(fake, self.tmp.name, paused=lambda: paused[0])
        inp.pointer("down", x=0.1, y=0.1)
        paused[0] = True
        for call in (lambda: inp.pointer("click"), lambda: inp.type_text("", "x"), lambda: inp.hotkey("", "ctrl+c")):
            with self.assertRaises(ValueError):
                call()
        inp.pointer("up")
        self.assertEqual([a for n, a in fake.notifies()][-1], (0x110, 0))

    def test_activity_hook_refuses(self):
        fake = FakePortal()
        inp, _ = make_input(fake, self.tmp.name, activity=lambda: "the mouse was moved by the user")
        from jarvis_core.desktop_platform.x11 import UserActive
        with self.assertRaises(UserActive):
            inp.pointer("click")
        self.assertEqual(fake.requests, [])

    def test_withdrawn_permission_is_loud_and_not_silent(self):
        fake = FakePortal()
        inp, _ = make_input(fake, self.tmp.name)
        inp.pointer("move", x=0.5, y=0.5)
        fake.fail_notify = True
        with self.assertRaises(NotAvailableHere) as caught:
            inp.pointer("click")
        self.assertIn("Permission withdrawn", str(caught.exception))
        fake.fail_notify = False
        inp.pointer("move", x=0.5, y=0.5)  # next call asks again (new dialog), it does not pretend
        self.assertEqual([r[1] for r in fake.requests].count("CreateSession"), 2)

    def test_denied_dialog_blocks_input(self):
        fake = FakePortal(codes={"Start": 1})
        inp, _ = make_input(fake, self.tmp.name)
        with self.assertRaises(NotAvailableHere):
            inp.pointer("click")
        self.assertEqual(fake.notifies(), [])

    def test_unknown_stream_size_refused(self):
        fake = FakePortal(streams=[(57, {})])
        inp, _ = make_input(fake, self.tmp.name)
        with self.assertRaises(NotAvailableHere):
            inp.pointer("click", x=0.5, y=0.5)
        self.assertEqual(fake.notifies(), [])


class CaptureTests(Base):
    def png(self, name="shot.png", size=(40, 30)):
        from PIL import Image
        path = Path(self.tmp.name) / name
        Image.new("RGB", size, (10, 20, 30)).save(path)
        return path

    def test_screenshot_returns_image_and_removes_file(self):
        path = self.png()
        fake = FakePortal(uri=path.as_uri())
        capture = wayland.WaylandCapture(lambda: fake)
        image = capture.grab()
        self.assertEqual(image.size, (40, 30))
        self.assertEqual(image.getpixel((0, 0)), (10, 20, 30))
        self.assertFalse(path.exists())
        self.assertEqual(fake.requests[0][:3], ("Screenshot", "Screenshot", "s"))
        self.assertEqual(fake.requests[0][4], {"interactive": ("b", False)})

    def test_virtual_screen(self):
        capture = wayland.WaylandCapture(lambda: FakePortal(uri=self.png().as_uri()))
        self.assertEqual(capture.virtual_screen(), (0, 0, 40, 30))

    def test_cancelled_and_bad_uris_refused(self):
        with self.assertRaises(NotAvailableHere):
            wayland.WaylandCapture(lambda: FakePortal(codes={"Screenshot": 1})).grab()
        for uri in ("http://example.com/x.png", "file://remote/x.png", "file:///no/such/file.png", None):
            with self.assertRaises(NotAvailableHere, msg=uri):
                wayland.WaylandCapture(lambda uri=uri: FakePortal(uri=uri)).grab()

    def test_monitor_selection_not_built(self):
        capture = wayland.WaylandCapture(lambda: FakePortal())
        for call in (lambda: capture.grab(0), capture.monitors, capture.primary_monitor):
            with self.assertRaises(NotAvailableHere):
                call()


class JeepneyAbsent(unittest.TestCase):
    def test_missing_jeepney_is_not_available(self):
        bus = portal.JeepneyBus()
        with mock.patch.dict(sys.modules, {"jeepney": None, "jeepney.io": None, "jeepney.io.blocking": None}):
            with self.assertRaises(NotAvailableHere) as caught:
                bus._connection()
        self.assertIn("jeepney", str(caught.exception))

    def test_unreachable_bus_is_not_available(self):
        def refuse():
            raise OSError("no bus")
        with self.assertRaises(NotAvailableHere):
            portal.JeepneyBus(connect=refuse)._connection()


class Wiring(Base):
    def flags(self, **on):
        base = {"linux_capture": False, "linux_input": False, "linux_a11y": False, "linux_wayland": False}
        base.update(on)
        return base

    def test_flag_defaults_off(self):
        self.assertIs(state.DEFAULTS["linux_wayland"], False)
        self.assertIn("linux_wayland", desktop.LINUX_FLAGS)

    def test_wayland_without_flag_still_refuses_with_portal_message(self):
        platform = desktop.get_platform("linux", flags=self.flags(linux_capture=True, linux_input=True), env=WAYLAND_ENV)
        for call in (platform.capture.grab, lambda: platform.input.pointer("click")):
            with self.assertRaises(NotAvailableHere) as caught:
                call()
            self.assertIn("xdg-desktop-portal", str(caught.exception))

    def test_wayland_with_flags_uses_portal_backends(self):
        platform = desktop.get_platform("linux", flags=self.flags(linux_capture=True, linux_input=True, linux_wayland=True),
                                        env=WAYLAND_ENV)
        self.assertIsInstance(platform.capture._real(), wayland.WaylandCapture)
        self.assertIsInstance(platform.input._real(), wayland.WaylandInput)

    def test_wayland_flag_alone_does_not_enable_capture(self):
        platform = desktop.get_platform("linux", flags=self.flags(linux_wayland=True), env=WAYLAND_ENV)
        with self.assertRaises(NotAvailableHere) as caught:
            platform.capture.grab()
        self.assertIn("linux_capture", str(caught.exception))

    def test_x11_session_ignores_wayland_flag(self):
        made = []

        def factory(display):
            made.append(display)
            raise NotAvailableHere("stop here")
        platform = desktop.get_platform("linux", flags=self.flags(linux_capture=True, linux_wayland=True),
                                        env={"XDG_SESSION_TYPE": "x11", "DISPLAY": ":5"}, server_factory=factory)
        with self.assertRaises(NotAvailableHere):
            platform.capture.grab()
        self.assertEqual(made, [":5"])


if __name__ == "__main__":
    unittest.main()
