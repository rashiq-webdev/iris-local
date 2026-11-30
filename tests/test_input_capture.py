import io
import unittest
from unittest.mock import Mock, patch

from jarvis_core import connect_input as ci, input_capture_win as win
from jarvis_server import input_share as server


class CaptureTests(unittest.TestCase):
    def test_dwell_with_held_input_and_local_edge_release(self):
        send, install, stop = Mock(), Mock(), Mock()
        route = win.Routing("right", ci.Screen(10, 10), ci.Screen(10, 10), send, install, stop)
        route.sample(9, 4, True, 0)
        route.sample(9, 4, False, 249)
        route.sample(9, 4, True, 250)
        route.sample(9, 4, True, 499)
        install.assert_not_called()
        route.sample(9, 4, True, 500)
        install.assert_called_once_with()
        send.assert_called_once_with("enter", 9, 4)
        route.motion(0, 1, 501)
        stop.assert_not_called()
        route.motion(-1, 0, 502)
        stop.assert_called_once_with("edge", (9, 5))

    def test_idle_releases_without_parent_ack(self):
        stop = Mock()
        route = win.Routing("top", ci.Screen(8, 8), ci.Screen(16, 16), Mock(), Mock(), stop)
        route.sample(3, 0, True, 100)
        route.sample(3, 0, True, 350)
        route.poll(ci.IDLE_MS + 350)
        stop.assert_called_once_with("timeout", None)

    def test_indicator_and_local_chords(self):
        self.assertEqual(win.indicator_text("Tablet"),
                         "Sharing keyboard and mouse with Tablet - press Ctrl+Alt+Shift+Esc to stop")
        self.assertEqual(win.escape({0xA3, 0xA4}, 0x7B), "takeback")
        self.assertEqual(win.escape({0xA2, 0xA5, 0xA1}, 0x1B), "takeback")
        self.assertEqual(win.escape({0x11, 0x12, 0x10}, 0x4A), "emergency")
        self.assertIsNone(win.escape({0x11, 0x12}, 0x4A))

    def fake(self, transcript, exit_code=0):
        self.enterContext(patch.object(server.device_commands, "InputChannel"))
        self.enterContext(patch.object(server.state, "audit"))
        self.enterContext(patch.object(server, "_millis", return_value=300))
        self.pause = Mock()
        self.probe = self.enterContext(patch.object(server, "_emergency_probe", return_value=self.pause))
        self.session = server.Session("phone", "right")
        self.enterContext(patch.object(server, "_active", self.session))
        self.child = Mock()
        self.child.stdout = io.BytesIO(transcript)
        self.child.stdin.write.side_effect = len
        self.child.poll.return_value = exit_code
        self.child.wait.return_value = exit_code
        self.enterContext(patch.object(server.subprocess, "CREATE_NO_WINDOW", 0x08000000, create=True))
        self.spawn = self.enterContext(patch.object(server.subprocess, "Popen", return_value=self.child))

    def test_negotiated_pipe_and_emergency_dispatch(self):
        self.fake(b"300 ready 10 10\n300 enter 9 5\n300 input 2 4 1\n", 42)
        self.assertFalse(server.receiver_ready("other", self.session.id, 1, [10, 10]))
        self.assertTrue(server.receiver_ready("phone", self.session.id, 1, [10, 10]))
        server._run_capture(self.session)
        self.child.stdin.write.assert_called_once_with(b"arm 10 10\n")
        self.assertEqual(self.spawn.call_args.kwargs["creationflags"], 0x08000000)
        # Frames go out on the input socket now (o1): the key after the entry move is sequence 2.
        self.assertEqual(list(self.session.channel.send_frames.call_args_list[-1].args[0]),
                         [ci.pack_event(2, ci.Kind.KEY, 4, 1)])
        self.session.channel.close.assert_called_once_with((ci.pack_event(3, ci.Kind.RELEASE),))
        self.pause.assert_called_once_with()
        self.assertIsNone(server._active)

    def test_no_receiver_confirmation(self):
        self.fake(b"300 ready 10 10\n300 enter 9 5\n")
        server._run_capture(self.session)
        self.child.stdin.write.assert_called_once_with(b"ok\n")
        self.session.channel.send.assert_not_called()

    def test_missing_emergency_path(self):
        self.fake(b"300 ready 10 10\n")
        self.probe.return_value = None
        self.assertTrue(server.receiver_ready("phone", self.session.id, 1))
        server._run_capture(self.session)
        self.child.stdin.write.assert_not_called()
        self.session.channel.send.assert_not_called()

    def test_stale_input_closes_without_forwarding(self):
        self.fake(b"300 ready 10 10\n200 enter 9 5\n")
        self.assertTrue(server.receiver_ready("phone", self.session.id, 1))
        server._run_capture(self.session)
        self.child.stdin.write.assert_called_once_with(b"arm 1080 1920\n")
        self.session.channel.send_frames.assert_not_called()  # the stale entry is never forwarded
        self.assertIsNone(server._active)
