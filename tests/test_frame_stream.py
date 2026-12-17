"""The model-facing frame source: change gate, heartbeat, ring, limits, Private mode, displays (fake capture only)."""
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from PIL import Image, ImageDraw  # noqa: E402

from jarvis_core import frame_stream as fs  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


class FakeScreen:
    """A synthetic desktop: a mid-grey screen with optional painted boxes. Never a real screenshot."""

    def __init__(self, size=(1920, 1080), origin=(0, 0)):
        self.size, self.origin, self.boxes, self.grabs = size, origin, [], 0

    def grab(self):
        self.grabs += 1
        image = Image.new("RGB", self.size, (90, 90, 90))
        draw = ImageDraw.Draw(image)
        for box, color in self.boxes:
            draw.rectangle(box, fill=color)
        return image

    def rect(self):
        return self.origin + self.size


def make(screen=None, clock=None, **kwargs):
    screen = screen or FakeScreen()
    clock = clock or Clock()
    kwargs.setdefault("limits", fs.Limits(fps=5.0))
    stream = fs.FrameStream(screen.grab, screen.rect, clock=clock, wall=clock, sleep=clock.sleep, **kwargs)
    stream.start()
    return stream, screen, clock


class GateTests(unittest.TestCase):
    def test_first_frame_kept_then_unchanged_dropped(self):
        stream, screen, clock = make()
        first = stream.step()
        self.assertEqual((first.seq, first.kind), (1, "first"))
        clock.t += 0.5
        self.assertIsNone(stream.step())
        self.assertEqual(stream.latest().seq, 1)

    def test_change_is_kept_with_a_changed_rect_near_it(self):
        stream, screen, clock = make()
        stream.step()
        screen.boxes = [((1500, 100, 1800, 300), (250, 250, 250))]
        clock.t += 0.5
        frame = stream.step()
        self.assertEqual(frame.kind, "change")
        left, top, right, bottom = frame.changed_rect
        scale = frame.scale
        self.assertLessEqual(left, 1500 * scale + 2 * 1280 / 96)
        self.assertGreaterEqual(right, 1800 * scale - 2 * 1280 / 96)
        self.assertLessEqual(top, 100 * scale + 2 * 720 / 60)
        self.assertGreaterEqual(bottom, 300 * scale - 2 * 720 / 60)

    def test_a_small_change_still_counts(self):
        stream, screen, clock = make()
        stream.step()
        screen.boxes = [((100, 100, 400, 300), (255, 255, 255))]  # a dialog-sized patch: mean diff is tiny
        clock.t += 0.5
        self.assertEqual(stream.step().kind, "change")

    def test_heartbeat_keeps_a_stale_view_fresh(self):
        stream, screen, clock = make()
        stream.step()
        clock.t += 1.0
        self.assertIsNone(stream.step())
        clock.t += 1.1
        beat = stream.step()
        self.assertEqual(beat.kind, "heartbeat")
        self.assertIsNone(beat.changed_rect)

    def test_force_keeps_an_unchanged_frame(self):
        stream, screen, clock = make()
        stream.step()
        clock.t += 0.5
        self.assertEqual(stream.step(force=True).seq, 2)


class RingAndGeometryTests(unittest.TestCase):
    def test_long_edge_at_most_1280_and_aspect_kept(self):
        stream, *_ = make(FakeScreen((3840, 2160)))
        frame = stream.step()
        self.assertEqual(frame.size, (1280, 720))
        self.assertAlmostEqual(frame.scale, 1280 / 3840)

    def test_small_screen_is_not_upscaled(self):
        stream, *_ = make(FakeScreen((800, 600)))
        self.assertEqual(stream.step().size, (800, 600))

    def test_ring_is_bounded_with_increasing_sequence_numbers_and_times(self):
        stream, screen, clock = make(limits=fs.Limits(fps=5.0, ring=3))
        frames = []
        for i in range(6):
            screen.boxes = [((0 if i % 2 else 1000, 0, 900 if i % 2 else 1900, 800), (255, 255, 255) if i % 3 else (0, 0, 0))]
            clock.t += 0.5
            frames.append(stream.step())
        self.assertEqual([f.seq for f in frames], [1, 2, 3, 4, 5, 6])
        self.assertEqual(len(stream._ring), 3)
        self.assertIsNone(stream.get(1))
        self.assertEqual(stream.get(6).seq, 6)
        self.assertTrue(all(a.mono < b.mono and a.taken_at < b.taken_at for a, b in zip(frames, frames[1:])))

    def test_negative_origin_maps_both_ways(self):
        stream, *_ = make(FakeScreen((3840, 1080), origin=(-1920, 0)))
        frame = stream.step()
        self.assertEqual(frame.to_screen(0, 0), (-1920, 0))
        x, y = frame.from_screen(-960, 540)
        self.assertEqual(frame.to_screen(x, y), (-960, 540))
        self.assertEqual(frame.to_screen(frame.size[0] // 2, 0)[0], 0)

    def test_displays_say_which_monitor_changed(self):
        monitors = [{"number": 1, "x": -1920, "y": 0, "width": 1920, "height": 1080},
                    {"number": 2, "x": 0, "y": 0, "width": 1920, "height": 1080}]
        screen = FakeScreen((3840, 1080), origin=(-1920, 0))
        stream, _, clock = make(screen, monitors=lambda: monitors)
        stream.step()
        screen.boxes = [((2400, 200, 3000, 600), (255, 255, 255))]  # image x 2400 = screen x 480, on monitor 2
        clock.t += 0.5
        self.assertEqual(stream.step().displays, (2,))
        screen.boxes += [((200, 800, 700, 1000), (0, 0, 0))]
        clock.t += 0.5
        self.assertEqual(stream.step().displays, (1,))   # only what changed since the last kept frame
        screen.boxes = [((200, 800, 3000, 1000), (255, 0, 255))]
        clock.t += 0.5
        self.assertEqual(stream.step().displays, (1, 2))


class LimitTests(unittest.TestCase):
    def test_fps_cap_applies_to_every_caller(self):
        stream, screen, clock = make(limits=fs.Limits(fps=2.0))
        stream.step()
        clock.t += 0.1
        self.assertIsNone(stream.step(force=True))
        self.assertEqual(screen.grabs, 1)
        clock.t += 0.5
        self.assertIsNotNone(stream.step(force=True))

    def test_hard_fps_cap_cannot_be_raised(self):
        self.assertEqual(fs.Limits(fps=500).clamped().fps, fs.HARD_MAX_FPS)
        self.assertEqual(fs.Limits(max_minutes=999).clamped().max_minutes, fs.HARD_MAX_MINUTES)

    def test_fresh_waits_out_the_cap(self):
        stream, screen, clock = make(limits=fs.Limits(fps=2.0))
        stream.step()
        before = clock.t
        frame = stream.fresh()
        self.assertEqual(frame.seq, 2)
        self.assertGreaterEqual(clock.t - before, 0.5)

    def test_max_minutes_stops_and_drops_frames(self):
        stream, screen, clock = make(limits=fs.Limits(fps=5.0, max_minutes=1, idle_stop_s=10_000))
        stream.step()
        clock.t += 61
        with self.assertRaises(fs.StreamStopped):
            stream.step()
        self.assertFalse(stream.running)
        self.assertIsNone(stream.latest())

    def test_idle_stop(self):
        stream, screen, clock = make(limits=fs.Limits(fps=5.0, idle_stop_s=30))
        stream.step()
        clock.t += 31
        with self.assertRaises(fs.StreamStopped):
            stream.step()
        self.assertFalse(stream.running)

    def test_touch_keeps_it_alive(self):
        stream, screen, clock = make(limits=fs.Limits(fps=5.0, idle_stop_s=30))
        for _ in range(4):
            clock.t += 20
            stream.touch()
            stream.step(force=True)
        self.assertTrue(stream.running)

    def test_emergency_stop_ends_it(self):
        paused = []
        stream, screen, clock = make(should_stop=lambda: bool(paused))
        stream.step()
        paused.append(1)
        clock.t += 1
        with self.assertRaises(fs.StreamStopped):
            stream.step()
        self.assertIsNone(stream.latest())

    def test_stop_drops_everything(self):
        stream, *_ = make()
        stream.planned = stream.step()
        stream.stop()
        self.assertIsNone(stream.latest())
        self.assertIsNone(stream.planned)
        with self.assertRaises(fs.StreamStopped):
            stream.step()

    def test_background_thread_runs_and_stops_cleanly(self):
        screen = FakeScreen((640, 360))
        stream = fs.FrameStream(screen.grab, screen.rect, limits=fs.Limits(fps=5.0))
        stream.start(thread=True)
        deadline = time.time() + 3
        while stream.latest() is None and time.time() < deadline:
            time.sleep(0.05)
        self.assertIsNotNone(stream.latest())
        stream.stop()
        self.assertIsNone(stream.latest())
        self.assertFalse([t for t in threading.enumerate() if t.name == "frame-stream" and t.is_alive()])

    def test_a_failed_grab_is_noted_not_fatal_in_the_loop(self):
        def broken():
            raise RuntimeError("locked")

        stream = fs.FrameStream(broken, lambda: (0, 0, 10, 10), limits=fs.Limits(fps=5.0))
        stream.start(thread=True)
        time.sleep(0.5)
        self.assertEqual(stream.last_error, "RuntimeError")
        self.assertTrue(stream.running)
        stream.stop()


class PrivateModeTests(unittest.TestCase):
    def setUp(self):
        self.screen = FakeScreen((1920, 1080))
        # the app's window is bright, everything else mid grey, a toast of another app sits on top of the app
        self.screen.boxes = [((200, 100, 1000, 700), (220, 40, 40))]
        self.app = {"process": "chrome.exe", "rect": (200, 100, 1000, 700), "minimized": False}
        self.other = {"process": "slack.exe", "rect": (1200, 100, 1800, 900), "minimized": False}
        self.toast = {"process": "slack.exe", "rect": (800, 500, 1100, 650), "minimized": False}

    def stream(self, windows, **kwargs):
        stream, _, self.clock = make(self.screen, windows=lambda: windows, private_app="Chrome.EXE", **kwargs)
        return stream

    def test_only_the_app_is_visible_everything_else_is_black(self):
        frame = self.stream([self.other, self.app]).step()
        image = frame.image
        self.assertEqual(image.size, (1280, 720))
        s = frame.scale
        self.assertEqual(image.getpixel((int(500 * s), int(300 * s))), (220, 40, 40))
        for point in ((1500, 400), (50, 50), (1100, 1000), (1900, 1070)):
            self.assertEqual(image.getpixel((int(point[0] * s), int(point[1] * s))), (0, 0, 0), point)
        self.assertTrue(frame.in_private_area(500 * s, 300 * s))
        self.assertFalse(frame.in_private_area(1500 * s, 400 * s))
        self.assertEqual(frame.private_app, "chrome.exe")

    def test_another_apps_window_over_the_app_stays_black(self):
        frame = self.stream([self.toast, self.app]).step()
        s = frame.scale
        self.assertEqual(frame.image.getpixel((int(900 * s), int(550 * s))), (0, 0, 0))
        self.assertFalse(frame.in_private_area(900 * s, 550 * s))
        self.assertEqual(frame.image.getpixel((int(500 * s), int(300 * s))), (220, 40, 40))

    def test_the_app_over_another_window_shows(self):
        over = dict(self.app, rect=(900, 450, 1300, 800))
        frame = self.stream([over, self.other]).step()
        s = frame.scale
        self.assertNotEqual(frame.image.getpixel((int(1000 * s), int(500 * s))), (0, 0, 0))
        self.assertTrue(frame.in_private_area(1000 * s, 500 * s))
        self.assertFalse(frame.in_private_area(1500 * s, 400 * s))

    def test_no_window_for_the_app_is_all_black_never_the_full_screen(self):
        frame = self.stream([self.other]).step()
        self.assertIsNone(frame.image.getbbox())          # every pixel is (0, 0, 0)
        self.assertEqual(frame.allowed_rects, ())
        self.assertFalse(frame.in_private_area(100, 100))

    def test_minimized_app_is_all_black(self):
        frame = self.stream([dict(self.app, minimized=True)]).step()
        self.assertIsNone(frame.image.getbbox())

    def test_window_list_failure_gives_no_frame(self):
        def broken():
            raise OSError("enumeration failed")

        stream, *_ = make(self.screen, windows=broken, private_app="chrome.exe")
        with self.assertRaises(fs.PrivateModeError):
            stream.step()
        self.assertIsNone(stream.latest())

    def test_private_mode_without_a_window_source_refuses_to_start(self):
        screen = FakeScreen()
        stream = fs.FrameStream(screen.grab, screen.rect, windows=None, private_app="chrome.exe")
        with self.assertRaises(fs.PrivateModeError):
            stream.start()

    def test_activity_outside_the_app_does_not_reach_the_gate(self):
        stream = self.stream([self.other, self.app])
        stream.step()
        self.screen.boxes += [((1300, 200, 1700, 800), (255, 255, 255))]  # changes inside the OTHER app only
        self.clock.t += 0.5
        self.assertIsNone(stream.step())

    def test_negative_origin_monitor_masks_correctly(self):
        screen = FakeScreen((3840, 1080), origin=(-1920, 0))
        screen.boxes = [((0, 0, 1000, 1000), (220, 40, 40))]       # on the left monitor
        windows = [{"process": "chrome.exe", "rect": (-1920, 0, -920, 1000), "minimized": False}]
        stream, *_ = make(screen, windows=lambda: windows, private_app="chrome.exe")
        frame = stream.step()
        s = frame.scale
        self.assertEqual(frame.image.getpixel((int(300 * s), int(300 * s))), (220, 40, 40))
        self.assertEqual(frame.image.getpixel((int(2500 * s), int(300 * s))), (0, 0, 0))


class NothingWrittenTests(unittest.TestCase):
    def test_no_disk_no_log_paths_in_the_source(self):
        source = (PROJECT / "jarvis_core" / "frame_stream.py").read_text(encoding="utf-8")
        code = "\n".join(line for line in source.splitlines() if not line.lstrip().startswith(("#", '"""')))
        for forbidden in (".save(", "open(", "logging", "print(", "tempfile", "write_bytes", "write_text", "state.audit"):
            self.assertNotIn(forbidden, code, forbidden)

    def test_running_it_writes_no_file(self):
        with tempfile.TemporaryDirectory() as folder:
            before = set(Path(folder).iterdir())
            with mock.patch.object(Image.Image, "save", side_effect=AssertionError("a frame was saved")):
                stream, screen, clock = make()
                stream.step()
                screen.boxes = [((0, 0, 500, 500), (255, 0, 0))]
                clock.t += 0.5
                stream.step()
                stream.stop()
            self.assertEqual(set(Path(folder).iterdir()), before)

    def test_repr_and_status_carry_no_pixels(self):
        stream, *_ = make()
        frame = stream.step()
        self.assertNotIn("Image", repr(frame))
        self.assertNotIn("image", str(stream.status()).lower())


class PatchChangedTests(unittest.TestCase):
    def frames(self):
        stream, screen, clock = make(FakeScreen((1280, 720)))
        a = stream.step()
        return stream, screen, clock, a

    def test_same_screen_is_unchanged_and_a_change_near_the_point_is_changed(self):
        stream, screen, clock, a = self.frames()
        clock.t += 1
        same = stream.step(force=True)
        self.assertFalse(fs.patch_changed(a, same, 640, 360))
        screen.boxes = [((600, 330, 700, 400), (255, 255, 255))]
        clock.t += 1
        moved = stream.step(force=True)
        self.assertTrue(fs.patch_changed(a, moved, 640, 360))
        self.assertFalse(fs.patch_changed(a, moved, 100, 100))   # far from the change

    def test_different_geometry_counts_as_changed(self):
        stream, *_ , a = self.frames()
        other, *_ = make(FakeScreen((1000, 600)))
        self.assertTrue(fs.patch_changed(a, other.step(), 10, 10))


if __name__ == "__main__":
    unittest.main()
