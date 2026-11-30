"""Exercise the Windows CCD records against an in-memory display driver."""
import tempfile
import unittest
from contextlib import ExitStack, nullcontext
from pathlib import Path
from unittest.mock import patch

from jarvis_core import app_devices, display_topology as ccd, extended_display as mode, video_stream


class FakeTopology:
    def __getattr__(self, name):
        return getattr(ccd, name)

    def __init__(self):
        self.active = [self.path(0, 10, 0), self.path(1, 11, 1)]
        self.modes = [self.mode(0, -1280), self.mode(1, 0)]
        self.options = [self.path(1, 12, 0xffffffff, False), self.path(2, 12, 0xffffffff, False)]
        self.writes = []
        self.fail_restore = False
        self.damage = False

    @staticmethod
    def path(source, target, index, active=True):
        path = ccd.PATH_INFO()
        path.sourceInfo.id = source
        path.sourceInfo.modeInfoIdx = index
        path.targetInfo.id = target
        path.targetInfo.modeInfoIdx = 0xffffffff
        path.targetInfo.targetAvailable = 1
        path.flags = int(active)
        return path

    @staticmethod
    def mode(source, x):
        mode = ccd.MODE_INFO()
        mode.infoType = ccd.DISPLAYCONFIG_MODE_INFO_TYPE_SOURCE
        mode.id = source
        s = mode.mode.sourceMode
        s.width, s.height, s.position.x = 1280, 720, x
        s.pixelFormat = 4
        return mode

    @staticmethod
    def _target_name(target):
        return "", {10: "physical-a", 11: "physical-b", 12: "DISPLAY#MTT1337"}[target.id]

    def query(self, flags=ccd.QDC_ONLY_ACTIVE_PATHS):
        paths = self.active if flags == ccd.QDC_ONLY_ACTIVE_PATHS else [*self.original, *self.active, *self.options]
        return [ccd.PATH_INFO.from_buffer_copy(p) for p in paths], [ccd.MODE_INFO.from_buffer_copy(m) for m in self.modes]

    def _set(self, paths, modes, flags):
        if flags & ccd.SDC_VALIDATE:
            return 0
        self.writes.append([p.targetInfo.id for p in paths])
        if self.fail_restore and len(paths) == 2:
            return 31
        self.active, self.modes = list(paths), list(modes)
        if self.damage and len(paths) == 3:
            self.active = self.active[1:]
        return 0

    def monitors(self):
        out = []
        for path in reversed(self.active):
            s = self.modes[path.sourceInfo.modeInfoIdx].mode.sourceMode
            out.append({"index": len(out), "x": s.position.x, "y": s.position.y,
                        "w": s.width, "h": s.height})
        return out


class ExtendedDisplayTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.t = FakeTopology()
        self.t.original = self.t.active.copy()
        stack.enter_context(patch.object(mode, "JOURNAL", folder / "journal.json"))
        stack.enter_context(patch.object(mode, "_api", return_value=self.t))
        stack.enter_context(patch.object(mode, "_preferred", return_value=(1920, 1080)))
        stack.enter_context(patch.object(mode.privacy_mode, "_operation_lock", side_effect=nullcontext))
        self.privacy = stack.enter_context(patch.object(mode.privacy_mode, "_journal", return_value={}))
        stack.enter_context(patch.object(mode.state, "audit"))
        stack.enter_context(patch.object(mode.state, "paused", return_value=False))
        self.info = stack.enter_context(patch.object(app_devices, "info", return_value={
            "type": "tablet", "grants": ["screen.view", "extended_display"]}))
        self.allowed = stack.enter_context(patch.object(app_devices, "allowed", return_value=True))
        stack.enter_context(patch.object(video_stream, "monitors", side_effect=self.t.monitors))
        self.before = self.layout()

    def layout(self):
        return mode._layout(self.t, *self.t.query())

    def test_extends_to_right_and_uses_capture_order(self):
        started = mode.turn_on("tablet")
        self.assertEqual((started["monitor"], started["x"], started["w"]), (0, 1280, 1920))
        self.assertEqual(self.t.writes, [[10, 11, 12]])
        self.assertEqual({k: self.layout()[k] for k in self.before}, self.before)
        self.assertEqual(mode.binding("tablet", started["session"]), started)
        self.assertEqual(mode.turn_on("tablet"), started)
        mode.turn_off()
        self.assertEqual(self.layout(), self.before)
        self.assertFalse(mode.JOURNAL.exists())
        mode.turn_off()

    def test_preexisting_extended_display_survives_stop(self):
        self.t.active.append(self.t.path(2, 12, 2))
        self.t.modes.append(self.t.mode(2, 1280))
        before = self.layout()
        mode.turn_on("tablet")
        mode.recover()
        self.assertEqual(self.layout(), before)
        self.assertEqual(self.t.writes, [])

    def test_clone_is_split_then_restored_on_restart(self):
        self.t.active.append(self.t.path(1, 12, 1))
        before = self.layout()
        mode.turn_on("tablet")
        self.assertNotEqual(self.layout()["display#mtt1337"][0], before["display#mtt1337"][0])
        mode.recover()
        self.assertEqual(self.layout(), before)

    def test_driver_dropping_physical_path_rolls_back(self):
        self.t.damage = True
        with self.assertRaisesRegex(RuntimeError, "physical"):
            mode.turn_on("tablet")
        self.assertEqual(self.layout(), self.before)
        self.assertFalse(mode.JOURNAL.exists())

    def test_refused_restore_keeps_journal_for_retry_and_blocks_privacy(self):
        mode.turn_on("tablet")
        self.t.fail_restore = True
        with self.assertRaises(OSError):
            mode.turn_off()
        self.assertTrue(mode.status()["pending_restore"])
        with self.assertRaises(RuntimeError):
            mode.check_privacy_start()
        self.t.fail_restore = False
        mode.recover()
        mode.check_privacy_start()
        self.assertEqual(self.layout(), self.before)

    def test_no_driver_privacy_and_missing_grant_do_not_apply(self):
        self.t.options.clear()
        with self.assertRaisesRegex(RuntimeError, "Virtual Display Driver"):
            mode.turn_on("tablet")
        self.privacy.return_value = {"on": True}
        with self.assertRaisesRegex(RuntimeError, "Privacy Mode"):
            mode.turn_on("tablet")
        self.privacy.return_value = {}
        self.info.return_value["grants"] = ["screen.view"]
        with self.assertRaises(PermissionError):
            mode.turn_on("tablet")
        self.assertEqual(self.t.writes, [])
        self.assertFalse(mode.JOURNAL.exists())

    def test_foreign_stale_and_revoked_viewers(self):
        mode.turn_on("tablet")
        with self.assertRaises(PermissionError):
            mode.binding("another")
        with self.assertRaises(RuntimeError):
            mode.binding("tablet", "old-session", watching=True)
        self.allowed.return_value = False
        with self.assertRaises(PermissionError):
            mode.binding("tablet")
        mode.expire()
        self.assertEqual(self.layout(), self.before)
