"""Real AT-SPI source: D-Bus calls to the accessibility bus. Optional dependency: jeepney (MIT, pure Python).

`DbusSource(call)` takes one function `call(bus, path, interface, method, signature, body) -> tuple` (the reply body), so
the parsing is testable without a bus; `open_source()` builds it over jeepney and raises NotAvailableHere if jeepney or the
bus is missing. Not verified against a real AT-SPI bus yet (needs a desktop session)."""
from .base import NotAvailableHere

REGISTRY, ROOT = "org.a11y.atspi.Registry", "/org/a11y/atspi/accessible/root"
ACCESSIBLE, COMPONENT = "org.a11y.atspi.Accessible", "org.a11y.atspi.Component"
ACTION, EDITABLE, TEXT = "org.a11y.atspi.Action", "org.a11y.atspi.EditableText", "org.a11y.atspi.Text"
PROPS = "org.freedesktop.DBus.Properties"
COORD_SCREEN = 0


def _flat(body):
    """Reply bodies come as tuples, sometimes with the real value wrapped one level (struct, variant)."""
    while isinstance(body, (tuple, list)) and len(body) == 1:
        body = body[0]
    return body


class DbusSource:
    def __init__(self, call):
        self._call = call

    def _refs(self, bus, path):
        body = self._call(bus, path, ACCESSIBLE, "GetChildren", "", ())
        kids = body[0] if body and isinstance(body[0], (list, tuple)) else ()
        return [(str(b), str(p)) for b, p in kids]

    def apps(self):
        return self._refs(REGISTRY, ROOT)

    def children(self, ref):
        return self._refs(*ref)

    def _prop(self, ref, name, default=""):
        try:
            value = _flat(self._call(ref[0], ref[1], PROPS, "Get", "ss", (ACCESSIBLE, name)))
            return value[1] if isinstance(value, (tuple, list)) and len(value) == 2 and isinstance(value[0], str) \
                and len(value[0]) <= 2 else value
        except Exception:  # noqa: BLE001 - optional property
            return default

    def info(self, ref):
        b, p = ref
        interfaces = list(self._call(b, p, ACCESSIBLE, "GetInterfaces", "", ())[0])
        extents = None
        if COMPONENT in interfaces:
            try:
                box = _flat(self._call(b, p, COMPONENT, "GetExtents", "u", (COORD_SCREEN,)))
                extents = tuple(int(v) for v in box)
                if len(extents) != 4:
                    extents = None
            except Exception:  # noqa: BLE001
                extents = None
        return {"role": int(_flat(self._call(b, p, ACCESSIBLE, "GetRole", "", ()))),
                "role_name": str(_flat(self._call(b, p, ACCESSIBLE, "GetRoleName", "", ()))),
                "name": str(self._prop(ref, "Name")),
                "states": [int(v) for v in self._call(b, p, ACCESSIBLE, "GetState", "", ())[0]],
                "interfaces": interfaces, "extents": extents}

    def actions(self, ref):
        body = self._call(ref[0], ref[1], ACTION, "GetActions", "", ())
        return [str(a[0]) for a in (body[0] if body else ())]

    def do_action(self, ref, index):
        return bool(_flat(self._call(ref[0], ref[1], ACTION, "DoAction", "i", (int(index),))))

    def grab_focus(self, ref):
        return bool(_flat(self._call(ref[0], ref[1], COMPONENT, "GrabFocus", "", ())))

    def _text_prop(self, ref, name, default):
        try:
            value = _flat(self._call(ref[0], ref[1], PROPS, "Get", "ss", (TEXT, name)))
            return int(value[1] if isinstance(value, (tuple, list)) else value)
        except Exception:  # noqa: BLE001 - optional property
            return default

    def insert_text(self, ref, text):
        position = self._text_prop(ref, "CaretOffset", -1)
        if position < 0:
            position = self._text_prop(ref, "CharacterCount", 0)
        return bool(_flat(self._call(ref[0], ref[1], EDITABLE, "InsertText", "isi", (position, text, len(text)))))


def _jeepney_call():
    try:
        from jeepney import DBusAddress, MessageType, new_method_call
        from jeepney.io.blocking import open_dbus_connection
    except ImportError:
        raise NotAvailableHere("AT-SPI needs the optional 'jeepney' package, which is not installed") from None
    session = open_dbus_connection(bus="SESSION")

    def send(bus, path, interface, method, signature, body, connection=None):
        message = new_method_call(DBusAddress(path, bus_name=bus, interface=interface), method, signature, body)
        reply = (connection or session).send_and_get_reply(message, timeout=1.5)
        if reply.header.message_type == MessageType.error:
            raise OSError(f"{reply.header.fields.get(4, 'D-Bus error')}")
        return reply.body

    try:  # toolkits such as GTK4 and Qt only expose their trees once an assistive technology is announced
        send("org.a11y.Bus", "/org/a11y/bus", PROPS, "Set", "ssv", ("org.a11y.Status", "IsEnabled", ("b", True)),
             session)
    except Exception:  # noqa: BLE001 - best effort
        pass
    address = send("org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress", "", (), session)[0]
    accessibility = open_dbus_connection(bus=address)
    return lambda *args: send(*args, connection=accessibility)


def open_source():
    return DbusSource(_jeepney_call())
