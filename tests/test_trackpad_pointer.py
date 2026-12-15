"""The phone's Trackpad mode: Windows keeps the pointer hidden ("suppressed") after touch or pen input and while typing, and
SetCursorPos does not bring it back, so the phone moved a pointer nobody could see (on the PC or in the video). remote_screen now
follows every pointer move with a real absolute mouse move. The Windows calls are faked: the real pointer never moves."""
import sys as _sys
import unittest as _unittest

if _sys.platform != "win32":
    raise _unittest.SkipTest("Windows-only feature: not available on Linux yet (see docs/linux/LINUX_SUPPORT.md)")
import sys
import unittest
from pathlib import Path
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import remote_screen  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402
from tests.test_remote_input import FakeUser32  # noqa: E402


class ShowingTheHiddenPointer(IsolatedState):
    def setUp(self):
        super().setUp()
        self.user32 = FakeUser32()
        for patch in (mock.patch.object(remote_screen, "user32", self.user32),
                      mock.patch.object(remote_screen, "virtual_screen", return_value=(0, 0, 1920, 1080)),
                      mock.patch.object(remote_screen, "_cursor", side_effect=lambda: tuple(self.user32.cursor)),
                      mock.patch.object(remote_screen, "_DpiAware", mock.MagicMock())):
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_trackpad_move_sends_a_real_absolute_mouse_move_and_ends_at_the_exact_spot(self):
        remote_screen.do_input("move_by", dx=0.05, dy=0.0)
        self.assertEqual(len(self.user32.moves), 1)
        flags, nx, ny = self.user32.moves[0]
        self.assertEqual(flags, remote_screen.MOVE | remote_screen.ABSOLUTE | remote_screen.VIRTUALDESK)
        self.assertEqual(self.user32.cursor[0], 960 + int(0.05 * 1920))
        self.assertAlmostEqual(nx, self.user32.cursor[0] * 65535 / 1919, delta=40)
        self.assertAlmostEqual(ny, 540 * 65535 / 1079, delta=40)

    def test_a_positioned_move_and_click_do_the_same(self):
        remote_screen.do_input("move", x=0.25, y=0.75)
        self.assertEqual(len(self.user32.moves), 1)
        self.assertEqual(self.user32.cursor, [479, 809])  # fractions map over width-1 and height-1 pixels, as before
        remote_screen.do_input("click", x=0.5, y=0.5)
        self.assertEqual(len(self.user32.moves), 2)
        self.assertEqual(self.user32.buttons[-2:], [remote_screen.LEFT_DOWN, remote_screen.LEFT_UP])

    def test_the_normalised_coordinates_stay_inside_the_range_at_every_edge(self):
        for fx, fy in ((0.0, 0.0), (1.0, 1.0), (0.0, 1.0), (1.0, 0.0)):
            self.user32.moves.clear()
            remote_screen.do_input("move", x=fx, y=fy)
            _, nx, ny = self.user32.moves[0]
            self.assertTrue(0 <= nx <= 65535 and 0 <= ny <= 65535, (fx, fy, nx, ny))

    def test_a_secondary_monitor_to_the_left_normalises_over_the_whole_desktop(self):
        with mock.patch.object(remote_screen, "virtual_screen", return_value=(-1920, 0, 3840, 1080)):
            remote_screen._show_pointer(-1920, 0)
            remote_screen._show_pointer(1919, 1079)
        self.assertEqual([(m[1], m[2]) for m in self.user32.moves], [(0, 0), (65535, 65535)])


if __name__ == "__main__":
    unittest.main()
