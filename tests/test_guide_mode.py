"""Guide mode: validated overlay events, the guide-only rule in the broker, the event feed."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import guide, state  # noqa: E402
from jarvis_core.broker import Broker  # noqa: E402
from jarvis_core.tooling import Assessment, ToolDef, to_openjarvis  # noqa: E402

SCREEN = (0, 0, 1920, 1080)
NO_PASSWORD = lambda x, y: False  # noqa: E731


def check(data, **hooks):
    hooks.setdefault("screen", SCREEN)
    hooks.setdefault("probe", NO_PASSWORD)
    return guide.validate(data, **hooks)


class ValidateTests(unittest.TestCase):
    def test_each_verb_is_accepted(self):
        self.assertEqual(check({"verb": "point", "x": 10, "y": 20, "label": "Here"})["x"], 10)
        self.assertEqual(check({"verb": "circle", "x": 100, "y": 100, "r": 40})["r"], 40)
        self.assertEqual(check({"verb": "arrow", "x1": 1, "y1": 1, "x2": 50, "y2": 60})["x2"], 50)
        self.assertEqual(check({"verb": "highlight", "x": 5, "y": 5, "w": 200, "h": 40})["w"], 200)
        self.assertEqual(check({"verb": "clear"}), {"verb": "clear"})

    def test_unknown_or_malformed_events_are_refused(self):
        for bad in ("point", None, {}, {"verb": "click", "x": 1, "y": 1}, {"verb": "point"},
                    {"verb": "point", "x": "1", "y": 2}, {"verb": "point", "x": True, "y": 2},
                    {"verb": "point", "x": float("nan"), "y": 2}):
            with self.assertRaises(guide.GuideError, msg=repr(bad)):
                check(bad)

    def test_bounds(self):
        for bad in ({"verb": "point", "x": -1, "y": 5}, {"verb": "point", "x": 5, "y": 1081},
                    {"verb": "circle", "x": 5, "y": 5, "r": 3}, {"verb": "circle", "x": 5, "y": 5, "r": 5000},
                    {"verb": "highlight", "x": 1900, "y": 5, "w": 100, "h": 10},
                    {"verb": "highlight", "x": 5, "y": 5, "w": 0, "h": 10},
                    {"verb": "arrow", "x1": 5, "y1": 5, "x2": 5, "y2": 5},
                    {"verb": "point", "x": 5, "y": 5, "ttl": 9999}):
            with self.assertRaises(guide.GuideError, msg=repr(bad)):
                check(bad)

    def test_multi_monitor_negative_coordinates_are_inside_the_virtual_screen(self):
        event = check({"verb": "point", "x": -1500, "y": 20}, screen=(-1920, 0, 1920, 1080))
        self.assertEqual(event["x"], -1500)

    def test_label_limits_and_cleaning(self):
        self.assertEqual(check({"verb": "point", "x": 1, "y": 1, "label": "  Click\n here \u202e "})["label"],
                         "Click here")
        with self.assertRaises(guide.GuideError):
            check({"verb": "point", "x": 1, "y": 1, "label": "x" * (guide.MAX_LABEL + 1)})
        with self.assertRaises(guide.GuideError):
            check({"verb": "point", "x": 1, "y": 1, "label": 5})

    def test_labels_asking_for_secrets_are_refused(self):
        for label in ("Type your password here", "Enter PIN", "enter the one-time code", "Card number", "Your OTP",
                      "API key goes here", "passphrase"):
            with self.assertRaises(guide.GuideError, msg=label):
                check({"verb": "point", "x": 1, "y": 1, "label": label})
        for label in ("Search box", "Pinterest", "Spinning wheel", "Open settings"):
            check({"verb": "point", "x": 1, "y": 1, "label": label})

    def test_nothing_is_drawn_over_a_password_box(self):
        probe = lambda x, y: (x, y) == (300, 300)  # noqa: E731
        for event in ({"verb": "point", "x": 300, "y": 300}, {"verb": "circle", "x": 300, "y": 300, "r": 20},
                      {"verb": "arrow", "x1": 1, "y1": 1, "x2": 300, "y2": 300},
                      {"verb": "highlight", "x": 250, "y": 250, "w": 100, "h": 100}):
            with self.assertRaises(guide.GuideError, msg=event["verb"]):
                check(event, probe=probe)
        check({"verb": "point", "x": 301, "y": 300}, probe=probe)

    def test_point_at_a_numbered_control(self):
        event = check({"verb": "point", "element": 3}, resolve=lambda n: (100, 100, 200, 140, False))
        self.assertEqual((event["x"], event["y"], event["element"]), (150, 120, 3))
        with self.assertRaises(guide.GuideError):
            check({"verb": "point", "element": 3}, resolve=lambda n: (100, 100, 200, 140, True))
        with self.assertRaises(guide.GuideError):
            check({"verb": "point", "element": 0})

        def missing(n):
            raise LookupError("Call screen_elements first")

        with self.assertRaises(guide.GuideError):
            check({"verb": "point", "element": 3}, resolve=missing)


class StoreTests(unittest.TestCase):
    def shape(self, i=0):
        return {"verb": "point", "x": i, "y": 1, "label": "", "ttl": 20.0}

    def test_cursor_and_ttl(self):
        store = guide.Store()
        store.publish(self.shape(1), now=100)
        store.publish(self.shape(2), now=101)
        self.assertEqual([e["x"] for e in store.feed(0, now=102)["events"]], [1, 2])
        self.assertEqual([e["x"] for e in store.feed(1, now=102)["events"]], [2])
        self.assertEqual(store.feed(0, now=130)["events"], [])

    def test_at_most_max_shapes_stay(self):
        store = guide.Store()
        for i in range(guide.MAX_SHAPES + 5):
            store.publish(self.shape(i), now=100)
        events = store.feed(0, now=101)["events"]
        self.assertEqual(len(events), guide.MAX_SHAPES)
        self.assertEqual(events[-1]["x"], guide.MAX_SHAPES + 4)

    def test_clear_removes_earlier_shapes_and_tells_the_overlay(self):
        store = guide.Store()
        store.publish(self.shape(1), now=100)
        store.publish({"verb": "clear"}, now=101)
        store.publish(self.shape(2), now=102)
        verbs = [e["verb"] for e in store.feed(0, now=103)["events"]]
        self.assertEqual(verbs, ["clear", "point"])

    def test_companion_state(self):
        store = guide.Store()
        store.set_state("working")
        self.assertEqual(store.feed(0)["state"], "working")
        with self.assertRaises(guide.GuideError):
            store.set_state("dancing")


class BrokerGuideRuleTests(unittest.TestCase):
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
        self.ran = []
        store = guide.Store()
        patch = mock.patch.object(guide, "STORE", store)
        patch.start()
        self.addCleanup(patch.stop)
        self.store = store
        probe = mock.patch.object(guide, "password_at", NO_PASSWORD)
        probe.start()
        self.addCleanup(probe.stop)
        screen = mock.patch.object(guide, "virtual_screen", lambda: SCREEN)
        screen.start()
        self.addCleanup(screen.stop)
        self.tools = [
            ToolDef("peek", "p", lambda: self.ran.append("peek") or {"ok": True}, risk="read"),
            ToolDef("tap", "t", lambda: self.ran.append("tap") or {"ok": True},
                    risk=lambda args: Assessment("routine", "Click Search")),
            ToolDef("send", "s", lambda: self.ran.append("send") or {"ok": True},
                    risk=lambda args: Assessment("consequential", "Send the email")),
            *guide.TOOLS,
        ]

    def broker(self, guide_on):
        return Broker(self.tools, "dashboard", confirmer=lambda summary: True, guide=guide_on)

    def call(self, broker, name, **args):
        tool = next(tool for tool in self.tools if tool.name == name)
        if not broker.before_tool_call(name, args):
            return None
        return to_openjarvis(tool, broker).execute(**args)

    def test_guide_mode_refuses_every_acting_tool_with_a_reason(self):
        broker = self.broker(True)
        for name in ("tap", "send"):
            self.assertIsNone(self.call(broker, name), name)
            self.assertIn("guide mode is on", broker.last_denial)
        self.assertEqual(self.ran, [])

    def test_guide_mode_allows_guide_and_read_only_tools(self):
        broker = self.broker(True)
        self.assertIsNotNone(self.call(broker, "peek"))
        self.assertIsNotNone(self.call(broker, "guide_circle", x=50, y=60, r=30, label="This one"))
        self.assertEqual(self.ran, ["peek"])
        self.assertEqual(self.store.feed(0)["events"][0]["verb"], "circle")

    def test_a_refused_drawing_reports_an_error_and_publishes_nothing(self):
        broker = self.broker(True)
        result = self.call(broker, "guide_point", x=5, y=5, label="Type your password")
        self.assertFalse(result.success)
        self.assertIn("password", result.content)
        self.assertEqual(self.store.feed(0)["events"], [])

    def test_without_guide_mode_acting_tools_still_run(self):
        broker = self.broker(False)
        self.assertIsNotNone(self.call(broker, "tap"))
        self.assertEqual(self.ran, ["tap"])

    def test_setting_turns_it_on_and_defaults_are_off(self):
        self.assertFalse(state.DEFAULTS["guide_mode"])
        self.assertFalse(state.DEFAULTS["overlay_companion"])
        self.assertFalse(Broker(self.tools, "dashboard").guide)
        state.save_settings({**state.load_settings(), "guide_mode": True})
        self.assertTrue(Broker(self.tools, "dashboard").guide)

    def test_guide_tools_are_registered(self):
        self.assertEqual({tool.name for tool in guide.TOOLS}, set(guide.GUIDE_TOOL_NAMES))
        for tool in guide.TOOLS:
            self.assertEqual(tool.assess({}).risk, "read")


if __name__ == "__main__":
    unittest.main()
