import unittest
from unittest import mock

from jarvis_core import desktop_platform as desktop
from jarvis_core.desktop_platform import NotAvailableHere, atspi, atspi_dbus

SHOWING, ENABLED, ACTIVE, EDITABLE = 1 << 25, 1 << 8, 1 << 1, 1 << 7
WORD0 = ENABLED | EDITABLE  # states 0..31 live in word 0; SHOWING (25) is also in word 0
FRAME = (0, 0, 800, 600)


def node(role_name, name="", box=(10, 10, 80, 20), role=0, states=SHOWING | ENABLED, interfaces=("org.a11y.atspi.Component",),
         actions=(), children=()):
    return {"role": role, "role_name": role_name, "name": name, "states": [states], "interfaces": list(interfaces),
            "extents": box, "actions": list(actions), "children": list(children)}


class FakeSource:
    """A scripted registry: refs are keys of `tree`. Records what was done to which ref."""

    def __init__(self, tree, fail=None):
        self.tree, self.fail, self.log, self.reads = tree, fail, [], []

    def _n(self, ref):
        if self.fail:
            raise OSError(self.fail)
        return self.tree[ref]

    def apps(self):
        return self._n("root")["children"]

    def children(self, ref):
        return self._n(ref)["children"]

    def info(self, ref):
        self.reads.append(ref)
        n = self._n(ref)
        return {k: n[k] for k in ("role", "role_name", "name", "states", "interfaces", "extents")}

    def actions(self, ref):
        return self._n(ref)["actions"]

    def do_action(self, ref, index):
        self.log.append(("do", ref, index))
        return True

    def grab_focus(self, ref):
        self.log.append(("focus", ref))
        return True

    def insert_text(self, ref, text):
        self.log.append(("insert", ref, text))
        return True


def desktop_tree():
    return {
        "root": node("application", children=["app1", "app2"]),
        "app1": node("application", "Editor", children=["win1"]),
        "win1": node("frame", "Notes", box=FRAME, states=SHOWING | ENABLED | ACTIVE, children=[
            "save", "pw", "box", "label", "hidden", "off", "outside", "panel"]),
        "save": node("push button", "Save", actions=["press"]),
        "pw": node("password text", "Secret", role=40, interfaces=["org.a11y.atspi.EditableText"], states=SHOWING | ENABLED | EDITABLE),
        "box": node("entry", "Title", interfaces=["org.a11y.atspi.Component", "org.a11y.atspi.EditableText"],
                    states=SHOWING | ENABLED | EDITABLE, box=(10, 40, 200, 20)),
        "label": node("label", "Just text"),
        "hidden": node("push button", "Ghost", states=ENABLED, actions=["press"]),
        "off": node("push button", "Disabled", states=SHOWING, actions=["press"]),
        "outside": node("push button", "Scrolled away", box=(10, 900, 80, 20), actions=["press"]),
        "panel": node("panel", "", children=["nested", "renamed_pw"]),
        "nested": node("check box", "Remember", box=(10, 70, 80, 20), actions=["toggle"]),
        "renamed_pw": node("password text", "x", role=0, interfaces=[]),  # translated role: name check still hides it
        "app2": node("application", "Other", children=["win2"]),
        "win2": node("frame", "Background", box=FRAME, states=SHOWING | ENABLED, children=["bg"]),
        "bg": node("push button", "Background button", actions=["click"]),
    }


def make(tree=None, fail=None):
    source = FakeSource(tree or desktop_tree(), fail)
    return atspi.AtspiElements(lambda: source), source


class Listing(unittest.TestCase):
    def test_lists_actionable_elements_of_focused_app_numbered(self):
        elements, _ = make()
        result = elements.elements()
        self.assertEqual(result["window"], "Notes")
        self.assertEqual(result["process"], "Editor")
        names = [(r["n"], r["type"], r["name"]) for r in result["elements"]]
        self.assertEqual(names, [(1, "push button", "Save"), (2, "entry", "Title"), (3, "check box", "Remember")])
        self.assertEqual(result["elements"][0]["bounds"], [10, 10, 80, 20])

    def test_password_never_listed_read_or_walked(self):
        elements, source = make()
        text = repr(elements.elements())
        self.assertNotIn("Secret", text)
        self.assertNotIn("pw", [r for r in source.log])
        self.assertEqual(len(elements.elements()["elements"]), 3)  # renamed password field also hidden

    def test_password_under_a_password_node_not_walked(self):
        tree = desktop_tree()
        tree["pw"]["children"] = ["inner"]
        tree["inner"] = node("push button", "Reveal", actions=["press"])
        elements, source = make(tree)
        self.assertNotIn("Reveal", repr(elements.elements()))
        self.assertNotIn("inner", source.reads)

    def test_other_window_by_name_and_filter(self):
        elements, _ = make()
        self.assertEqual([r["name"] for r in elements.elements(window="background")["elements"]], ["Background button"])
        self.assertEqual([r["name"] for r in elements.elements(contains="rem")["elements"]], ["Remember"])

    def test_no_active_window(self):
        tree = desktop_tree()
        tree["win1"]["states"] = [SHOWING | ENABLED]
        with self.assertRaises(LookupError):
            make(tree)[0].elements()

    def test_list_windows(self):
        rows = make()[0].list_windows()
        self.assertEqual([(r["title"], r["active"]) for r in rows], [("Notes", True), ("Background", False)])
        self.assertEqual(len(make()[0].list_windows("back")), 1)


class Acting(unittest.TestCase):
    def test_press_uses_action_interface_only(self):
        elements, source = make()
        elements.elements()
        result = elements.act(1)
        self.assertEqual(result["action"], "press")
        self.assertEqual(source.log, [("do", "save", 0)])

    def test_type_focuses_then_inserts(self):
        elements, source = make()
        elements.elements()
        elements.act(2, text="hello")
        self.assertEqual(source.log, [("focus", "box"), ("insert", "box", "hello")])

    def test_type_into_button_refused(self):
        elements, source = make()
        elements.elements()
        with self.assertRaises(NotAvailableHere):
            elements.act(1, text="x")
        self.assertEqual(source.log, [])

    def test_submit_and_pointer_gestures_fail_closed(self):
        elements, source = make()
        elements.elements()
        for kwargs in ({"action": "double"}, {"action": "right"}, {"text": "x", "submit": True}):
            with self.assertRaises(NotAvailableHere):
                elements.act(2, **kwargs)
        self.assertEqual(source.log, [])

    def test_recheck_changed_name_geometry_or_hidden(self):
        for change in ({"name": "Delete everything"}, {"extents": (50, 50, 80, 20)}, {"role_name": "link"}, {"states": [ENABLED]}):
            elements, source = make()
            elements.elements()
            source.tree["save"].update(change)
            with self.assertRaises(LookupError, msg=str(change)):
                elements.act(1)
            self.assertEqual(source.log, [])

    def test_recheck_becomes_password(self):
        elements, source = make()
        elements.elements()
        source.tree["box"]["role"] = 40
        with self.assertRaises(PermissionError):
            elements.act(2, text="x")
        self.assertEqual(source.log, [])

    def test_disabled_after_listing(self):
        elements, source = make()
        elements.elements()
        source.tree["save"]["states"] = [SHOWING]
        with self.assertRaises(LookupError):
            elements.act(1)

    def test_bad_numbers(self):
        elements, _ = make()
        with self.assertRaises(LookupError):
            elements.act(1)
        elements.elements()
        for n in (0, 4, 99):
            with self.assertRaises(LookupError):
                elements.act(n)

    def test_unknown_first_action_is_not_pressed(self):
        tree = desktop_tree()
        tree["save"]["actions"] = ["delete", "expand or contract"]
        elements, source = make(tree)
        elements.elements()
        with self.assertRaises(NotAvailableHere):
            elements.act(1)
        self.assertEqual(source.log, [])


class FailClosed(unittest.TestCase):
    def test_bus_error_everywhere_is_not_available(self):
        elements, _ = make(fail="boom")
        for call in (elements.elements, elements.list_windows, lambda: elements.act(1)):
            with self.assertRaises((NotAvailableHere, LookupError)):
                call()
        with self.assertRaises(NotAvailableHere):
            elements.elements()

    def test_error_during_act_is_not_available(self):
        elements, source = make()
        elements.elements()
        source.fail = "gone"
        with self.assertRaises(NotAvailableHere):
            elements.act(1)

    def test_connect_failure_is_not_available(self):
        def boom():
            raise ConnectionRefusedError("no bus")
        with self.assertRaises(NotAvailableHere):
            atspi.AtspiElements(boom).elements()


class Wiring(unittest.TestCase):
    def test_flag_off_is_stub(self):
        with self.assertRaises(NotAvailableHere) as caught:
            desktop.get_platform("linux", flags={}).elements.elements()
        self.assertIn("linux_a11y", str(caught.exception))

    def test_flag_on_uses_atspi_and_opens_bus_lazily(self):
        platform = desktop.get_platform("linux", flags={"linux_a11y": True})
        self.assertIsInstance(platform.elements, atspi.AtspiElements)
        with mock.patch.object(atspi_dbus, "open_source", side_effect=NotAvailableHere("no bus")):
            with self.assertRaises(NotAvailableHere):
                platform.elements.elements()


class DbusParsing(unittest.TestCase):
    """DbusSource over a scripted call(): checks which interfaces and methods are used and how replies are read."""

    def make(self):
        calls = []

        def call(bus, path, interface, method, signature, body):
            calls.append((interface.rsplit(".", 1)[-1], method, path))
            key = (interface, method)
            replies = {
                (atspi_dbus.ACCESSIBLE, "GetChildren"): ([(":1.5", "/a/1"), (":1.5", "/a/2")],),
                (atspi_dbus.ACCESSIBLE, "GetInterfaces"): (["org.a11y.atspi.Component", "org.a11y.atspi.Action"],),
                (atspi_dbus.COMPONENT, "GetExtents"): ((1, 2, 30, 40),),
                (atspi_dbus.ACCESSIBLE, "GetRole"): (43,),
                (atspi_dbus.ACCESSIBLE, "GetRoleName"): ("push button",),
                (atspi_dbus.PROPS, "Get"): (("s", "OK"),),
                (atspi_dbus.ACCESSIBLE, "GetState"): ([SHOWING | ENABLED, 0],),
                (atspi_dbus.ACTION, "GetActions"): ([("click", "", ""), ("press", "", "")],),
                (atspi_dbus.ACTION, "DoAction"): (True,),
            }
            if key == (atspi_dbus.PROPS, "Get") and body[1] == "CaretOffset":
                raise OSError("no text interface")
            if key == (atspi_dbus.PROPS, "Get") and body[1] == "CharacterCount":
                return (("i", 5),)
            if key == (atspi_dbus.EDITABLE, "InsertText"):
                calls.append(("args", body))
                return (True,)
            return replies[key]
        return atspi_dbus.DbusSource(call), calls

    def test_reads(self):
        source, _ = self.make()
        ref = source.children(("x", "/root"))[0]
        self.assertEqual(ref, (":1.5", "/a/1"))
        info = source.info(ref)
        self.assertEqual((info["role"], info["role_name"], info["name"], info["extents"]), (43, "push button", "OK", (1, 2, 30, 40)))
        self.assertTrue(atspi.has_state(info["states"], atspi.STATE_SHOWING))
        self.assertEqual(source.actions(ref), ["click", "press"])
        self.assertTrue(source.do_action(ref, 1))

    def test_insert_at_end_when_no_caret(self):
        source, calls = self.make()
        self.assertTrue(source.insert_text((":1.5", "/a/1"), "hi"))
        self.assertIn(("args", (5, "hi", 2)), calls)

    def test_no_text_read_calls_in_listing_info(self):
        source, calls = self.make()
        source.info((":1.5", "/a/1"))
        self.assertFalse([c for c in calls if c[0] == "Text"])


class Helpers(unittest.TestCase):
    def test_has_state(self):
        self.assertTrue(atspi.has_state([1 << 25], 25))
        self.assertTrue(atspi.has_state([0, 1], 32))
        self.assertFalse(atspi.has_state([], 3))

    def test_is_password(self):
        self.assertTrue(atspi.is_password({"role": 40, "role_name": "x"}))
        self.assertTrue(atspi.is_password({"role": 1, "role_name": "Password Text"}))
        self.assertFalse(atspi.is_password({"role": 79, "role_name": "entry"}))


if __name__ == "__main__":
    unittest.main()
