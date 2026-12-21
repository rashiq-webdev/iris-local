"""Acting modes: Drive / Background / Guide / Dry run, Drive consent, the UI Automation pattern path, the pill."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import act_modes, pill, screen_lock, state, tools_desktop  # noqa: E402
from jarvis_core.broker import Broker  # noqa: E402
from jarvis_core.guide import GuideError  # noqa: E402
from jarvis_core.tooling import Assessment, ToolDef  # noqa: E402


class NoPattern(Exception):
    """What pywinauto raises (NoPatternInterfaceError) when a control lacks a pattern."""


class Value:
    def __init__(self, text="", read_only=False):
        self.CurrentValue, self.CurrentIsReadOnly, self.set = text, read_only, []

    def SetValue(self, text):
        self.set.append(text)
        self.CurrentValue = text


class Calls:
    def __init__(self):
        self.log = []

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        return lambda *a: self.log.append(name)


class Expand(Calls):
    def __init__(self, expanded=0):
        super().__init__()
        self.CurrentExpandCollapseState = expanded


class FakeElement:
    """A UI Automation element: only the patterns given exist; asking for another raises like pywinauto."""

    def __init__(self, kind="Button", name="OK", enabled=True, **patterns):
        self.kind, self.name, self._enabled, self._patterns = kind, name, enabled, patterns
        self.element_info = mock.Mock(control_type=kind, name=name)
        self.element_info.name = name

    def is_enabled(self):
        return self._enabled

    def __getattr__(self, attr):
        if attr.startswith("iface_"):
            key = attr[len("iface_"):]
            if key in self._patterns:
                return self._patterns[key]
            raise NoPattern(attr)
        raise AttributeError(attr)


class Isolated(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        for patch in (mock.patch.object(state, "ROOT", root), mock.patch.object(state, "SETTINGS", root / "s.json"),
                      mock.patch.object(state, "AUDIT", root / "audit.jsonl")):
            patch.start()
            self.addCleanup(patch.stop)
        from jarvis_core import storage

        storage._ready.clear()

    def set(self, **changes):
        state.save_settings(changes)


class ResolveTests(Isolated):
    def test_default_is_drive_and_unmigrated_needs_no_grant(self):
        self.assertEqual(state.DEFAULTS["act_mode"], "drive")
        self.assertEqual(act_modes.resolve(), ("drive", ""))

    def test_legacy_flags_map_to_modes_and_the_strictest_wins(self):
        self.set(dry_run=True)
        self.assertEqual(act_modes.resolve()[0], "dry_run")
        self.set(guide_mode=True)
        self.assertEqual(act_modes.resolve()[0], "guide")
        self.set(guide_mode=False, dry_run=False, act_mode="background")
        self.assertEqual(act_modes.resolve()[0], "background")
        self.set(dry_run=True)  # an old flag still takes effect over act_mode
        self.assertEqual(act_modes.resolve()[0], "dry_run")

    def test_invalid_stored_mode_falls_back_to_drive(self):
        self.set(act_mode="turbo")
        self.assertEqual(state.load_settings()["act_mode"], "drive")

    def test_drive_consent_after_migration(self):
        self.assertEqual(act_modes.migrate(existing=False), "new")
        mode, note = act_modes.resolve()
        self.assertEqual(mode, "background")
        self.assertIn("one-time OK", note)
        self.set(grants=[act_modes.GRANT])
        self.assertEqual(act_modes.resolve(), ("drive", ""))
        self.set(grants=[])  # revoked: next resolve sees it
        self.assertEqual(act_modes.resolve()[0], "background")

    def test_existing_install_is_granted_and_migration_is_idempotent(self):
        self.set(mode="assistant")  # something was stored: an existing install
        self.assertEqual(act_modes.migrate(), "existing")
        self.assertIn(act_modes.GRANT, state.load_settings()["grants"])
        self.assertEqual(act_modes.resolve(), ("drive", ""))
        self.assertEqual(act_modes.migrate(), "done")

    def test_new_install_gets_marker_only(self):
        act_modes.migrate(existing=False)
        settings = state.load_settings()
        self.assertEqual(settings["drive_consent"], "required")
        self.assertNotIn(act_modes.GRANT, settings["grants"])
        self.assertIn(act_modes.GRANT, state.GRANTABLE)

    def test_choose_keeps_legacy_flags_in_step_and_drive_needs_confirmation(self):
        act_modes.choose("guide")
        self.assertTrue(state.load_settings()["guide_mode"])
        act_modes.choose("dry_run")
        settings = state.load_settings()
        self.assertEqual((settings["guide_mode"], settings["dry_run"]), (False, True))
        act_modes.migrate(existing=False)
        with self.assertRaises(ValueError):
            act_modes.choose("drive")
        status = act_modes.choose("drive", confirmed=True)
        self.assertEqual(status["effective"], "drive")
        self.assertTrue(status["drive_consent"]["granted"])
        self.assertFalse(state.load_settings()["dry_run"])
        with self.assertRaises(ValueError):
            act_modes.choose("turbo")


class BrokerTests(Isolated):
    def setUp(self):
        super().setUp()
        self.ran = []

        def tool(name, risk="routine"):
            return ToolDef(name, "x", lambda **a: self.ran.append(name) or {"ok": True}, {}, (),
                           lambda args, risk=risk: Assessment(risk, name), ("desktop",))

        window_action = ToolDef("window_action", "x", lambda **a: self.ran.append("window_action") or {"ok": True},
                                {"action": {"type": "string"}}, (), lambda args: Assessment("routine", "w"), ("desktop",))
        self.tools = [tool("screen_act"), tool("press_shortcut"), tool("scroll_window"), window_action,
                      tool("peek", "read")]

    def broker(self, **kw):
        return Broker(self.tools, "dashboard", confirmer=lambda summary: True, **kw)

    def test_default_behaviour_is_unchanged(self):
        broker = self.broker()
        self.assertEqual(broker.act_mode, "drive")
        for name in ("screen_act", "press_shortcut", "scroll_window", "peek"):
            self.assertTrue(broker.before_tool_call(name, {}), name)
        self.assertFalse(broker.dry_run or broker.guide)

    def test_background_refuses_tools_with_no_pattern_path_and_allows_the_rest(self):
        self.set(act_mode="background")
        broker = self.broker()
        self.assertFalse(broker.before_tool_call("press_shortcut", {}))
        self.assertIn("needs Drive mode", broker.last_denial)
        self.assertFalse(broker.before_tool_call("scroll_window", {}))
        self.assertFalse(broker.before_tool_call("window_action", {"action": "focus"}))
        self.assertTrue(broker.before_tool_call("window_action", {"action": "minimize"}))
        self.assertTrue(broker.before_tool_call("screen_act", {}))  # the tool itself refuses a pointer fallback
        self.assertTrue(broker.before_tool_call("peek", {}))

    def test_guide_and_dry_run_via_act_mode(self):
        self.set(act_mode="guide")
        broker = self.broker()
        self.assertTrue(broker.guide)
        self.assertFalse(broker.before_tool_call("screen_act", {}))
        self.assertIn("guide mode is on", broker.last_denial)
        self.set(act_mode="dry_run")
        broker = self.broker()
        self.assertTrue(broker.dry_run)
        self.assertTrue(broker.before_tool_call("screen_act", {}))
        self.assertIn("would", broker.dry_run_text("screen_act", {}))

    def test_mode_is_audited(self):
        self.set(act_mode="background")
        self.broker().before_tool_call("press_shortcut", {})
        text = state.AUDIT.read_text(encoding="utf-8")
        self.assertIn("act_mode", text)
        self.assertIn("background", text)

    def test_switching_to_a_stricter_mode_applies_to_the_running_request_but_loosening_does_not(self):
        broker = self.broker()
        self.assertTrue(broker.before_tool_call("press_shortcut", {}))
        self.set(act_mode="background")
        self.assertFalse(broker.before_tool_call("press_shortcut", {}))
        self.set(act_mode="background")
        started = self.broker()  # this request starts in Background
        self.set(act_mode="drive")
        self.assertFalse(started.before_tool_call("press_shortcut", {}))  # loosening mid-request is not applied
        self.assertTrue(self.broker().before_tool_call("press_shortcut", {}))  # a new request follows the setting

    def test_revoking_drive_mode_reaches_a_running_request(self):
        self.set(grants=[act_modes.GRANT], drive_consent="required")
        broker = self.broker()
        self.assertEqual(broker.act_mode, "drive")
        self.assertTrue(broker.before_tool_call("press_shortcut", {}))
        self.set(grants=[])
        self.assertFalse(broker.before_tool_call("press_shortcut", {}))
        self.assertIn("needs Drive mode", broker.last_denial)

    def test_new_install_without_the_grant_works_in_background(self):
        act_modes.migrate(existing=False)
        broker = self.broker()
        self.assertEqual(broker.act_mode, "background")
        self.assertFalse(broker.before_tool_call("scroll_window", {}))

    def test_fully_specified_broker_reads_no_settings_and_acts_as_drive(self):
        self.set(act_mode="guide", guide_mode=True, drive_consent="required")
        broker = Broker(self.tools, "dashboard", confirmer=lambda s: True, mode="assistant", grants=[])
        self.assertEqual(broker.act_mode, "drive")
        self.assertTrue(broker.before_tool_call("press_shortcut", {}))

    def test_explicit_arguments_still_override_the_legacy_settings(self):
        self.set(dry_run=True)
        self.assertFalse(self.broker(dry_run=False).dry_run)
        self.assertTrue(self.broker().dry_run)


class PatternPlanTests(unittest.TestCase):
    def test_click_prefers_the_pattern_that_suits_the_control(self):
        both = dict(invoke=Calls(), toggle=Calls())
        self.assertEqual(act_modes.plan_click(FakeElement("CheckBox", **both), "CheckBox"), "toggle")
        self.assertEqual(act_modes.plan_click(FakeElement("Button", **both), "Button"), "invoke")
        self.assertEqual(act_modes.plan_click(FakeElement("TabItem", selection_item=Calls(), invoke=Calls()), "TabItem"),
                         "select")
        self.assertEqual(act_modes.plan_click(FakeElement("ComboBox", expand_collapse=Expand()), "ComboBox"), "expand")

    def test_no_pattern_or_disabled_means_no_plan(self):
        self.assertIsNone(act_modes.plan_click(FakeElement("Button"), "Button"))
        self.assertIsNone(act_modes.plan_click(FakeElement("Button", invoke=Calls()), "Button", enabled=False))

    def test_type_appends_through_value_pattern_and_refuses_read_only_and_enter(self):
        field = FakeElement("Edit", value=Value("ab"))
        self.assertEqual(act_modes.plan_type(field, "cd"), ("set_value", "abcd"))
        self.assertEqual(act_modes.plan_type(FakeElement("Edit", value=Value("", True)), "x")[0], None)
        self.assertEqual(act_modes.plan_type(FakeElement("Edit"), "x")[0], None)
        self.assertIsNone(act_modes.plan_type(field, "x", submit=True)[0])

    def test_perform_calls_the_pattern(self):
        invoke, toggle, select, expand, value = Calls(), Calls(), Calls(), Expand(0), Value("a")
        element = FakeElement("Edit", invoke=invoke, toggle=toggle, selection_item=select, expand_collapse=expand,
                              value=value)
        for method in ("invoke", "toggle", "select", "expand"):
            act_modes.perform(element, method)
        act_modes.perform(element, "set_value", "ab")
        self.assertEqual((invoke.log, toggle.log, select.log, expand.log, value.set),
                         (["Invoke"], ["Toggle"], ["Select"], ["Expand"], ["ab"]))
        expand.CurrentExpandCollapseState = 1
        act_modes.perform(element, "expand")
        self.assertEqual(expand.log[-1], "Collapse")
        self.assertTrue(act_modes.verified_value(element, "ab"))


@unittest.skipUnless(sys.platform == "win32", "needs Windows UI Automation (pywinauto)")
class BackgroundToolTests(Isolated):
    """screen_act / click_element / type_text in Background mode never focus a window or move the pointer."""

    def setUp(self):
        super().setUp()
        self.focus = mock.Mock(return_value=True)
        self.pointer = mock.Mock()
        self.keys = mock.Mock()
        for patch in (mock.patch.object(tools_desktop, "_focus", self.focus),
                      mock.patch("jarvis_core.remote_screen.do_input", self.pointer),
                      mock.patch.object(tools_desktop, "unicode_type", self.keys),
                      mock.patch.object(tools_desktop, "_guard", lambda hwnd: "app.exe"),
                      mock.patch.object(tools_desktop, "_is_password", lambda element: False),
                      mock.patch.object(tools_desktop.user32, "IsWindow", lambda hwnd: True),
                      mock.patch.object(tools_desktop, "_title", lambda hwnd: "Window")):
            patch.start()
            self.addCleanup(patch.stop)

    def seen(self, element, kind="Button", name="OK"):
        rows = [{"n": 1, "type": kind, "name": name}]
        patch = mock.patch.dict(tools_desktop._SEEN, {"hwnd": 5, "elements": [element], "rows": rows})
        patch.start()
        self.addCleanup(patch.stop)
        label = mock.patch.object(tools_desktop, "_label", lambda e: (kind, name))
        label.start()
        self.addCleanup(label.stop)

    def run_act(self, mode, **kw):
        with act_modes.scope(mode):
            return tools_desktop.screen_act(1, **kw)

    def test_click_uses_invoke_without_focus_or_pointer(self):
        invoke = Calls()
        self.seen(FakeElement("Button", invoke=invoke))
        result = self.run_act("background")
        self.assertTrue(result["ok"])
        self.assertEqual(invoke.log, ["Invoke"])
        self.focus.assert_not_called()
        self.pointer.assert_not_called()

    def test_control_without_a_pattern_is_refused_not_clicked(self):
        self.seen(FakeElement("Button"))
        result = self.run_act("background")
        self.assertFalse(result["ok"])
        self.assertTrue(result["needs_drive"])
        self.assertIn("Drive mode", result["error"])
        self.focus.assert_not_called()
        self.pointer.assert_not_called()

    def test_double_and_right_click_and_enter_need_drive(self):
        value = Value("")
        self.seen(FakeElement("Edit", invoke=Calls(), value=value), "Edit", "Search")
        for kw in ({"action": "double"}, {"action": "right"}, {"action": "type", "text": "hi", "submit": True}):
            self.assertTrue(self.run_act("background", **kw)["needs_drive"], kw)
        self.assertEqual(value.set, [])
        self.pointer.assert_not_called()

    def test_type_appends_via_value_pattern_and_verifies(self):
        value = Value("hello ")
        self.seen(FakeElement("Edit", value=value), "Edit", "Search")
        result = self.run_act("background", action="type", text="world")
        self.assertTrue(result["ok"])
        self.assertEqual(value.set, ["hello world"])
        self.assertTrue(result["verified_in_field"])
        self.keys.assert_not_called()
        self.focus.assert_not_called()

    def test_read_only_and_patternless_fields_are_refused(self):
        self.seen(FakeElement("Edit", value=Value("x", True)), "Edit", "Search")
        self.assertTrue(self.run_act("background", action="type", text="a")["needs_drive"])
        self.seen(FakeElement("Edit"), "Edit", "Search")
        self.assertTrue(self.run_act("background", action="type", text="a")["needs_drive"])

    def test_drive_mode_is_unchanged_it_focuses_and_uses_the_pointer(self):
        self.seen(FakeElement("Button", invoke=Calls()))
        box = mock.Mock(left=0, right=10, top=0, bottom=10)
        element = tools_desktop._SEEN["elements"][0]
        element.rectangle = lambda: box
        with mock.patch("jarvis_core.remote_screen.virtual_screen", return_value=(0, 0, 100, 100)), \
                mock.patch.object(tools_desktop.time, "sleep"):
            self.run_act("drive")
        self.focus.assert_called_once()
        self.pointer.assert_called_once()

    def test_click_element_background_and_fallback(self):
        invoke = Calls()
        element = FakeElement("Button", "Save", invoke=invoke)
        root = mock.Mock()
        root.descendants.return_value = [element]
        with mock.patch.object(tools_desktop, "find_window", lambda w: 5), mock.patch.object(tools_desktop, "_uia", lambda h: root):
            with act_modes.scope("background"):
                self.assertTrue(tools_desktop.click_element("app", "Save")["ok"])
            self.assertEqual(invoke.log, ["Invoke"])
            self.focus.assert_not_called()
            bare = FakeElement("Button", "Save")
            root.descendants.return_value = [bare]
            with act_modes.scope("background"):
                self.assertTrue(tools_desktop.click_element("app", "Save")["needs_drive"])
            self.pointer.assert_not_called()

    def test_type_text_background_needs_exactly_one_writable_field(self):
        value = Value("a")
        field = FakeElement("Edit", value=value)
        root = mock.Mock()
        root.descendants.side_effect = lambda control_type=None: [field] if control_type == "Edit" else []
        with mock.patch.object(tools_desktop, "find_window", lambda w: 5), mock.patch.object(tools_desktop, "_uia", lambda h: root):
            with act_modes.scope("background"):
                self.assertTrue(tools_desktop.type_text("app", "b")["ok"])
                self.assertEqual(value.set, ["ab"])
                root.descendants.side_effect = lambda control_type=None: [field, FakeElement("Edit", value=Value())]
                self.assertTrue(tools_desktop.type_text("app", "b")["needs_drive"])
                self.assertTrue(tools_desktop.type_text("app", "b", submit=True)["needs_drive"])
        self.focus.assert_not_called()
        self.keys.assert_not_called()

    def test_background_does_not_arm_the_input_guard(self):
        seen = []
        original = act_modes.perform

        def spy(element, method, value=None):
            seen.append(screen_lock.acting())
            return original(element, method, value)

        self.seen(FakeElement("Button", invoke=Calls()))
        with mock.patch.object(act_modes, "perform", spy):
            self.run_act("background")
        self.assertEqual(seen, [False])
        self.assertFalse(screen_lock.acting())


class ScopeTests(Isolated):
    def test_scope_overrides_settings_and_restores(self):
        self.set(act_mode="background")
        self.assertEqual(act_modes.current(), "background")
        with act_modes.scope("drive"):
            self.assertEqual(act_modes.current(), "drive")
        self.assertEqual(act_modes.current(), "background")

    def test_tool_execution_carries_the_brokers_mode(self):
        from jarvis_core.tooling import to_openjarvis

        seen = []
        tool = ToolDef("screen_act", "x", lambda **a: seen.append(act_modes.current()) or {"ok": True}, {}, (),
                       lambda args: Assessment("routine", "x"), ("desktop",))
        self.set(act_mode="background")
        broker = Broker([tool], "dashboard", confirmer=lambda s: True)
        self.assertTrue(broker.before_tool_call("screen_act", {}))
        to_openjarvis(tool, broker).execute()
        self.assertEqual(seen, ["background"])


class PillTests(Isolated):
    def test_cancel_now_and_expiry_are_distinct_and_final(self):
        store = pill.PillStore()
        a = store.create("Send the report to Sam", 5, now=100)
        b = store.create("Delete the draft", 5, now=100)
        c = store.create("Open the page", 2, now=100)
        self.assertEqual(store.tap(a["id"], "now", now=101)["outcome"], "now")
        self.assertEqual(store.tap(b["id"], "cancel", now=101)["outcome"], "cancelled")
        with self.assertRaises(GuideError):
            store.tap(a["id"], "cancel", now=101)  # already ended
        feed = store.feed(0, now=103)
        outcomes = {row["id"]: row["outcome"] for row in feed["pills"]}
        self.assertEqual(outcomes, {a["id"]: "now", b["id"]: "cancelled", c["id"]: "expired"})
        with self.assertRaises(GuideError):
            store.tap(c["id"], "now", now=103)  # too late

    def test_feed_reports_time_left_and_a_cursor(self):
        store = pill.PillStore()
        row = store.create("Click Buy", 10, now=0)
        feed = store.feed(0, now=4)
        self.assertEqual(feed["pills"][0]["left"], 6.0)
        self.assertEqual(store.feed(feed["cursor"], now=5)["pills"], [])
        store.tap(row["id"], "cancel", now=5)
        self.assertEqual(store.feed(feed["cursor"], now=5)["pills"][0]["outcome"], "cancelled")

    def test_validation(self):
        store = pill.PillStore()
        for bad in ({"summary": "", "seconds": 5}, {"summary": "x", "seconds": 0}, {"summary": "x", "seconds": 99},
                    {"summary": "x", "seconds": True}, {"summary": None, "seconds": 5}):
            with self.assertRaises(GuideError, msg=repr(bad)):
                store.create(**bad)
        long = store.create("a" * 500, 5)
        self.assertEqual(len(long["summary"]), pill.MAX_SUMMARY)
        with self.assertRaises(GuideError):
            store.tap("nope", "now")
        with self.assertRaises(GuideError):
            store.tap(long["id"], "maybe")

    def test_bounded_and_wait_returns_the_outcome(self):
        store = pill.PillStore()
        for index in range(pill.MAX_PILLS + 5):
            store.create(f"step {index}", 5, now=0)
        self.assertEqual(len(store.feed(0, now=1)["pills"]), pill.MAX_PILLS)
        row = store.create("go", 1)
        store.tap(row["id"], "now")
        self.assertEqual(store.wait(row["id"], 1), "now")
        quick = store.create("wait", 1)
        self.assertEqual(store.wait(quick["id"], 3), "expired")

    def test_routes_and_permission_rules_exist(self):
        from jarvis_core import permissions

        for action in ("guide.pill", "settings.act_mode"):
            self.assertTrue(permissions.ACTIONS[action].this_pc_only is True or permissions.ACTIONS[action].needs_this_pc({}))
        self.assertEqual(permissions.ACTIONS["settings.act_mode"].needs_confirm({"act_mode": "drive"}), True)
        self.assertFalse(permissions.ACTIONS["settings.act_mode"].needs_confirm({"act_mode": "guide"}))
        self.assertTrue(permissions.ACTIONS["settings.act_mode"].allowed_paused({"act_mode": "guide"}))
        self.assertFalse(permissions.ACTIONS["settings.act_mode"].allowed_paused({"act_mode": "drive"}))


if __name__ == "__main__":
    unittest.main()
