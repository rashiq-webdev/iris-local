"""xdg-desktop-portal transport and consent session for Wayland (docs/linux/WAYLAND_DESIGN.md).

Optional dependency: jeepney (MIT, pure Python). Absent => NotAvailableHere. Nothing here is imported unless the flag
linux_wayland is on and the session is Wayland.

Consent is the portal's own dialog: Iris only sends the requests and waits. It never answers, skips or auto-accepts that
dialog. The only thing stored is the portal's restore token (owner-only file in the Iris data dir, removable with
`revoke_permission()`); it is never logged, never put in an error message and never returned in a result.

All transport goes through a `bus` object with two methods, so the protocol logic is tested against a fake portal:
  request(interface, method, signature, args, options, timeout) -> (response_code, results)   # the portal Request/Response pattern
  call(interface, method, signature, body, timeout) -> reply body                              # plain method call
`options` / variant values use jeepney's convention: {"name": ("u", 3)}.
"""
import json
import os
import re
import threading
import uuid

from .base import NotAvailableHere

PORTAL_NAME, PORTAL_PATH = "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop"
SCREENCAST = "org.freedesktop.portal.ScreenCast"
REMOTE = "org.freedesktop.portal.RemoteDesktop"
SCREENSHOT = "org.freedesktop.portal.Screenshot"
SESSION = "org.freedesktop.portal.Session"
TOKEN_FILE = "wayland_portal_token.json"
DIALOG_TIMEOUT = 180.0   # the owner has this long to answer the compositor's dialog
CALL_TIMEOUT = 5.0
SOURCE_MONITOR, SOURCE_WINDOW = 1, 2
DEVICE_KEYBOARD, DEVICE_POINTER = 1, 2
CURSOR_EMBEDDED = 2
PERSIST_UNTIL_REVOKED = 2
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_\-]{1,200}$")


class PortalError(NotAvailableHere):
    """The portal refused, was cancelled, is missing or went away. Always fail closed."""


# -- restore token -----------------------------------------------------------------------------------------------------
class TokenStore:
    """The portal restore token, one small owner-only (0600) JSON file. Never logged."""

    def __init__(self, path=None):
        self._path = path

    @property
    def path(self):
        if self._path is not None:
            return self._path
        from ..data_root import data_root
        return data_root() / TOKEN_FILE

    def load(self):
        try:
            value = json.loads(self.path.read_text(encoding="utf-8")).get("restore_token")
        except (OSError, ValueError, AttributeError):
            return None
        return value if isinstance(value, str) and _TOKEN_RE.match(value) else None

    def save(self, token):
        if not isinstance(token, str) or not _TOKEN_RE.match(token):
            return False  # unexpected shape: do not keep it
        path = self.path
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(path.name + ".tmp")
            descriptor = os.open(str(temporary), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(json.dumps({"restore_token": token}))
            try:
                os.chmod(str(temporary), 0o600)
            except OSError:
                pass
            os.replace(str(temporary), str(path))
            return True
        except OSError:
            return False

    def clear(self):
        try:
            self.path.unlink()
            return True
        except FileNotFoundError:
            return False
        except OSError:
            return False


_live = []
_live_lock = threading.Lock()


def revoke_permission(store=None):
    """Forget the stored restore token and close any live portal session. The compositor will ask the owner again next time.
    (The owner can also revoke from the desktop's own privacy settings; this is Iris's side.) Returns what it did."""
    with _live_lock:
        sessions = list(_live)
    for session in sessions:
        session.close()
    return {"token_removed": (store or TokenStore()).clear(), "sessions_closed": len(sessions)}


# -- protocol --------------------------------------------------------------------------------------------------------------
def _plain(value):
    """Unwrap one jeepney variant ('sig', value); plain values pass through (so fakes may return plain data)."""
    if isinstance(value, tuple) and len(value) == 2 and isinstance(value[0], str) and value[0][:1] in "sobiuxtydhagv({":
        return value[1]
    return value


def _token(prefix):
    return f"{prefix}{uuid.uuid4().hex[:12]}"


class PortalSession:
    """One user-consented ScreenCast (+ RemoteDesktop) session. `start()` shows the compositor's dialog (unless a valid restore
    token lets the portal skip it) and fills `streams`. With `want_input` the session is a RemoteDesktop session that also
    carries the ScreenCast streams, as the portal requires for absolute pointer motion."""

    def __init__(self, bus, store=None, want_input=True):
        self.bus, self.store, self.want_input = bus, store or TokenStore(), want_input
        self.handle = None
        self.streams = []   # [{"node": int, "x": int|None, "y": int|None, "width": int|None, "height": int|None}]
        self.devices = 0
        self.alive = False
        self._lock = threading.Lock()

    @staticmethod
    def _ok(code, what):
        if code == 0:
            return
        if code == 1:
            raise PortalError(f"Permission was not granted: {what} was cancelled at the desktop's dialog")
        raise PortalError(f"The desktop portal ended {what} ({code})")

    def start(self):
        with self._lock:
            if self.alive:
                return self
            try:
                self._start()
            except PortalError:
                self._abort()
                raise
            except NotAvailableHere:
                self._abort()
                raise
            except Exception as problem:  # noqa: BLE001 - fail closed on anything, never echo details that might hold a token
                self._abort()
                raise PortalError(f"The desktop portal could not start a session ({type(problem).__name__})") from None
            with _live_lock:
                _live.append(self)
            return self

    def _abort(self):
        handle, self.handle, self.alive = self.handle, None, False
        if handle:
            try:
                self.bus.call(SESSION, "Close", "", (), CALL_TIMEOUT, path=handle)
            except Exception:  # noqa: BLE001
                pass

    def _start(self):
        interface = REMOTE if self.want_input else SCREENCAST
        code, results = self.bus.request(interface, "CreateSession", "", (),
                                         {"session_handle_token": ("s", _token("iris_s"))}, CALL_TIMEOUT * 2)
        self._ok(code, "creating the session")
        handle = _plain(results.get("session_handle"))
        if not isinstance(handle, str) or not handle.startswith("/org/freedesktop/portal/desktop/session/"):
            raise PortalError("The desktop portal did not return a session")
        self.handle = handle
        saved = self.store.load()

        def persist(options):
            options["persist_mode"] = ("u", PERSIST_UNTIL_REVOKED)
            if saved:
                options["restore_token"] = ("s", saved)
            return options

        sources = {"types": ("u", SOURCE_MONITOR | SOURCE_WINDOW), "multiple": ("b", True),
                   "cursor_mode": ("u", CURSOR_EMBEDDED)}
        code, _ = self.bus.request(SCREENCAST, "SelectSources", "o", (handle,),
                                   sources if self.want_input else persist(sources), CALL_TIMEOUT * 2)
        self._ok(code, "choosing sources")
        if self.want_input:
            code, _ = self.bus.request(REMOTE, "SelectDevices", "o", (handle,),
                                       persist({"types": ("u", DEVICE_KEYBOARD | DEVICE_POINTER)}), CALL_TIMEOUT * 2)
            self._ok(code, "choosing devices")
        code, results = self.bus.request(interface, "Start", "os", (handle, ""), {}, DIALOG_TIMEOUT)
        self._ok(code, "the permission request")
        self.streams = self._parse_streams(_plain(results.get("streams")) or [])
        self.devices = int(_plain(results.get("devices")) or 0)
        if not self.streams:
            raise PortalError("The desktop portal granted no screen to use")
        if self.want_input and not (self.devices & DEVICE_POINTER and self.devices & DEVICE_KEYBOARD):
            raise PortalError("The owner did not allow both keyboard and pointer control")
        token = _plain(results.get("restore_token"))
        if token:
            self.store.save(token)
        self.alive = True

    @staticmethod
    def _parse_streams(raw):
        streams = []
        for item in raw:
            node, props = item[0], {k: _plain(v) for k, v in dict(item[1]).items()}
            position, size = props.get("position"), props.get("size")
            streams.append({"node": int(node),
                            "x": int(position[0]) if position else None, "y": int(position[1]) if position else None,
                            "width": int(size[0]) if size else None, "height": int(size[1]) if size else None})
        return streams

    def close(self):
        with self._lock:
            was_alive = self.alive
            self._abort()
        with _live_lock:
            if self in _live:
                _live.remove(self)
        return was_alive

    def open_pipewire_remote(self):
        """The PipeWire fd for this session's streams (OpenPipeWireRemote). Frames are not read from it yet (see
        docs/linux/WAYLAND_DESIGN.md); the caller owns, and must close, the returned fd. Not verified on a real compositor."""
        if not self.alive:
            raise PortalError("Permission withdrawn or no session")
        try:
            body = self.bus.call(SCREENCAST, "OpenPipeWireRemote", "oa{sv}", (self.handle, {}), CALL_TIMEOUT)
        except Exception:  # noqa: BLE001
            self.alive = False
            raise PortalError("The desktop portal did not open the screen stream") from None
        fd = body[0] if body else None
        return fd.to_raw_fd() if hasattr(fd, "to_raw_fd") else fd

    def notify(self, method, signature, *args):
        """One RemoteDesktop Notify* call. A failure means the session or permission is gone: the session is marked dead."""
        if not self.alive:
            raise PortalError("Permission withdrawn: the remote-control session is closed")
        try:
            self.bus.call(REMOTE, method, "oa{sv}" + signature, (self.handle, {}) + args, CALL_TIMEOUT)
        except Exception:  # noqa: BLE001
            self.alive = False
            raise PortalError("Permission withdrawn: the desktop closed the remote-control session") from None


# -- jeepney transport -----------------------------------------------------------------------------------------------------
class JeepneyBus:
    """The real bus over jeepney (blocking). Opens the session bus lazily; any failure becomes NotAvailableHere."""

    def __init__(self, connect=None):
        self._connect, self._conn, self._lock = connect, None, threading.RLock()

    def _connection(self):
        if self._conn is None:
            try:
                if self._connect is not None:
                    self._conn = self._connect()
                else:
                    from jeepney.io.blocking import open_dbus_connection
                    self._conn = open_dbus_connection(bus="SESSION", enable_fds=True)
            except ImportError:
                raise NotAvailableHere("Wayland screen and input need the optional 'jeepney' package, which is not installed") from None
            except Exception:  # noqa: BLE001
                raise NotAvailableHere("No D-Bus session bus is reachable, so the desktop portal cannot be used") from None
        return self._conn

    @staticmethod
    def _error_name(reply):
        return str(reply.header.fields.get(4, "D-Bus error"))

    def call(self, interface, method, signature, body, timeout, path=None):
        from jeepney import DBusAddress, MessageType, new_method_call
        with self._lock:
            conn = self._connection()
            address = DBusAddress(path or PORTAL_PATH, bus_name=PORTAL_NAME, interface=interface)
            try:
                reply = conn.send_and_get_reply(new_method_call(address, method, signature, tuple(body)), timeout=timeout)
            except TimeoutError:
                raise PortalError("The desktop portal did not answer in time") from None
            if reply.header.message_type == MessageType.error:
                name = self._error_name(reply)
                if "ServiceUnknown" in name or "NameHasNoOwner" in name or "NotFound" in name:
                    raise PortalError("No xdg-desktop-portal is running in this session")
                raise PortalError(f"The desktop portal refused the request ({name.rsplit('.', 1)[-1]})")
            return reply.body

    def request(self, interface, method, signature, args, options, timeout):
        from jeepney import DBusAddress, MatchRule, MessageType, new_method_call
        from jeepney.bus_messages import message_bus
        from jeepney.io.blocking import Proxy
        with self._lock:
            conn = self._connection()
            token = _token("iris_r")
            options = dict(options, handle_token=("s", token))
            sender = (conn.unique_name or "").lstrip(":").replace(".", "_")
            request_path = f"/org/freedesktop/portal/desktop/request/{sender}/{token}"
            rule = MatchRule(type="signal", interface="org.freedesktop.portal.Request", member="Response", path=request_path)
            try:
                Proxy(message_bus, conn).AddMatch(rule)  # before the call: the Response can arrive instantly
                with conn.filter(rule) as matches:
                    address = DBusAddress(PORTAL_PATH, bus_name=PORTAL_NAME, interface=interface)
                    reply = conn.send_and_get_reply(
                        new_method_call(address, method, signature + "a{sv}", tuple(args) + (options,)), timeout=CALL_TIMEOUT)
                    if reply.header.message_type == MessageType.error:
                        name = self._error_name(reply)
                        if "ServiceUnknown" in name or "NameHasNoOwner" in name or "NotFound" in name:
                            raise PortalError("No xdg-desktop-portal is running in this session")
                        raise PortalError(f"The desktop portal refused the request ({name.rsplit('.', 1)[-1]})")
                    signal = conn.recv_until_filtered(matches, timeout=timeout)
            except TimeoutError:
                raise PortalError("The desktop portal did not answer in time (no response to the permission request)") from None
            code, results = signal.body
            return int(code), dict(results)
