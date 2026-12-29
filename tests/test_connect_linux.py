"""Iris Connect on Linux: every Windows-only entry point fails closed with a clear message instead of crashing.

Runs on Windows (platform patched where it must be) and on Linux/WSL (nothing patched, the real platform). Evidence:
unit tests only; no phone, no real Ubuntu desktop. See docs/linux/CONNECT_LINUX_AUDIT.md.
"""
import asyncio
import contextlib
import ctypes
import importlib
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

MODULES = ["connect_calls", "connect_clipboard", "connect_continuity", "connect_files", "connect_identity",
           "connect_input", "connect_lan", "connect_mirror", "connect_notifications", "connect_pairing", "connect_vpn",
           "display_topology", "extended_display", "input_capture_win", "input_watch", "privacy_mode",
           "privacy_watchdog", "tools_connect"]
LINUX = mock.patch.object(sys, "platform", "linux")


@contextlib.contextmanager
def without(owner, name):
    """Temporarily remove an attribute the Windows build of Python has (ctypes.windll, os.startfile)."""
    had = name in vars(owner)
    saved = vars(owner).pop(name, None)
    try:
        yield
    finally:
        if had:
            setattr(owner, name, saved)


class ImportTests(unittest.TestCase):
    def test_every_connect_module_imports_on_this_platform(self):
        for name in MODULES:
            with self.subTest(module=name):
                importlib.import_module(f"jarvis_core.{name}")


class ClipboardTests(unittest.TestCase):
    def test_clipboard_fails_closed_with_oserror(self):
        from jarvis_core import connect_clipboard as clip

        with LINUX:
            for call in (clip.sequence, clip.read_pc, lambda: clip.write_pc("hello")):
                with self.assertRaises(OSError) as raised:
                    call()
                self.assertIn("Linux", str(raised.exception))

    def test_watch_never_starts_on_linux(self):
        from jarvis_core import connect_clipboard as clip

        with LINUX, mock.patch.object(clip, "auto_devices", return_value=["phone"]), \
                mock.patch.object(clip.threading, "Thread") as thread:
            clip.start_watch()
        thread.assert_not_called()


class FilesTests(unittest.TestCase):
    def test_a_record_for_a_system_folder_is_never_served_on_linux(self):
        from jarvis_core import connect_files as files

        record = {"id": "abcd", "path": os.path.abspath(os.sep), "name": "x", "write": True}
        with LINUX, mock.patch.object(files.state, "load_settings", return_value={files.SETTING: [record]}):
            with self.assertRaises(PermissionError):
                files.resolve("abcd", "")
            with self.assertRaises(PermissionError):
                files.listing("abcd")
            with self.assertRaises((PermissionError, ValueError)):
                files.add_share(os.path.abspath(os.sep))

    def test_delete_refuses_on_linux_instead_of_crashing(self):
        from jarvis_core import connect_files as files

        with LINUX, self.assertRaises(PermissionError):
            files.delete("abcd", "a.txt")


class LanTests(unittest.TestCase):
    def test_home_network_check_never_runs_powershell_on_linux(self):
        from jarvis_core import connect_lan as lan

        with LINUX, mock.patch("subprocess.run", side_effect=AssertionError("powershell ran")):
            self.assertEqual(lan.refresh_home_addresses(), [])
        self.assertEqual(lan._profile_cache["addresses"], [])


class ContinuityTests(unittest.TestCase):
    def test_media_keys_fail_closed_without_windll(self):
        from jarvis_core import connect_continuity as cont

        with without(ctypes, "windll"):
            with self.assertRaises(OSError) as raised:
                cont.press_media("play_pause")
        self.assertIn("Linux", str(raised.exception))

    def test_unknown_media_action_is_still_a_value_error(self):
        from jarvis_core import connect_continuity as cont

        with self.assertRaises(ValueError):
            cont.press_media("format_disk")

    def test_open_link_uses_xdg_open_on_linux_and_is_refused_without_an_opener(self):
        from jarvis_core import connect_continuity as cont, linux_system

        checked = mock.patch.object(cont, "check_url", return_value=("https://example.com/", "example.com"))
        with without(os, "startfile"), checked, mock.patch.object(sys, "platform", "linux"):
            with mock.patch.object(linux_system, "open_link") as opened:
                self.assertEqual(cont.open_on_pc("https://example.com/"), "example.com")
            opened.assert_called_once_with("https://example.com/")
            with mock.patch.object(linux_system.shutil, "which", return_value=None), self.assertRaises(OSError):
                linux_system.open_link("https://example.com/", which=linux_system.shutil.which)
        with without(os, "startfile"), checked, mock.patch.object(sys, "platform", "freebsd"), self.assertRaises(OSError):
            cont.open_on_pc("https://example.com/")


class PrivacyTests(unittest.TestCase):
    def test_privacy_support_is_false_when_display_layout_is_unreadable(self):
        from jarvis_core import display_topology, privacy_mode

        with mock.patch.object(display_topology, "summary", side_effect=OSError("no user32")):
            supported, why = privacy_mode.support()
        self.assertFalse(supported)
        self.assertIn("display layout", why)

    def test_audio_endpoint_mute_is_oserror_not_attributeerror_without_windll(self):
        from jarvis_core import privacy_mode

        with mock.patch.object(privacy_mode, "ctypes", mock.Mock(spec=[])):
            with self.assertRaises(OSError):
                privacy_mode._endpoint_mute()

    @unittest.skipIf(sys.platform == "win32", "needs a real non-Windows platform")
    def test_display_and_lock_helpers_on_real_linux(self):
        from jarvis_core import display_topology, extended_display, privacy_mode

        self.assertFalse(privacy_mode.lock_pc())
        with self.assertRaises(OSError):
            display_topology.summary()
        self.assertIsInstance(extended_display._api(), object)


class InputShareTests(unittest.TestCase):
    def test_start_is_refused_with_409_on_linux(self):
        from jarvis_server import input_share

        async def allowed(*args):   # the shared permission check runs first now; it is not what this test is about
            return None

        with LINUX, mock.patch.object(input_share.web, "authorized", return_value=True), \
                mock.patch.object(input_share.web, "check", allowed):
            response = asyncio.run(input_share.start(mock.Mock()))
        self.assertEqual(response.status_code, 409)
        self.assertIn(b"Linux", response.body)


class MicTests(unittest.TestCase):
    def test_linux_message_does_not_talk_about_windows(self):
        from jarvis_server import mic

        with LINUX, mock.patch.object(mic.state, "paused", return_value=False), \
                mock.patch.object(mic.srv, "pc_locked", return_value=None), \
                mock.patch.object(mic.sessions, "active_session", return_value=1), \
                mock.patch.object(mic.sessions, "own_session", return_value=1):
            message = mic._environment({})
        self.assertIn("Linux", message)
        self.assertNotIn("Windows", message)


if __name__ == "__main__":
    unittest.main()
