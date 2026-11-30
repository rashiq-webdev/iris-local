"""C11 protocol tests. All clocks, positions and receiver actions are synthetic."""

import unittest

from jarvis_core import connect_input as c


LOCAL = c.Screen(101, 51)
REMOTE = c.Screen(21, 41)


class InputShareTests(unittest.TestCase):
    def start(self):
        share = c.InputShare("right", LOCAL, REMOTE)
        self.assertEqual(share.local_point(100, 25, 0), ())
        frames = share.local_point(100, 25, 250)
        self.assertEqual(share.phase, "sharing")
        return share, frames

    def test_mapping(self):
        self.assertEqual(c.map_point(-8, 1000, LOCAL, REMOTE), (0, 40))
        self.assertEqual(c.map_point(100, 50, LOCAL, REMOTE), (20, 40))
        self.assertEqual(c.map_point(1, 1, c.Screen(3, 3), c.Screen(4, 4)), (2, 2))
        self.assertEqual(c.map_point(0, 50, c.Screen(1, 51), c.Screen(80, 1)), (0, 0))
        self.assertEqual(c.Screen(65536, 1).clamp(65536, -1), (65535, 0))
        for bad in (0, -1, True, 2.0, 65537):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                c.Screen(1, bad)

    def test_four_edges_dwell_cancel_entry_and_return(self):
        cases = [
            ("right", (100, 25), (0, 20), (-1, 30), (100, 38)),
            ("left", (0, 25), (20, 20), (21, 30), (0, 38)),
            ("bottom", (50, 50), (10, 0), (5, -1), (25, 50)),
            ("top", (50, 0), (10, 40), (5, 41), (25, 0)),
        ]
        for edge, local, entry, beyond, back in cases:
            with self.subTest(edge=edge):
                share = c.InputShare(edge, LOCAL, REMOTE)
                self.assertEqual(share.local_point(*local, 0), ())
                self.assertEqual(share.local_point(50, 25, 249), ())
                self.assertEqual(share.local_point(*local, 300), ())
                self.assertEqual(share.local_point(*local, 549), ())
                frames = share.local_point(*local, 550)
                self.assertEqual(c.unpack_event(frames[0]), (1, c.Kind.MOVE, *entry))
                self.assertEqual(share.motion(*entry, 560), ())
                self.assertEqual(share.motion(*beyond, 561), (c.pack_event(2, c.Kind.RELEASE),))
                self.assertEqual(share.return_point, back)
                self.assertEqual((share.phase, share.reason), ("closed", "edge"))

    def test_wire_format_and_validation(self):
        self.assertEqual(c.pack_event(0x01020304, c.Kind.MOVE, 256, 65535),
                         bytes.fromhex("01020304 01 0100 ffff"))
        for kind, a, b in ((c.Kind.KEY, 231, 0), (c.Kind.BUTTON, 3, 1),
                           (c.Kind.WHEEL, 15, 0), (c.Kind.RELEASE, 0, 0)):
            self.assertEqual(c.unpack_event(c.pack_event(7, kind, a, b)), (7, kind, a, b))
        for args in ((0, 1, 0, 0), (1 << 32, 1, 0, 0), (1, 6, 0, 0), (1, 1, -1, 0),
                     (1, 2, 116, 0), (1, 3, 4, 1), (1, 4, 0, 1), (1, 5, 0, True)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                c.pack_event(*args)

        for bad in (b"", bytes(10), bytes(9), bytes.fromhex("00000001 ff 0000 0000"),
                    bytes.fromhex("00000001 05 0000 0001")):
            with self.subTest(frame=bad), self.assertRaises(ValueError):
                c.unpack_event(bad)

    def test_motion_coalesces_and_precedes_click(self):
        share, _ = self.start()
        self.assertEqual(share.motion(1, 2, 251), ())
        self.assertEqual(share.motion(5, 6, 260), ())
        self.assertEqual(share.poll(266), ())
        self.assertEqual(c.unpack_event(share.poll(267)[0]), (1, c.Kind.MOVE, 5, 6))  # moves keep the discrete sequence
        self.assertEqual(share.motion(8, 9, 268), ())
        frames = share.input(c.Kind.BUTTON, 1, 1, 268)
        self.assertEqual(list(map(c.unpack_event, frames)),
                         [(1, c.Kind.MOVE, 8, 9), (2, c.Kind.BUTTON, 1, 1)])
        self.assertEqual(share.poll(500), ())

    def test_stop_is_immediate_and_terminal(self):
        for reason in ("hotkey", "emergency", "disconnect", "revoked"):
            with self.subTest(reason=reason):
                armed = c.InputShare("left", LOCAL, REMOTE)
                self.assertEqual(armed.local_point(0, 0, 0), ())
                self.assertEqual(armed.stop(reason), ())
                self.assertEqual(armed.local_point(0, 0, 999), ())
                share, _ = self.start()
                self.assertEqual(share.motion(5, 5, 251), ())
                self.assertEqual(share.stop(reason), (c.pack_event(2, c.Kind.RELEASE),))
                self.assertEqual(share.stop("disconnect"), ())
                self.assertEqual((share.poll(300), share.reason), ((), reason))

    def test_timeout_even_if_the_timer_runs_late(self):
        due = c.IDLE_MS + 250
        for late in (lambda s: s.poll(due), lambda s: s.motion(1, 1, due),
                     lambda s: s.input(c.Kind.KEY, 4, 1, due)):
            share, _ = self.start()
            self.assertEqual(share.poll(due - 1), ())
            self.assertEqual(late(share), (c.pack_event(2, c.Kind.RELEASE),))
            self.assertEqual(share.reason, "timeout")

    def test_burst_limit_always_allows_release_and_refills(self):
        share, _ = self.start()
        for seq in range(2, 33):
            self.assertEqual(c.unpack_event(share.input(c.Kind.KEY, 4, seq % 2, 250)[0])[0], seq)
        self.assertEqual(share.input(c.Kind.KEY, 4, 0, 250), (c.pack_event(33, c.Kind.RELEASE),))
        self.assertEqual(share.reason, "limit")
        share, _ = self.start()
        for _ in range(31):
            share.input(c.Kind.WHEEL, 1, 1, 250)
        self.assertEqual(share.input(c.Kind.WHEEL, 1, 0, 259), (c.pack_event(33, c.Kind.WHEEL, 1, 0),))


class ReceiverTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.receiver = c.Receiver(REMOTE, self.apply, lambda: self.events.append("release"))

    def apply(self, kind, a, b):
        self.events.append((kind, a, b))

    def deliver(self, seq, kind, a=0, b=0, now=100):
        self.receiver.receive(c.pack_event(seq, kind, a, b), now)

    def test_release_cleans_up_held_inputs_once_and_ignores_late_data(self):
        self.deliver(1, c.Kind.MOVE, 20, 40)
        self.deliver(2, c.Kind.KEY, 224, 1)
        self.deliver(3, c.Kind.BUTTON, 1, 1)
        self.deliver(4, c.Kind.RELEASE)
        self.deliver(5, c.Kind.KEY, 4, 1)
        self.receiver.close()
        self.assertEqual(self.events, [(c.Kind.MOVE, 20, 40), (c.Kind.KEY, 224, 1),
                                      (c.Kind.BUTTON, 1, 1), "release"])

    def test_receiver_timeout_uses_last_accepted_frame(self):
        self.deliver(1, c.Kind.MOVE)
        self.deliver(2, c.Kind.KEY, 4, 1, 110)
        self.receiver.poll(c.IDLE_MS + 109)
        self.assertFalse(self.receiver.closed)
        self.deliver(3, c.Kind.KEY, 4, 0, c.IDLE_MS + 110)
        self.assertEqual(self.events, [(c.Kind.MOVE, 0, 0), (c.Kind.KEY, 4, 1), "release"])
        self.assertTrue(self.receiver.closed)

    def test_protocol_errors_close_before_dispatch(self):
        for frame in (c.pack_event(3, c.Kind.MOVE),  # a move at the current sequence (1) is valid now: coalescible
                      c.pack_event(2, c.Kind.MOVE, 21, 40), b"truncated!",
                      bytes.fromhex("00000002 02 0004 0002")):
            with self.subTest(frame=frame):
                events = []
                receiver = c.Receiver(REMOTE, lambda *event: events.append(event),
                                      lambda: events.append("release"))
                receiver.receive(c.pack_event(1, c.Kind.MOVE), 0)
                with self.assertRaises(ValueError):
                    receiver.receive(frame, 1)
                receiver.receive(c.pack_event(2, c.Kind.KEY, 4, 1), 2)
                self.assertEqual(events, [(c.Kind.MOVE, 0, 0), "release"])

    def test_first_frame_requires_position(self):
        with self.assertRaises(ValueError):
            self.deliver(1, c.Kind.BUTTON, 1, 1)
        self.assertEqual(self.events, ["release"])

    def test_adapter_failure_releases_even_after_partial_application(self):
        def fail(*_):
            raise OSError("service stopped")

        self.receiver.apply = fail
        with self.assertRaises(OSError):
            self.deliver(1, c.Kind.MOVE)
        self.assertTrue(self.receiver.closed)
        self.assertEqual(self.events, ["release"])

    def test_receiver_enforces_its_own_budget(self):
        self.deliver(1, c.Kind.MOVE)
        for seq in range(2, 33):
            self.deliver(seq, c.Kind.WHEEL, 1, 0)
        with self.assertRaises(ValueError):
            self.deliver(33, c.Kind.WHEEL, 1, 0)
        self.assertEqual(self.events[-1], "release")


if __name__ == "__main__":
    unittest.main()
