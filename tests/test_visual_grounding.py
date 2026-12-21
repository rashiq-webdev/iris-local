"""screen_look and the pixel-grounded click: flags, approvals, refusals and the stale-frame rule (fake capture only)."""
from pathlib import Path
import json
import sys
import tempfile
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
sys.path.insert(0, str(PROJECT / "tests"))

from test_frame_stream import Clock, FakeScreen  # noqa: E402

from jarvis_core import frame_stream as fs  # noqa: E402
from jarvis_core import screen_probe, sessions, state  # noqa: E402
from jarvis_core import tools_screen_stream as tss  # noqa: E402
from jarvis_core.broker import Broker, DRY_RUN_PREFIX  # noqa: E402
from jarvis_core.tooling import to_openjarvis  # noqa: E402

CHROME = {"hwnd": 4242, "process": "chrome.exe", "title": "Example page"}


class FakeInput:
    def __init__(self):
        self.calls = []

    def pointer(self, action, x=None, y=None, **options):
        self.calls.append((action, x, y))
        return {"ok": True}


class FakeCapture:
    def __init__(self, screen):
        self.screen = screen

    def virtual_screen(self):
        return self.screen.rect()


class FakePlatform:
    def __init__(self, screen):
        self.capture, self.input = FakeCapture(screen), FakeInput()


class FakeEngine:
    def __init__(self):
        self.messages = []

    def generate(self, messages, **kwargs):
        self.messages.extend(messages)
        return {"content": "A browser window with a Sign in button."}


class Base(unittest.TestCase):
    flags = {"screen_stream": True, "visual_grounding": True}

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        patches = [mock.patch.object(state, "ROOT", root), mock.patch.object(state, "SETTINGS", root / "s.json"),
                   mock.patch.object(state, "AUDIT", root / "audit.jsonl")]
        self.screen = FakeScreen((1920, 1080))
        self.clock = Clock()
        self.platform = FakePlatform(self.screen)
        self.settings = dict(self.flags)
        self.window = dict(CHROME)
        self.password = False
        self.window_queue = []
        patches += [
            mock.patch.object(tss, "_setting", side_effect=lambda name, default=None: self.settings.get(name, default)),
            mock.patch.object(tss, "_platform", return_value=self.platform),
            mock.patch.object(tss, "_new_stream", side_effect=self.new_stream),
            mock.patch.object(tss, "_elements", return_value=[{"n": 1, "type": "Button", "name": "Sign in"}]),
            mock.patch.object(screen_probe, "window_at", side_effect=self.window_at),
            mock.patch.object(screen_probe, "password_at", side_effect=lambda x, y: self.password),
            mock.patch("jarvis_core.models.release_engine"),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        from jarvis_core import storage

        storage._ready.clear()
        self.addCleanup(tss.stop_stream)
        tss.stop_stream()
        self.engine = FakeEngine()
        self.look = tss.make_screen_look(lambda: (self.engine, "fake-vision"))

    def new_stream(self, private_app):
        windows = (lambda: [{"process": "chrome.exe", "rect": (0, 0, 1920, 1080), "minimized": False}])
        return fs.FrameStream(self.screen.grab, self.screen.rect, windows=windows if private_app else None,
                              private_app=private_app, limits=fs.Limits(fps=5.0), clock=self.clock, wall=self.clock,
                              sleep=self.clock.sleep, should_stop=state.paused)

    def window_at(self, x, y):
        if self.window_queue:
            return self.window_queue.pop(0)
        return self.window

    def do_look(self):
        self.look()
        self.clock.t += 0.01
        return tss._STREAM["stream"].planned

    def click(self, x=640, y=360, label="Sign in"):
        return tss.screen_point_click(x, y, label)

    @property
    def pointer_calls(self):
        return self.platform.input.calls


class ToolRegistrationTests(Base):
    def test_off_by_default_nothing_is_offered(self):
        self.settings.clear()
        self.assertEqual(tss.tools(lambda: None), [])
        self.assertFalse(state.DEFAULTS["screen_stream"])
        self.assertFalse(state.DEFAULTS["visual_grounding"])

    def test_flags_choose_the_tools(self):
        self.settings.update(screen_stream=True, visual_grounding=False)
        self.assertEqual([t.name for t in tss.tools(lambda: None)], ["screen_look"])
        self.settings.update(screen_stream=False, visual_grounding=True)
        self.assertEqual(tss.tools(lambda: None), [])
        self.settings.update(screen_stream=True)
        self.assertEqual([t.name for t in tss.tools(lambda: None)], ["screen_look", "screen_point_click"])

    def test_handlers_refuse_when_the_flag_is_off(self):
        self.settings.clear()
        with self.assertRaises(ValueError):
            self.look()
        with self.assertRaises(ValueError):
            tss.assess_look({})
        with self.assertRaises(ValueError):
            tss.assess_point_click({"x": 1, "y": 1, "label": "x"})

    def test_grounding_alone_is_not_enough(self):
        self.settings.update(screen_stream=False)
        with self.assertRaises(ValueError):
            self.click()

    def test_runtime_all_tools_only_adds_them_when_on(self):
        from jarvis_core import runtime

        self.settings.clear()
        self.assertNotIn("screen_look", [t.name for t in runtime.all_tools(None)])
        self.settings.update(self.flags)
        names = [t.name for t in runtime.all_tools(None)]
        self.assertIn("screen_look", names)
        self.assertIn("screen_point_click", names)


class ScreenLookTests(Base):
    def test_consequential_with_the_screen_capture_grant(self):
        assessment = tss.assess_look({})
        self.assertEqual((assessment.risk, assessment.grant), ("consequential", "screen_capture"))
        self.assertIn("nothing leaves this PC", assessment.summary)
        self.assertIn("whole screen", assessment.summary)

    def test_uses_the_local_engine_and_returns_text_not_pixels(self):
        result = self.look("what is open?")
        self.assertEqual(self.engine.messages[0].images and len(self.engine.messages[0].images), 1)
        self.assertIn("1280x720", self.engine.messages[0].content)
        self.assertIn("Sign in", self.engine.messages[0].content)   # the element table joins the prompt
        self.assertEqual(result["analysis"], "A browser window with a Sign in button.")
        self.assertEqual(result["frame"]["seq"], 1)
        self.assertEqual(result["elements"][0]["name"], "Sign in")
        blob = json.dumps(result)
        self.assertNotIn("iVBOR", blob)                              # no PNG bytes in what the model keeps
        self.assertNotIn(self.engine.messages[0].images[0][:40], blob)

    def test_no_engine_means_no_look(self):
        with self.assertRaises(RuntimeError):
            tss.make_screen_look(None)()

    def test_sets_the_planned_frame_and_audit_has_no_image(self):
        self.look()
        stream = tss._STREAM["stream"]
        self.assertEqual(stream.planned.seq, 1)
        audit = (Path(self.temp.name) / "audit.jsonl").read_text(encoding="utf-8")
        self.assertIn("screen_look", audit)
        self.assertNotIn("iVBOR", audit)

    def test_stopping_drops_the_frames(self):
        self.look()
        stream = tss._STREAM["stream"]
        tss.stop_stream()
        self.assertIsNone(stream.latest())
        self.assertIsNone(stream.planned)

    def test_delegated_screen_is_refused(self):
        with mock.patch.object(sessions, "delegate", return_value=True):
            with self.assertRaises(RuntimeError):
                self.look()

    @unittest.skipUnless(sys.platform == "win32", "Windows-only behaviour")
    def test_private_app_setting_limits_the_look(self):
        self.settings["screen_stream_private_app"] = "chrome"
        self.assertIn("chrome.exe window", tss.assess_look({}).summary)
        self.look()
        self.assertIn("shows only the chrome.exe window", self.engine.messages[0].content)

    def test_a_protected_program_cannot_be_the_shared_app(self):
        self.settings["screen_stream_private_app"] = "powershell.exe"
        with self.assertRaises(PermissionError):
            tss.assess_look({})


class PointClickTests(Base):
    def setUp(self):
        super().setUp()
        self.do_look()

    def test_click_happens_at_the_mapped_physical_pixel(self):
        result = self.click(640, 360)
        self.assertTrue(result["ok"])
        self.assertEqual(self.pointer_calls, [("click", 960 / 1919, 540 / 1079)])
        self.assertEqual(result["password_check"], "clear")

    def test_unknown_password_state_is_disclosed_not_hidden(self):
        self.password = None
        self.assertEqual(self.click()["password_check"], "unavailable")

    def test_needs_a_look_first(self):
        tss.stop_stream()
        with self.assertRaises(LookupError):
            tss.assess_point_click({"x": 5, "y": 5, "label": "x"})
        self.assertEqual(self.pointer_calls, [])

    def test_points_outside_the_frame_are_refused_not_clamped(self):
        for x, y in ((-1, 10), (1280, 10), (10, 720), (99999, 99999)):
            with self.assertRaises(ValueError):
                tss.assess_point_click({"x": x, "y": y, "label": "x"})
            with self.assertRaises(ValueError):
                self.click(x, y)
        self.assertEqual(self.pointer_calls, [])

    def test_points_outside_the_virtual_screen_are_refused(self):
        self.screen.size = (1000, 600)   # the displays changed after the look
        with self.assertRaises(ValueError):
            self.click(1200, 700)
        self.assertEqual(self.pointer_calls, [])

    def test_password_box_is_refused(self):
        self.password = True
        with self.assertRaises(PermissionError):
            self.click()
        self.assertEqual(self.pointer_calls, [])

    def test_password_like_labels_are_refused(self):
        for label in ("Password", "enter one-time code", "card number"):
            with self.assertRaises(PermissionError):
                tss.assess_point_click({"x": 5, "y": 5, "label": label})

    def test_protected_and_unidentified_processes_are_refused(self):
        for process in ("cmd.exe", "powershell.exe", "windowsterminal.exe", "consent.exe", "unknown", ""):
            self.window = {"hwnd": 1, "process": process, "title": "t"}
            with self.assertRaises(PermissionError):
                tss.assess_point_click({"x": 5, "y": 5, "label": "x"})
            with self.assertRaises(PermissionError):
                self.click()
        self.assertEqual(self.pointer_calls, [])

    def test_nothing_under_the_point_is_refused(self):
        self.window = None
        with self.assertRaises(LookupError):
            self.click()

    def test_window_changed_since_the_approval_is_refused(self):
        tss.assess_point_click({"x": 640, "y": 360, "label": "Sign in"})
        self.window = {"hwnd": 777, "process": "chrome.exe", "title": "Other"}
        with self.assertRaises(LookupError):
            self.click()
        self.assertEqual(self.pointer_calls, [])

    def test_window_rechecked_right_before_the_click(self):
        other = {"hwnd": 888, "process": "chrome.exe", "title": "Popup"}
        self.window_queue = [CHROME, other]     # _locate sees the right window, the last look before the click does not
        with self.assertRaises(LookupError):
            self.click()
        self.assertEqual(self.pointer_calls, [])

    def test_assess_shows_the_window_the_point_is_in(self):
        assessment = tss.assess_point_click({"x": 640, "y": 360, "label": "Sign in"})
        self.assertEqual((assessment.risk, assessment.grant), ("consequential", None))
        self.assertIn("Example page", assessment.summary)
        self.assertIn("chrome.exe", assessment.summary)

    def test_guide_mode_setting_stops_the_handler_too(self):
        self.settings["guide_mode"] = True
        with self.assertRaises(PermissionError):
            self.click()
        self.assertEqual(self.pointer_calls, [])

    def test_paused_and_stopped_requests_do_not_click(self):
        state.pause()
        try:
            with self.assertRaises(PermissionError):
                self.click()
        finally:
            state.resume()
        with mock.patch.object(state, "turn_cancelled", return_value=True):
            with self.assertRaises(PermissionError):
                self.click()
        self.assertEqual(self.pointer_calls, [])


class StaleFrameTests(Base):
    def setUp(self):
        super().setUp()
        self.planned = self.do_look()

    def test_young_frame_needs_no_comparison(self):
        self.screen.boxes = [((600, 300, 1300, 800), (255, 255, 255))]   # changed, but the frame is only 0.5 s old
        self.clock.t += 0.5
        self.assertTrue(self.click(640, 360)["ok"])

    def test_old_frame_with_a_changed_region_is_refused(self):
        self.screen.boxes = [((800, 400, 1100, 700), (255, 255, 255))]   # a dialog opened over the point
        self.clock.t += 2.0
        with self.assertRaises(LookupError) as raised:
            self.click(640, 360)
        self.assertIn("changed", str(raised.exception))
        self.assertEqual(self.pointer_calls, [])

    def test_old_frame_with_an_unchanged_region_clicks(self):
        self.clock.t += 2.0
        self.assertTrue(self.click(640, 360)["ok"])
        self.assertEqual(len(self.pointer_calls), 1)

    def test_old_frame_changed_far_from_the_point_clicks(self):
        self.screen.boxes = [((10, 10, 200, 150), (255, 255, 255))]
        self.clock.t += 2.0
        self.assertTrue(self.click(1000, 600)["ok"])

    def test_exactly_at_the_limit_is_still_young(self):
        self.screen.boxes = [((800, 400, 1100, 700), (255, 255, 255))]
        self.clock.t = self.planned.mono + tss.STALE_S
        self.assertTrue(self.click(640, 360)["ok"])

    def test_stream_that_ran_out_of_time_refuses(self):
        self.clock.t += 60 * 11
        with self.assertRaises((LookupError, fs.StreamStopped)):
            self.click(640, 360)
        self.assertEqual(self.pointer_calls, [])


class PrivateGroundingTests(Base):
    def setUp(self):
        super().setUp()
        self.settings["screen_stream_private_app"] = "chrome"
        self.screen.boxes = [((0, 0, 900, 900), (220, 40, 40))]
        self.windows = [{"process": "chrome.exe", "rect": (0, 0, 900, 900), "minimized": False}]
        self.stream_patch = mock.patch.object(
            tss, "_new_stream", side_effect=lambda private: fs.FrameStream(
                self.screen.grab, self.screen.rect, windows=lambda: self.windows, private_app=private,
                limits=fs.Limits(fps=5.0), clock=self.clock, wall=self.clock, sleep=self.clock.sleep))
        self.stream_patch.start()
        self.addCleanup(self.stream_patch.stop)
        tss.stop_stream()
        self.do_look()

    def test_a_point_in_the_black_area_is_refused(self):
        with self.assertRaises(PermissionError):
            self.click(1000, 300)      # frame pixel (1000, 300) = screen (1500, 450), outside the app
        self.assertEqual(self.pointer_calls, [])

    @unittest.skipUnless(sys.platform == "win32", "Windows-only behaviour")
    def test_a_point_in_the_app_clicks(self):
        self.assertTrue(self.click(300, 200)["ok"])

    def test_another_apps_window_under_the_point_is_refused(self):
        self.window = {"hwnd": 9, "process": "slack.exe", "title": "Slack"}
        with self.assertRaises(PermissionError):
            self.click(300, 200)


class BrokerTests(Base):
    """The real broker: approval always asked, guide mode and dry run stop the click before it happens."""

    def setUp(self):
        super().setUp()
        self.do_look()
        self.tools = tss.tools(lambda: (self.engine, "m"))
        self.asked = []

    def run_tool(self, broker, name="screen_point_click", **args):
        args = args or {"x": 640, "y": 360, "label": "Sign in"}
        tool = next(t for t in self.tools if t.name == name)
        if not broker.before_tool_call(name, args):
            return None
        return to_openjarvis(tool, broker).execute(**args)

    def broker(self, **kwargs):
        kwargs.setdefault("confirmer", lambda summary: self.asked.append(summary) or True)
        return Broker(self.tools, "dashboard", **kwargs)

    def test_always_asks_even_in_advanced_mode_with_every_grant(self):
        broker = self.broker(mode="advanced", grants=set(state.GRANTABLE), dry_run=False, guide=False)
        result = self.run_tool(broker)
        self.assertTrue(result.success)
        self.assertEqual(len(self.asked), 1)
        self.assertIn("Sign in", self.asked[0])
        self.assertEqual(len(self.pointer_calls), 1)

    def test_declining_does_not_click(self):
        broker = Broker(self.tools, "dashboard", confirmer=lambda s: False, mode="advanced",
                        grants=set(state.GRANTABLE), dry_run=False, guide=False)
        self.assertIsNone(self.run_tool(broker))
        self.assertEqual(self.pointer_calls, [])

    def test_guide_mode_refuses_before_the_handler(self):
        broker = self.broker(mode="advanced", grants=set(state.GRANTABLE), dry_run=False, guide=True)
        self.assertIsNone(self.run_tool(broker))
        self.assertIn("guide mode", broker.last_denial)
        self.assertEqual(self.pointer_calls, [])

    def test_dry_run_describes_and_does_not_click_or_ask(self):
        broker = self.broker(mode="advanced", grants=set(state.GRANTABLE), dry_run=True, guide=False)
        result = self.run_tool(broker)
        self.assertTrue(result.content.startswith(DRY_RUN_PREFIX))
        self.assertIn("would click the pixel (640, 360)", result.content)
        self.assertEqual(self.pointer_calls, [])
        self.assertEqual(self.asked, [])

    def test_an_mcp_client_cannot_approve_it(self):
        broker = Broker(self.tools, "mcp", mode="advanced", grants=set(state.GRANTABLE), dry_run=False, guide=False)
        self.assertIsNone(self.run_tool(broker))
        self.assertEqual(self.pointer_calls, [])

    def test_screen_look_asks_without_its_grant_and_runs_with_it(self):
        broker = self.broker(mode="assistant", grants=set(), dry_run=False, guide=False)
        self.assertTrue(self.run_tool(broker, "screen_look", question="what is here").success)
        self.assertEqual(len(self.asked), 1)
        self.asked.clear()
        broker = self.broker(mode="assistant", grants={"screen_capture"}, dry_run=False, guide=False)
        self.assertTrue(self.run_tool(broker, "screen_look", question="again").success)
        self.assertEqual(self.asked, [])


if __name__ == "__main__":
    unittest.main()
