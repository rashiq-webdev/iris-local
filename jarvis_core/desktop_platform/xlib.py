"""ctypes bindings to libX11 / libXext / libXtst / libXrandr (no Python dependencies). `XServer` is the only class that
touches C; the capture and input logic in x11.py talks to it through a small method surface that tests replace with a fake.

Written for Iris from the X11 protocol documentation. Freefall's clients/linux (MIT) was only a reference for ideas."""
import ctypes
import ctypes.util
import threading

from .base import NotAvailableHere

ZPIXMAP = 2
ALL_PLANES = ctypes.c_ulong(-1).value
XA_STRING = 31


class XImage(ctypes.Structure):
    """Leading fields of Xlib's XImage (the function-pointer table after them is never touched here)."""
    _fields_ = [("width", ctypes.c_int), ("height", ctypes.c_int), ("xoffset", ctypes.c_int), ("format", ctypes.c_int),
                ("data", ctypes.c_void_p), ("byte_order", ctypes.c_int), ("bitmap_unit", ctypes.c_int),
                ("bitmap_bit_order", ctypes.c_int), ("bitmap_pad", ctypes.c_int), ("depth", ctypes.c_int),
                ("bytes_per_line", ctypes.c_int), ("bits_per_pixel", ctypes.c_int), ("red_mask", ctypes.c_ulong),
                ("green_mask", ctypes.c_ulong), ("blue_mask", ctypes.c_ulong)]


class XWindowAttributes(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int), ("y", ctypes.c_int), ("width", ctypes.c_int), ("height", ctypes.c_int),
                ("border_width", ctypes.c_int), ("depth", ctypes.c_int), ("visual", ctypes.c_void_p),
                ("root", ctypes.c_ulong), ("class_", ctypes.c_int), ("bit_gravity", ctypes.c_int),
                ("win_gravity", ctypes.c_int), ("backing_store", ctypes.c_int), ("backing_planes", ctypes.c_ulong),
                ("backing_pixel", ctypes.c_ulong), ("save_under", ctypes.c_int), ("colormap", ctypes.c_ulong),
                ("map_installed", ctypes.c_int), ("map_state", ctypes.c_int), ("all_event_masks", ctypes.c_long),
                ("your_event_mask", ctypes.c_long), ("do_not_propagate_mask", ctypes.c_long),
                ("override_redirect", ctypes.c_int), ("screen", ctypes.c_void_p)]


class XRRScreenResources(ctypes.Structure):
    _fields_ = [("timestamp", ctypes.c_ulong), ("configTimestamp", ctypes.c_ulong), ("ncrtc", ctypes.c_int),
                ("crtcs", ctypes.POINTER(ctypes.c_ulong)), ("noutput", ctypes.c_int),
                ("outputs", ctypes.POINTER(ctypes.c_ulong)), ("nmode", ctypes.c_int), ("modes", ctypes.c_void_p)]


class XRRCrtcInfo(ctypes.Structure):
    _fields_ = [("timestamp", ctypes.c_ulong), ("x", ctypes.c_int), ("y", ctypes.c_int), ("width", ctypes.c_uint),
                ("height", ctypes.c_uint), ("mode", ctypes.c_ulong), ("rotation", ctypes.c_ushort),
                ("noutput", ctypes.c_int), ("outputs", ctypes.POINTER(ctypes.c_ulong)),
                ("rotations", ctypes.c_ushort), ("npossible", ctypes.c_int),
                ("possible", ctypes.POINTER(ctypes.c_ulong))]


class XRROutputInfo(ctypes.Structure):
    _fields_ = [("timestamp", ctypes.c_ulong), ("crtc", ctypes.c_ulong), ("name", ctypes.c_char_p),
                ("nameLen", ctypes.c_int), ("mm_width", ctypes.c_ulong), ("mm_height", ctypes.c_ulong),
                ("connection", ctypes.c_ushort), ("subpixel_order", ctypes.c_ushort), ("ncrtc", ctypes.c_int),
                ("crtcs", ctypes.POINTER(ctypes.c_ulong)), ("nclone", ctypes.c_int),
                ("clones", ctypes.POINTER(ctypes.c_ulong)), ("nmode", ctypes.c_int), ("npreferred", ctypes.c_int),
                ("modes", ctypes.POINTER(ctypes.c_ulong))]


_ERRORS = []  # X protocol errors seen by our handler (Xlib's default handler would exit the whole process)
_ERROR_EVENT = None  # keeps the ctypes callback alive


def _install_error_handler(x11):
    global _ERROR_EVENT
    if _ERROR_EVENT is not None:
        return
    handler_type = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)

    def on_error(_display, event):
        _ERRORS.append(event)
        return 0
    _ERROR_EVENT = handler_type(on_error)
    x11.XSetErrorHandler(_ERROR_EVENT)


_FALLBACK = {"X11": "libX11.so.6", "Xtst": "libXtst.so.6", "Xrandr": "libXrandr.so.2"}


def _load(name, loader=ctypes.CDLL):
    target = ctypes.util.find_library(name) or _FALLBACK[name]
    try:
        return loader(target)
    except OSError as error:
        raise NotAvailableHere(f"lib{name} is not installed ({error}); install the X11 client libraries") from None


class XServer:
    """One connection to an X11 display. Calls are serialised with a lock (Xlib connections are not free-threaded)."""

    def __init__(self, display_name):
        self.lock = threading.RLock()
        self.x11 = _load("X11")
        self.xtst = _load("Xtst")
        self.xrandr = _load("Xrandr")
        self._bind()
        self.x11.XInitThreads()
        _install_error_handler(self.x11)
        self.dpy = self.x11.XOpenDisplay(display_name.encode() if display_name else None)
        if not self.dpy:
            raise NotAvailableHere(f"Cannot open the X11 display {display_name!r} (is the X server running and allowed?)")
        self.screen = self.x11.XDefaultScreen(self.dpy)
        self.root = self.x11.XRootWindow(self.dpy, self.screen)
        event_base, error_base = ctypes.c_int(), ctypes.c_int()
        if not self.xtst.XTestQueryExtension(self.dpy, ctypes.byref(event_base), ctypes.byref(error_base),
                                             ctypes.byref(ctypes.c_int()), ctypes.byref(ctypes.c_int())):
            self.has_xtest = False
        else:
            self.has_xtest = True
        self._scratch_keycode = None

    def _bind(self):
        x, t, r = self.x11, self.xtst, self.xrandr
        vp, ul, ci = ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int

        def sig(func, res, *args):
            func.restype, func.argtypes = res, list(args)
        sig(x.XOpenDisplay, vp, ctypes.c_char_p)
        sig(x.XCloseDisplay, ci, vp)
        sig(x.XDefaultScreen, ci, vp)
        sig(x.XRootWindow, ul, vp, ci)
        sig(x.XSetErrorHandler, vp, vp)
        sig(x.XGetImage, ctypes.POINTER(XImage), vp, ul, ci, ci, ctypes.c_uint, ctypes.c_uint, ul, ci)
        sig(x.XFree, ci, vp)
        sig(x.XSync, ci, vp, ci)
        sig(x.XFlush, ci, vp)
        sig(x.XGetWindowAttributes, ci, vp, ul, ctypes.POINTER(XWindowAttributes))
        sig(x.XQueryPointer, ci, vp, ul, ctypes.POINTER(ul), ctypes.POINTER(ul), ctypes.POINTER(ci),
            ctypes.POINTER(ci), ctypes.POINTER(ci), ctypes.POINTER(ci), ctypes.POINTER(ctypes.c_uint))
        sig(x.XQueryKeymap, ci, vp, ctypes.c_char_p)
        sig(x.XStringToKeysym, ul, ctypes.c_char_p)
        sig(x.XKeysymToKeycode, ctypes.c_ubyte, vp, ul)
        sig(x.XkbKeycodeToKeysym, ul, vp, ctypes.c_ubyte, ci, ci)
        sig(x.XDisplayKeycodes, ci, vp, ctypes.POINTER(ci), ctypes.POINTER(ci))
        sig(x.XGetKeyboardMapping, ctypes.POINTER(ul), vp, ctypes.c_ubyte, ci, ctypes.POINTER(ci))
        sig(x.XChangeKeyboardMapping, ci, vp, ci, ci, ctypes.POINTER(ul), ci)
        sig(x.XInternAtom, ul, vp, ctypes.c_char_p, ci)
        sig(x.XGetWindowProperty, ci, vp, ul, ul, ctypes.c_long, ctypes.c_long, ci, ul, ctypes.POINTER(ul),
            ctypes.POINTER(ci), ctypes.POINTER(ul), ctypes.POINTER(ul), ctypes.POINTER(ctypes.c_void_p))
        sig(x.XInitThreads, ci)
        sig(t.XTestQueryExtension, ci, vp, ctypes.POINTER(ci), ctypes.POINTER(ci), ctypes.POINTER(ci),
            ctypes.POINTER(ci))
        sig(t.XTestFakeMotionEvent, ci, vp, ci, ci, ci, ul)
        sig(t.XTestFakeButtonEvent, ci, vp, ctypes.c_uint, ci, ul)
        sig(t.XTestFakeKeyEvent, ci, vp, ctypes.c_uint, ci, ul)
        sig(r.XRRGetScreenResourcesCurrent, ctypes.POINTER(XRRScreenResources), vp, ul)
        sig(r.XRRFreeScreenResources, None, ctypes.POINTER(XRRScreenResources))
        sig(r.XRRGetCrtcInfo, ctypes.POINTER(XRRCrtcInfo), vp, ctypes.POINTER(XRRScreenResources), ul)
        sig(r.XRRFreeCrtcInfo, None, ctypes.POINTER(XRRCrtcInfo))
        sig(r.XRRGetOutputInfo, ctypes.POINTER(XRROutputInfo), vp, ctypes.POINTER(XRRScreenResources), ul)
        sig(r.XRRFreeOutputInfo, None, ctypes.POINTER(XRROutputInfo))
        sig(r.XRRGetOutputPrimary, ul, vp, ul)

    def close(self):
        with self.lock:
            if self.dpy:
                self.x11.XCloseDisplay(self.dpy)
                self.dpy = None

    # -- geometry -----------------------------------------------------------------------------------------------
    def root_size(self):
        attrs = XWindowAttributes()
        with self.lock:
            self.x11.XGetWindowAttributes(self.dpy, self.root, ctypes.byref(attrs))
        return attrs.width, attrs.height

    def monitors(self):
        """[{"name", "x", "y", "width", "height", "primary"}] from RandR; [] if RandR reports nothing."""
        found = []
        with self.lock:
            resources = self.xrandr.XRRGetScreenResourcesCurrent(self.dpy, self.root)
            if not resources:
                return found
            try:
                primary = self.xrandr.XRRGetOutputPrimary(self.dpy, self.root)
                for index in range(resources.contents.noutput):
                    output = resources.contents.outputs[index]
                    info = self.xrandr.XRRGetOutputInfo(self.dpy, resources, output)
                    if not info:
                        continue
                    try:
                        if info.contents.connection != 0 or not info.contents.crtc:  # 0 = RR_Connected
                            continue
                        crtc = self.xrandr.XRRGetCrtcInfo(self.dpy, resources, info.contents.crtc)
                        if not crtc:
                            continue
                        try:
                            if crtc.contents.width and crtc.contents.height:
                                found.append({"name": (info.contents.name or b"").decode("ascii", "replace"),
                                              "x": crtc.contents.x, "y": crtc.contents.y,
                                              "width": crtc.contents.width, "height": crtc.contents.height,
                                              "primary": output == primary})
                        finally:
                            self.xrandr.XRRFreeCrtcInfo(crtc)
                    finally:
                        self.xrandr.XRRFreeOutputInfo(info)
            finally:
                self.xrandr.XRRFreeScreenResources(resources)
        return found

    # -- capture ------------------------------------------------------------------------------------------------
    def get_image(self, x, y, width, height):
        """(raw bytes, bytes_per_line, bits_per_pixel, (red, green, blue masks), byte_order) of a root-window rectangle."""
        with self.lock:
            del _ERRORS[:]
            image = self.x11.XGetImage(self.dpy, self.root, x, y, width, height, ALL_PLANES, ZPIXMAP)
            self.x11.XSync(self.dpy, 0)
            if not image or _ERRORS:
                if image:
                    self._free_image(image)
                raise NotAvailableHere("The X server refused the screen grab (BadMatch: rectangle outside the screen?)")
            try:
                info = image.contents
                raw = ctypes.string_at(info.data, info.bytes_per_line * info.height)
                return (raw, info.bytes_per_line, info.bits_per_pixel,
                        (info.red_mask, info.green_mask, info.blue_mask), info.byte_order)
            finally:
                self._free_image(image)

    def _free_image(self, image):
        # XDestroyImage is a macro over the image's own function table: it frees the pixel data, then the struct.
        if image.contents.data:
            self.x11.XFree(image.contents.data)
        self.x11.XFree(ctypes.cast(image, ctypes.c_void_p))

    # -- pointer / keyboard state -------------------------------------------------------------------------------
    def query_pointer(self):
        """(x, y, modifier-and-button mask) of the real pointer, root coordinates."""
        root_ret, child_ret = ctypes.c_ulong(), ctypes.c_ulong()
        rx, ry, wx, wy, mask = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_uint()
        with self.lock:
            self.x11.XQueryPointer(self.dpy, self.root, ctypes.byref(root_ret), ctypes.byref(child_ret), ctypes.byref(rx),
                                   ctypes.byref(ry), ctypes.byref(wx), ctypes.byref(wy), ctypes.byref(mask))
        return rx.value, ry.value, mask.value

    def keys_down(self):
        """Keycodes currently held (from the server's key map)."""
        vector = ctypes.create_string_buffer(32)
        with self.lock:
            self.x11.XQueryKeymap(self.dpy, vector)
        return [byte * 8 + bit for byte, value in enumerate(vector.raw) for bit in range(8) if value & (1 << bit)]

    # -- synthesis (XTest) --------------------------------------------------------------------------------------
    def _need_xtest(self):
        if not self.has_xtest:
            raise NotAvailableHere("The X server has no XTEST extension, so input cannot be synthesised")

    def fake_motion(self, x, y):
        self._need_xtest()
        with self.lock:
            self.xtst.XTestFakeMotionEvent(self.dpy, self.screen, int(x), int(y), 0)
            self.x11.XFlush(self.dpy)

    def fake_button(self, button, press):
        self._need_xtest()
        with self.lock:
            self.xtst.XTestFakeButtonEvent(self.dpy, int(button), 1 if press else 0, 0)
            self.x11.XFlush(self.dpy)

    def fake_key(self, keycode, press):
        self._need_xtest()
        with self.lock:
            self.xtst.XTestFakeKeyEvent(self.dpy, int(keycode), 1 if press else 0, 0)
            self.x11.XFlush(self.dpy)

    def sync(self):
        with self.lock:
            self.x11.XSync(self.dpy, 0)

    # -- keysyms ------------------------------------------------------------------------------------------------
    def keysym_from_name(self, name):
        with self.lock:
            return int(self.x11.XStringToKeysym(name.encode()))

    def keycode_for(self, keysym):
        """(keycode, needs_shift) for a keysym. A keysym no key carries (most Unicode) is put on a scratch keycode."""
        with self.lock:
            code = int(self.x11.XKeysymToKeycode(self.dpy, keysym))
            if code and code != self._scratch_keycode:  # Xlib's keymap cache can be stale for the scratch key: always rewrite it
                level0 = int(self.x11.XkbKeycodeToKeysym(self.dpy, code, 0, 0))
                level1 = int(self.x11.XkbKeycodeToKeysym(self.dpy, code, 0, 1))
                if level0 == keysym:
                    return code, False
                if level1 == keysym:
                    return code, True
            return self._remap_scratch(keysym), False

    def _remap_scratch(self, keysym):
        low, high = ctypes.c_int(), ctypes.c_int()
        self.x11.XDisplayKeycodes(self.dpy, ctypes.byref(low), ctypes.byref(high))
        per = ctypes.c_int()
        mapping = self.x11.XGetKeyboardMapping(self.dpy, low.value, high.value - low.value + 1, ctypes.byref(per))
        try:
            if self._scratch_keycode is None:
                for offset in range(high.value - low.value, -1, -1):  # the highest keycode with no keysyms at all
                    row = [mapping[offset * per.value + i] for i in range(per.value)]
                    if not any(row):
                        self._scratch_keycode = low.value + offset
                        break
            if self._scratch_keycode is None:
                raise NotAvailableHere("No free keycode to type this character with")
        finally:
            self.x11.XFree(ctypes.cast(mapping, ctypes.c_void_p))
        row = (ctypes.c_ulong * per.value)(*([keysym] * per.value))
        self.x11.XChangeKeyboardMapping(self.dpy, self._scratch_keycode, per.value, row, 1)
        self.x11.XSync(self.dpy, 0)
        return self._scratch_keycode

    # -- window title (EWMH) ------------------------------------------------------------------------------------
    def _property(self, window, name, kind):
        atom = self.x11.XInternAtom(self.dpy, name.encode(), 1)
        if not atom:
            return None
        actual, fmt, count, after, data = ctypes.c_ulong(), ctypes.c_int(), ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_void_p()
        status = self.x11.XGetWindowProperty(self.dpy, window, atom, 0, 1024, 0, kind, ctypes.byref(actual), ctypes.byref(fmt),
                                             ctypes.byref(count), ctypes.byref(after), ctypes.byref(data))
        if status != 0 or not data.value:
            return None
        try:
            if fmt.value == 32 and count.value:
                return ctypes.cast(data, ctypes.POINTER(ctypes.c_ulong))[0]
            if fmt.value == 8:
                return ctypes.string_at(data.value, count.value)
            return None
        finally:
            self.x11.XFree(data)

    def active_window_title(self):
        """Title of the focused top-level window from _NET_ACTIVE_WINDOW / _NET_WM_NAME ("" when there is no window manager)."""
        with self.lock:
            window = self._property(self.root, "_NET_ACTIVE_WINDOW", 33)  # XA_WINDOW
            if not window:
                return ""
            utf8 = self.x11.XInternAtom(self.dpy, b"UTF8_STRING", 0)
            title = self._property(window, "_NET_WM_NAME", utf8) or self._property(window, "WM_NAME", XA_STRING)
        return title.decode("utf-8", "replace") if isinstance(title, bytes) else ""
