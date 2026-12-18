"""Confirmation pill adapter (jarvis_core/confirm_pill.py): every outcome and every channel rule, with a fake clock."""
from functools import partial
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import confirm_pill, permissions, pill, state  # noqa: E402
from jarvis_core.broker import Broker  # noqa: E402
from jarvis_core.tooling import Assessment, ToolDef  # noqa: E402


class FakeClock:
    """time and sleep in one: sleeping moves the clock, and `at` runs a callback when that time is reached."""

    def __init__(self):
        self.t = 1000.0
        self.events = []

    def now(self):
        return self.t

    def at(self, seconds, action):
        self.events.append((self.t + seconds, action))

    def sleep(self, seconds):
        self.t += seconds
        for event in [e for e in self.events if e[0] <= self.t]:
            self.events.remove(event)
            event[1]()


class Base(unittest.TestCase):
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
        self.clock = FakeClock()
        self.store = pill.PillStore()
        self.store.feed(0, now=self.clock.now())  # the desktop pill window is reading the feed
        self.flags = {"paused": False, "cancelled": False}

    def ask(self, risk="consequential", summary="Send the email to Sam", settings=None):
        return confirm_pill.ask(summary, risk, settings=settings or {"confirm_pill": True, "confirm_pill_seconds": 5},
                                store=self.store, clock=self.clock.now, sleep=self.clock.sleep,
                                paused=lambda: self.flags["paused"], cancelled=lambda: self.flags["cancelled"])

    def only_pill(self):
        return self.store.feed(0, now=self.clock.now())["pills"][0]

    def tap_later(self, seconds, tap):
        self.clock.at(seconds, lambda: self.store.tap(self.only_pill()["id"], tap, now=self.clock.now()))


class OutcomeTests(Base):
    def test_now_approves_before_the_countdown_ends(self):
        self.tap_later(2, "now")
        self.assertIs(self.ask(), True)
        self.assertEqual(self.only_pill()["outcome"], "now")
        self.assertLess(self.clock.t, 1003.0)

    def test_cancel_denies(self):
        self.tap_later(1, "cancel")
        self.assertIs(self.ask(), False)
        self.assertEqual(self.only_pill()["outcome"], "cancelled")

    def test_consequential_timeout_denies(self):
        self.assertIs(self.ask("consequential"), False)
        self.assertEqual(self.only_pill()["outcome"], "expired")
        self.assertGreaterEqual(self.clock.t, 1005.0)

    def test_routine_timeout_goes_ahead_and_says_so(self):
        self.assertIs(self.ask("routine", "Click Search"), True)
        row = self.only_pill()
        self.assertEqual(row["outcome"], "expired")
        self.assertTrue(row["proceeds"])
        self.assertIn("unless you cancel", row["summary"])

    def test_routine_cancel_still_denies(self):
        self.tap_later(1, "cancel")
        self.assertIs(self.ask("routine", "Click Search"), False)

    def test_consequential_pill_says_it_cancels_itself(self):
        self.tap_later(1, "now")
        self.ask()
        row = self.only_pill()
        self.assertFalse(row["proceeds"])
        self.assertIn("cancelled", row["summary"])
        self.assertLessEqual(len(row["summary"]), pill.MAX_SUMMARY)

    def test_advanced_and_read_never_become_pills(self):
        self.assertIsNone(self.ask("advanced"))
        self.assertIsNone(self.ask("read"))
        self.assertEqual(self.store.feed(0, now=self.clock.now())["pills"], [])

    def test_no_pill_window_watching_falls_back(self):
        self.clock.t += 60  # the last feed read is a minute old
        self.assertIsNone(self.ask())

    def test_a_long_multiline_summary_is_cut_to_one_short_line(self):
        self.tap_later(1, "now")
        self.ask(summary="Delete everything\u202e in the folder " + "x" * 400 + "\n\nAsked because: it was read")
        row = self.only_pill()
        self.assertNotIn("\n", row["summary"])
        self.assertLessEqual(len(row["summary"]), pill.MAX_SUMMARY)
        self.assertNotIn("\u202e", row["summary"])


class StopTests(Base):
    def test_pause_or_emergency_stop_cancels_the_open_pill(self):
        self.clock.at(1, lambda: self.flags.update(paused=True))
        self.assertIs(self.ask(), False)
        self.assertEqual(self.only_pill()["outcome"], "cancelled")

    def test_stop_of_the_request_cancels_the_open_pill(self):
        self.clock.at(1.5, lambda: self.flags.update(cancelled=True))
        self.assertIs(self.ask("routine", "Click Search"), False)  # even a routine pill does not go ahead
        self.assertEqual(self.only_pill()["outcome"], "cancelled")

    def test_stop_before_the_pill_opens_is_cancelled_at_once(self):
        self.flags["paused"] = True
        self.assertIs(self.ask(), False)
        self.assertEqual(self.only_pill()["outcome"], "cancelled")

    def test_cancel_all_marks_every_pending_pill_cancelled(self):
        a = self.store.create("one", 5, now=self.clock.now())
        b = self.store.create("two", 5, now=self.clock.now())
        self.store.tap(b["id"], "now", now=self.clock.now())
        self.assertEqual(self.store.cancel_all(self.clock.now()), 1)
        outcomes = {p["id"]: p["outcome"] for p in self.store.feed(0, now=self.clock.now())["pills"]}
        self.assertEqual(outcomes, {a["id"]: "cancelled", b["id"]: "now"})

    def test_a_cancelled_pill_cannot_be_approved_later(self):
        row = self.store.create("x", 5, now=self.clock.now())
        self.store.cancel(row["id"], self.clock.now())
        with self.assertRaises(pill.GuideError):
            self.store.tap(row["id"], "now", now=self.clock.now())


class RuleTests(Base):
    TOKEN = type("Token", (), {"desktop_pc": True})()
    ON = {"confirm_pill": True}

    def eligible(self, channel="phone", risk="consequential", **extra):
        extra.setdefault("token", self.TOKEN)
        extra.setdefault("settings", self.ON)
        return confirm_pill.eligible(channel, risk, **extra)

    def test_default_is_off(self):
        self.assertIs(state.DEFAULTS["confirm_pill"], False)
        self.assertFalse(self.eligible(settings={}))
        self.assertFalse(self.eligible(settings={"confirm_pill": "true"}))

    def test_only_the_desktop_origin_on_a_desktop_channel_qualifies(self):
        self.assertTrue(self.eligible("phone"))
        self.assertTrue(self.eligible("dashboard"))
        for channel in ("voice", "mcp", "terminal", "json", "unattended"):
            self.assertFalse(self.eligible(channel), channel)
        self.assertFalse(self.eligible(token=type("Token", (), {"desktop_pc": False})()))
        self.assertFalse(self.eligible(token=None))

    def test_advanced_and_must_ask_keep_the_modal(self):
        self.assertFalse(self.eligible(risk="advanced"))
        self.assertFalse(self.eligible(must_ask=True))
        self.assertTrue(self.eligible(risk="routine"))

    def test_countdown_is_clamped_to_3_to_15(self):
        for value, want in ((5, 5), (3, 3), (15, 15), (1, 3), (0, 3), (99, 15), (7.9, 7), ("x", 5), (None, 5), (True, 5)):
            self.assertEqual(confirm_pill.countdown({"confirm_pill_seconds": value}), want, value)
        self.assertEqual(confirm_pill.countdown({}), 5)

    def test_pill_results_are_this_pc_only(self):
        rule = permissions.ACTIONS["guide.pill"]
        self.assertTrue(rule.needs_this_pc({}))
        refused = permissions.authorize("guide.pill", {}, permissions.Caller(channel="phone", device="d1", this_pc=False))
        self.assertIsNotNone(refused)
        self.assertEqual(refused[1], 403)
        self.assertIsNone(permissions.authorize("guide.pill", {}, permissions.Caller(channel="desktop", this_pc=True)))


class BrokerWiringTests(Base):
    """The Broker's approval step: pill when every rule holds, the old confirmer otherwise."""

    def setUp(self):
        super().setUp()
        state.save_settings({**state.load_settings(), "mode": "assistant", "confirm_pill": True, "confirm_pill_seconds": 5})
        self.modal = []
        self.tools = [ToolDef("send", "s", lambda: {"ok": True}, risk=lambda a: Assessment("consequential", "Send the email")),
                      ToolDef("tap", "t", lambda: {"ok": True}, risk=lambda a: Assessment("routine", "Click Search"))]
        patch = mock.patch.object(confirm_pill, "ask", partial(
            confirm_pill.ask, store=self.store, clock=self.clock.now, sleep=self.clock.sleep))
        patch.start()
        self.addCleanup(patch.stop)

    def broker(self, channel="phone", desktop=True):
        token = state.CancelToken(channel)
        token.desktop_pc = desktop
        broker = Broker(self.tools, channel, confirmer=lambda summary: self.modal.append(summary) or True, cancel=token)
        return broker

    def test_desktop_approval_is_a_pill_and_now_allows(self):
        self.tap_later(1, "now")
        self.assertTrue(self.broker().before_tool_call("send", {}))
        self.assertEqual(self.modal, [])
        self.assertEqual(self.only_pill()["summary"].split(".")[0], "Send the email")

    def test_desktop_timeout_denies_and_never_opens_the_modal(self):
        broker = self.broker()
        self.assertFalse(broker.before_tool_call("send", {}))
        self.assertEqual(self.modal, [])
        self.assertEqual(broker.last_denial, "you declined the confirmation")

    def test_cancel_denies(self):
        self.tap_later(1, "cancel")
        self.assertFalse(self.broker().before_tool_call("send", {}))

    def test_setting_off_uses_the_modal(self):
        state.save_settings({**state.load_settings(), "confirm_pill": False})
        self.assertTrue(self.broker().before_tool_call("send", {}))
        self.assertEqual(len(self.modal), 1)
        self.assertEqual(self.store.feed(0, now=self.clock.now())["pills"], [])

    def test_phone_origin_uses_the_confirmer(self):
        self.assertTrue(self.broker("phone", desktop=False).before_tool_call("send", {}))
        self.assertEqual(len(self.modal), 1)

    def test_voice_and_mcp_never_use_the_pill(self):
        voice = self.broker("voice", desktop=True)
        self.assertFalse(voice.before_tool_call("send", {}))  # voice cannot approve consequential actions at all
        mcp = self.broker("mcp", desktop=True)
        self.assertFalse(mcp.before_tool_call("send", {}))
        self.assertEqual(self.store.feed(0, now=self.clock.now())["pills"], [])
        self.assertEqual(self.modal, [])

    def test_advanced_tier_keeps_the_modal(self):
        self.tools.append(ToolDef("wipe", "w", lambda: {}, risk=lambda a: Assessment("advanced", "Wipe the disk")))
        state.save_settings({**state.load_settings(), "mode": "advanced"})
        self.assertTrue(self.broker().before_tool_call("wipe", {}))
        self.assertEqual(len(self.modal), 1)
        self.assertEqual(self.store.feed(0, now=self.clock.now())["pills"], [])

    def test_a_must_ask_call_keeps_the_modal(self):
        broker = self.broker()
        broker.always_confirm = True
        self.assertTrue(broker.before_tool_call("send", {}))
        self.assertEqual(len(self.modal), 1)
        self.assertEqual(self.store.feed(0, now=self.clock.now())["pills"], [])

    def test_untrusted_content_gate_keeps_the_modal(self):
        broker = self.broker()
        with mock.patch("jarvis_core.taint.needs_approval", return_value="it came from a web page"):
            self.assertTrue(broker.before_tool_call("send", {}))
        self.assertEqual(len(self.modal), 1)

    def test_no_pill_window_means_the_modal(self):
        self.clock.t += 120
        self.assertTrue(self.broker().before_tool_call("send", {}))
        self.assertEqual(len(self.modal), 1)

    def test_emergency_stop_during_a_pill_denies(self):
        self.clock.at(1, state.pause)
        self.addCleanup(state.resume)
        self.assertFalse(self.broker().before_tool_call("send", {}))
        self.assertEqual(self.only_pill()["outcome"], "cancelled")

    def test_stopping_the_request_during_a_pill_denies(self):
        broker = self.broker()
        self.clock.at(1, broker.cancel.cancel)
        self.assertFalse(broker.before_tool_call("send", {}))
        self.assertEqual(self.only_pill()["outcome"], "cancelled")


class OriginMarkTests(unittest.TestCase):
    """jarvis_server/voice.py marks only a typed request from the desktop app on this PC."""

    def mark(self, caller, data=None, stream_key=""):
        from jarvis_server import voice

        token = state.CancelToken("phone")
        with mock.patch.object(voice.web, "caller", return_value=caller):
            voice._mark_desktop(object(), data or {}, token, stream_key)
        return token.desktop_pc

    def test_desktop_on_this_pc_is_marked(self):
        self.assertTrue(self.mark(permissions.Caller(channel="desktop", this_pc=True)))

    def test_phone_remote_web_spoken_and_live_are_not(self):
        self.assertFalse(self.mark(permissions.Caller(channel="phone", device="d1")))
        self.assertFalse(self.mark(permissions.Caller(channel="desktop", this_pc=False)))
        self.assertFalse(self.mark(permissions.Caller(channel="web", this_pc=True)))
        self.assertFalse(self.mark(permissions.Caller(channel="desktop", this_pc=True), {"spoken": True}))
        self.assertFalse(self.mark(permissions.Caller(channel="desktop", this_pc=True), stream_key="live:abc"))

    def test_a_new_token_is_not_marked(self):
        self.assertFalse(state.CancelToken("phone").desktop_pc)


if __name__ == "__main__":
    unittest.main()
