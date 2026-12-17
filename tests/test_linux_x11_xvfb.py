"""Real-X11 tests: start a private Xvfb (display :77 unless IRIS_TEST_XVFB_DISPLAY says otherwise), draw windows with a
second ctypes client, and check that capture sees them and that synthesised input reaches them. Skipped where there is no
Xvfb (Windows, CI without xvfb). Only the Xvfb process started here is stopped."""
import ctypes
import ctypes.util
import os
import shutil
import subprocess
import sys
import time
import unittest

DISPLAY = os.environ.get("IRIS_TEST_XVFB_DISPLAY", ":77")
WIDTH, HEIGHT = 1280, 800


class Event(ctypes.Structure):
    """XButtonEvent / XKeyEvent share this layout (button and keycode both sit in the last field)."""
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int),
                ("display", ctypes.c_void_p), ("window", ctypes.c_ulong), ("root", ctypes.c_ulong),
                ("subwindow", ctypes.c_ulong), ("time", ctypes.c_ulong), ("x", ctypes.c_int), ("y", ctypes.c_int),
                ("x_root", ctypes.c_int), ("y_root", ctypes.c_int), ("state", ctypes.c_uint), ("detail", ctypes.c_uint),
                ("same_screen", ctypes.c_int)]


class Client:
    """A second X client: one coloured window that records the key and button events it receives."""
    KEY_PRESS, BUTTON_PRESS = 2, 4

    def __init__(self, x, y, w, h, color):
        self.x11 = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        x11 = self.x11
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XRootWindow.restype = ctypes.c_ulong
        x11.XRootWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x11.XCreateSimpleWindow.restype = ctypes.c_ulong
        x11.XCreateSimpleWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + [ctypes.c_int] * 2 + [ctypes.c_uint] * 3 + [ctypes.c_ulong] * 2
        x11.XSelectInput.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_long]
        x11.XMapWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XSetInputFocus.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        x11.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        x11.XPending.argtypes = [ctypes.c_void_p]
        x11.XkbKeycodeToKeysym.restype = ctypes.c_ulong
        x11.XkbKeycodeToKeysym.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_int, ctypes.c_int]
        self.dpy = x11.XOpenDisplay(DISPLAY.encode())
        root = x11.XRootWindow(self.dpy, 0)
        self.win = x11.XCreateSimpleWindow(self.dpy, root, x, y, w, h, 0, 0, color)
        x11.XSelectInput(self.dpy, self.win, 1 | 4)  # KeyPress | ButtonPress
        x11.XMapWindow(self.dpy, self.win)
        x11.XSetInputFocus(self.dpy, self.win, 1, 0)  # RevertToPointerRoot
        x11.XSync(self.dpy, 0)

    def events(self, wait=0.3):
        time.sleep(wait)
        self.x11.XSync(self.dpy, 0)
        found = []
        while self.x11.XPending(self.dpy):
            buffer = ctypes.create_string_buffer(192)
            self.x11.XNextEvent(self.dpy, buffer)
            event = Event.from_buffer_copy(buffer.raw[:ctypes.sizeof(Event)])
            found.append(event)
        return found

    def keysym_of(self, keycode, level=0):
        """Read the server's current mapping over a fresh connection (a long-lived one caches the keymap)."""
        fresh = self.x11.XOpenDisplay(DISPLAY.encode())
        try:
            return int(self.x11.XkbKeycodeToKeysym(fresh, keycode, 0, level))
        finally:
            self.x11.XCloseDisplay(fresh)

    def close(self):
        self.x11.XCloseDisplay(self.dpy)


@unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("Xvfb"), "needs Linux with Xvfb installed")
class RealX11(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.xvfb = subprocess.Popen(["Xvfb", DISPLAY, "-screen", "0", f"{WIDTH}x{HEIGHT}x24", "-nolisten", "tcp"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        socket_path = f"/tmp/.X11-unix/X{DISPLAY.lstrip(':')}"
        for _ in range(100):
            if os.path.exists(socket_path):
                break
            time.sleep(0.05)
        time.sleep(0.3)
        from jarvis_core.desktop_platform import x11, xlib
        cls.x11, cls.xlib = x11, xlib
        cls.server = xlib.XServer(DISPLAY)

    @classmethod
    def tearDownClass(cls):
        cls.server.close()
        cls.xvfb.terminate()  # only the process started above
        cls.xvfb.wait(timeout=10)

    def setUp(self):
        self.clients = []

    def tearDown(self):
        for client in self.clients:
            client.close()

    def client(self, *args):
        made = Client(*args)
        self.clients.append(made)
        return made

    def test_monitors_and_virtual_screen(self):
        capture = self.x11.X11Capture(self.server)
        self.assertEqual(capture.virtual_screen(), (0, 0, WIDTH, HEIGHT))
        monitor = capture.primary_monitor()
        self.assertEqual((monitor["width"], monitor["height"]), (WIDTH, HEIGHT))

    def test_capture_sees_a_known_window(self):
        self.client(100, 120, 200, 150, 0xFF0000)
        time.sleep(0.3)
        image = self.x11.X11Capture(self.server).grab()
        self.assertEqual(image.mode, "RGB")
        self.assertEqual(image.size, (WIDTH, HEIGHT))
        self.assertEqual(image.getpixel((150, 150)), (255, 0, 0))
        self.assertEqual(image.getpixel((299, 269)), (255, 0, 0))
        self.assertNotEqual(image.getpixel((300, 270)), (255, 0, 0))
        self.assertNotEqual(image.getpixel((50, 50)), (255, 0, 0))
        self.assertEqual(image.getpixel((50, 50)), (0, 0, 0))

    def test_capture_matches_imagemagick_with_xmessage(self):
        if not (shutil.which("xmessage") and shutil.which("import")):
            self.skipTest("xmessage or ImageMagick import missing")
        from PIL import Image, ImageChops
        import io
        box = self.client(0, 0, 300, 100, 0x00FF00)
        message = subprocess.Popen(["xmessage", "-display", DISPLAY, "-geometry", "+400+300", "Iris pixel test"])
        try:
            time.sleep(0.8)
            ours = self.x11.X11Capture(self.server).grab()
            theirs = Image.open(io.BytesIO(subprocess.run(
                ["import", "-display", DISPLAY, "-window", "root", "png:-"], capture_output=True, check=True).stdout)).convert("RGB")
            self.assertEqual(ours.size, theirs.size)
            self.assertIsNone(ImageChops.difference(ours, theirs).getbbox(), "pixels differ from ImageMagick's grab")
            ours.save("/tmp/iris_x11_grab.png")
            self.assertGreater(len(ours.crop((400, 300, 700, 400)).getcolors(maxcolors=100000)), 1, "xmessage window should show white and black text")
        finally:
            message.terminate()
            message.wait(timeout=5)
        del box

    def test_click_reaches_window_at_the_right_place(self):
        target = self.client(200, 200, 400, 300, 0x0000FF)
        time.sleep(0.2)
        pointer = self.x11.X11Input(self.server, pace=0)
        pointer.pointer("click", 400 / (WIDTH - 1), 350 / (HEIGHT - 1))
        events = [e for e in target.events() if e.type == Client.BUTTON_PRESS]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].detail, 1)
        self.assertAlmostEqual(events[0].x_root, 400, delta=1)
        self.assertAlmostEqual(events[0].y_root, 350, delta=1)
        self.assertAlmostEqual(events[0].x, 400 - 200, delta=1)
        pointer.pointer("right")
        pointer.pointer("scroll", amount=1)
        details = [e.detail for e in target.events() if e.type == Client.BUTTON_PRESS]
        self.assertEqual(details, [3, 4])

    def test_typing_latin_and_unicode_arrives_as_the_right_keysyms(self):
        target = self.client(0, 0, 300, 300, 0x808080)
        time.sleep(0.2)
        keyboard = self.x11.X11Input(self.server, pace=0)
        wanted = {"a": 0x61, "\u00e9": 0xE9, "\u20ac": 0x20AC, "\u0b95": 0x01000000 + 0x0B95}
        for char, keysym in wanted.items():
            keyboard.type_text("", char)
            presses = [e for e in target.events() if e.type == Client.KEY_PRESS]
            self.assertEqual(len(presses), 1, char)
            seen = target.keysym_of(presses[0].detail, 1 if presses[0].state & 1 else 0)
            # keysyms with a direct Unicode form may be reported either as Latin-1 / legacy keysym or as 0x01000000+cp
            self.assertIn(seen, (keysym, 0x01000000 + ord(char)), f"{char!r} arrived as keysym {seen:#x}")

    def test_hotkey_and_uppercase_state(self):
        target = self.client(0, 0, 300, 300, 0x808080)
        time.sleep(0.2)
        keyboard = self.x11.X11Input(self.server, pace=0)
        keyboard.hotkey("", "ctrl+shift+t")
        presses = [e for e in target.events() if e.type == Client.KEY_PRESS]
        self.assertEqual(len(presses), 3 - 2 + 2)  # Control, Shift, t
        last = presses[-1]
        self.assertEqual(last.state & 0x5, 0x5)  # Shift and Control down when t arrived
        self.assertEqual(self.server.keys_down(), [])  # nothing left stuck

    def test_user_modifier_blocks_input(self):
        target = self.client(0, 0, 300, 300, 0x808080)
        time.sleep(0.2)
        helper = Client(0, 0, 1, 1, 0)
        self.clients.append(helper)
        helper.x11.XTestFakeKeyEvent = ctypes.CDLL(ctypes.util.find_library("Xtst")).XTestFakeKeyEvent
        xtst = ctypes.CDLL(ctypes.util.find_library("Xtst"))
        xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        shift_code = self.server.keycode_for(self.server.keysym_from_name("Shift_L"))[0]
        xtst.XTestFakeKeyEvent(helper.dpy, shift_code, 1, 0)  # a "user" presses Shift
        helper.x11.XSync(helper.dpy, 0)
        try:
            keyboard = self.x11.X11Input(self.server, pace=0)
            with self.assertRaises(self.x11.UserActive):
                keyboard.type_text("", "x")
        finally:
            xtst.XTestFakeKeyEvent(helper.dpy, shift_code, 0, 0)
            helper.x11.XSync(helper.dpy, 0)
        self.assertEqual([e for e in target.events() if e.type == Client.KEY_PRESS], [])

    def test_frame_grab_timing_reported(self):
        capture = self.x11.X11Capture(self.server)
        capture.grab()
        start = time.perf_counter()
        for _ in range(20):
            capture.grab()
        per = (time.perf_counter() - start) / 20 * 1000
        print(f"\n[xvfb {WIDTH}x{HEIGHT}] grab+convert {per:.1f} ms/frame", file=sys.stderr)
        self.assertLess(per, 2000)


if __name__ == "__main__":
    unittest.main()
