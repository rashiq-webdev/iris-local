import sys
import unittest

from jarvis_core import input_watch, screen_lock, state
from jarvis_core.input_watch import Arbiter, VK_ESCAPE


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


class ArbiterTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.stops = []
        self.busy, self.acting = True, False
        self.arbiter = Arbiter(self.stops.append, lambda: self.busy, lambda: self.acting, self.clock)

    def test_escape_twice_within_a_second_stops_a_running_request(self):
        self.arbiter.key(VK_ESCAPE)
        self.clock.t += 0.6
        self.arbiter.key(VK_ESCAPE)
        self.assertEqual(self.stops, ["Esc pressed twice"])

    def test_escape_twice_does_nothing_when_nothing_is_running(self):
        self.busy = False
        self.arbiter.key(VK_ESCAPE)
        self.arbiter.key(VK_ESCAPE)
        self.assertEqual(self.stops, [])

    def test_slow_or_single_escape_is_ignored(self):
        self.arbiter.key(VK_ESCAPE)
        self.clock.t += 1.5
        self.arbiter.key(VK_ESCAPE)
        self.assertEqual(self.stops, [])
        self.clock.t += 0.5
        self.arbiter.key(VK_ESCAPE)             # the second of a new pair
        self.assertEqual(len(self.stops), 1)
        self.clock.t += 0.2
        self.arbiter.key(VK_ESCAPE)             # a third press starts over, not a second stop
        self.assertEqual(len(self.stops), 1)

    def test_injected_input_is_never_the_user(self):
        self.acting = True
        self.arbiter.key(0x41, injected=True)
        self.arbiter.button(injected=True)
        for _ in range(10):
            self.arbiter.move(injected=True)
        self.arbiter.key(VK_ESCAPE, injected=True)
        self.arbiter.key(VK_ESCAPE, injected=True)
        self.assertEqual(self.stops, [])

    def test_a_key_or_click_while_iris_acts_stops_it(self):
        self.acting = True
        self.arbiter.key(0x41)
        self.arbiter.button()
        self.assertEqual(len(self.stops), 2)

    def test_the_same_input_while_iris_is_idle_is_ignored(self):
        self.arbiter.key(0x41)
        self.arbiter.button()
        for _ in range(5):
            self.arbiter.move()
        self.assertEqual(self.stops, [])

    def test_holding_a_modifier_is_not_typing(self):
        self.acting = True
        for vk in (0x10, 0x11, 0xA2, 0x5B):
            self.arbiter.key(vk)
        self.assertEqual(self.stops, [])

    def test_mouse_needs_three_moves_in_a_quarter_second(self):
        self.acting = True
        self.arbiter.move()
        self.clock.t += 0.1
        self.arbiter.move()
        self.assertEqual(self.stops, [])
        self.clock.t += 0.1
        self.arbiter.move()
        self.assertEqual(self.stops, ["mouse moved while Iris was acting"])

    def test_slow_drift_does_not_count(self):
        self.acting = True
        for _ in range(8):
            self.arbiter.move()
            self.clock.t += 0.2
        self.assertEqual(self.stops, [])


class WiringTests(unittest.TestCase):
    def test_screen_lock_reports_when_iris_is_acting(self):
        seen = []

        @screen_lock.exclusive(wait=1)
        def act():
            seen.append(screen_lock.acting())

        self.assertFalse(screen_lock.acting())
        act()
        self.assertEqual(seen, [True])
        self.assertFalse(screen_lock.acting())

    def test_screen_lock_resets_after_an_error(self):
        @screen_lock.exclusive(wait=1)
        def fail():
            raise RuntimeError("x")

        with self.assertRaises(RuntimeError):
            fail()
        self.assertFalse(screen_lock.acting())

    def test_active_requests_counts_running_ones_and_stop_reaches_them(self):
        before = state.active_requests()
        token = state.start_request("phone")
        try:
            self.assertEqual(state.active_requests(), before + 1)
            self.assertGreaterEqual(state.cancel_requests(), 1)
            self.assertTrue(token.cancelled)
        finally:
            state.finish_request(token)
        self.assertEqual(state.active_requests(), before)

    @unittest.skipUnless(sys.platform == "win32", "Windows hooks")
    def test_hooks_install_and_remove_on_windows(self):
        watcher = input_watch.Watcher(input_watch.Arbiter(lambda r: None, lambda: False, lambda: False))
        try:
            self.assertTrue(watcher.start())
        finally:
            watcher.stop()

    @unittest.skipIf(sys.platform == "win32", "not Windows")
    def test_not_started_off_windows(self):
        self.assertFalse(input_watch.Watcher(None).start())


if __name__ == "__main__":
    unittest.main()
