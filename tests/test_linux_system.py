"""Linux system controls, clipboard and the share-root check (jarvis_core/linux_system.py).

Fakes stand in for the tools (no real audio, clipboard or lock is touched). Runs on Windows and in WSL; the last class
resolves real argv in WSL where the tools are absent. Evidence: unit tests only, no real desktop session."""
import subprocess
import sys
import unittest
from pathlib import PurePosixPath
from unittest import mock

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))

from jarvis_core import connect_clipboard, desktop_platform, linux_system as ls, tools_system  # noqa: E402
from jarvis_core.desktop_platform import NotAvailableHere  # noqa: E402


def have(*names):
    return lambda name: f"/usr/bin/{name}" if name in names else None


class Recorder:
    def __init__(self, returncode=0, stdout=b""):
        self.calls, self.returncode, self.stdout = [], returncode, stdout

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        return subprocess.CompletedProcess(argv, self.returncode, self.stdout, b"")


class Links(unittest.TestCase):
    def opened(self, wait):
        popen = mock.Mock()
        popen.return_value.wait = mock.Mock(**wait)
        ls.open_link("https://example.com/a?b=c&d", have("xdg-open"), popen)
        return popen

    def test_a_link_is_one_argument_and_a_browser_that_stays_open_is_fine(self):
        for wait in ({"return_value": 0}, {"side_effect": subprocess.TimeoutExpired("xdg-open", 3)}):
            self.assertEqual(self.opened(wait).call_args.args[0], ["/usr/bin/xdg-open", "https://example.com/a?b=c&d"])
        with self.assertRaises(OSError):
            self.opened({"return_value": 3})

    def test_other_schemes_and_a_missing_tool_are_refused(self):
        for url in ("file:///etc/passwd", "javascript:1", "-h"):
            with self.assertRaises(ValueError):
                ls.open_link(url, have("xdg-open"), mock.Mock())
        with self.assertRaises(NotAvailableHere):
            ls.open_link("https://example.com", have(), mock.Mock())

    def test_email_drafts_meetings_and_sites_use_it_on_linux(self):
        import browser_launch
        from jarvis_core import tools_calls, tools_skills
        with mock.patch.object(sys, "platform", "linux"), mock.patch.object(ls, "open_link") as link:
            tools_skills.draft_email("s", "b", "a@example.com")
            tools_calls.join_meeting("https://zoom.us/j/1")
            browser_launch.open_url("https://example.com")
        self.assertEqual([c.args[0].split(":")[0] for c in link.call_args_list], ["mailto", "https", "https"])


class Volume(unittest.TestCase):
    def test_wpctl_preferred(self):
        self.assertEqual(ls.volume_argv("volume_up", have("wpctl", "pactl"))[:2], ["wpctl", "set-volume"])
        self.assertEqual(ls.volume_argv("mute", have("wpctl")), ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"])
        self.assertEqual(ls.volume_argv("volume_down", have("wpctl"))[-1], "5%-")

    def test_pactl_fallback(self):
        self.assertEqual(ls.volume_argv("volume_down", have("pactl")),
                         ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-5%"])

    def test_neither_fails_closed(self):
        with self.assertRaises(NotAvailableHere):
            ls.volume_argv("mute", have())

    def test_argv_lists_no_shell(self):
        run = Recorder()
        out = ls.press_media("volume_up", 3, which=have("wpctl"), run=run)
        self.assertEqual(out, {"ok": True, "pressed": "volume_up", "times": 3})
        self.assertEqual(len(run.calls), 3)
        argv, kw = run.calls[0]
        self.assertIsInstance(argv, list)
        self.assertIs(kw["shell"], False)
        self.assertEqual(kw["timeout"], ls.TIMEOUT)

    def test_times_capped(self):
        run = Recorder()
        ls.press_media("mute", 999, which=have("pactl"), run=run)
        self.assertEqual(len(run.calls), 20)

    def test_nonzero_exit_is_error(self):
        with self.assertRaises(OSError):
            ls.press_media("mute", which=have("wpctl"), run=Recorder(returncode=1))

    def test_timeout_is_error(self):
        def slow(argv, **kw):
            raise subprocess.TimeoutExpired(argv, 5)
        with self.assertRaises(OSError):
            ls.press_media("mute", which=have("wpctl"), run=slow)


class Media(unittest.TestCase):
    def test_playerctl(self):
        self.assertEqual(ls.media_argv("play_pause", have("playerctl")), ["playerctl", "play-pause"])
        self.assertEqual(ls.media_argv("previous_track", have("playerctl")), ["playerctl", "previous"])

    def test_no_playerctl_fails_closed(self):
        with self.assertRaises(NotAvailableHere) as ctx:
            ls.media_argv("next_track", have("wpctl"))
        self.assertIn("playerctl", str(ctx.exception))

    def test_unknown_key(self):
        with self.assertRaises(ValueError):
            ls.media_argv("rm -rf", have("playerctl"))


class LockAndPower(unittest.TestCase):
    def test_lock_argv(self):
        run = Recorder()
        self.assertTrue(ls.lock(which=have("loginctl"), run=run)["locked"])
        self.assertEqual(run.calls[0][0], ["/usr/bin/loginctl", "lock-session"])

    def test_lock_missing_tool(self):
        with self.assertRaises(NotAvailableHere):
            ls.lock(which=have())

    def test_power_schedules_does_not_run_now_and_cancels(self):
        run = Recorder()
        out = ls.power("shutdown", 3600, which=have("systemctl"), run=run)
        self.assertEqual((out["scheduled"], out["in_seconds"]), ("shutdown", 3600))
        self.assertEqual(run.calls, [])  # nothing happens until the delay is over
        self.assertTrue(ls.cancel_power()["ok"])
        self.assertFalse(ls.cancel_power()["ok"])

    def test_power_unknown_action(self):
        with self.assertRaises(ValueError):
            ls.power("halt-and-catch-fire", which=have("systemctl"))

    def test_power_fires_the_right_argv(self):
        run = Recorder()
        ls.power("suspend", 0, which=have("systemctl"), run=run)
        for _ in range(100):
            if run.calls:
                break
            __import__("time").sleep(0.02)
        self.assertEqual(run.calls[0][0], ["/usr/bin/systemctl", "suspend"])

    def test_disk_space_uses_shutil(self):
        usage = mock.Mock(total=2 ** 31, free=2 ** 30)
        with mock.patch.object(ls.shutil, "disk_usage", return_value=usage):
            self.assertEqual(ls.disk_space("/home/u")["free_gib"], 1.0)


class Clipboard(unittest.TestCase):
    def test_backend_choice(self):
        self.assertEqual(ls.clipboard_backend({"WAYLAND_DISPLAY": "w0", "DISPLAY": ":0"}, have("wl-paste", "wl-copy")),
                         ("wayland", "wl-clipboard"))
        self.assertEqual(ls.clipboard_backend({"DISPLAY": ":0"}, have("xsel", "xclip")), ("x11", "xclip"))
        self.assertEqual(ls.clipboard_backend({"DISPLAY": ":0"}, have("xsel")), ("x11", "xsel"))

    def test_fail_closed(self):
        for env, tools in (({}, have("xclip")), ({"DISPLAY": ":0"}, have()), ({"WAYLAND_DISPLAY": "w"}, have("xclip"))):
            with self.assertRaises(NotAvailableHere):
                ls.clipboard_backend(env, tools)

    def test_read_wayland_text(self):
        def run(argv, **kw):
            if "--list-types" in argv:
                return subprocess.CompletedProcess(argv, 0, b"text/plain\n", b"")
            return subprocess.CompletedProcess(argv, 0, b"hello", b"")
        env = {"WAYLAND_DISPLAY": "w"}
        self.assertEqual(ls.clipboard_read(env, which=have("wl-paste", "wl-copy"), run=run), {"text": "hello"})

    def test_password_manager_hint_is_held(self):
        def run(argv, **kw):
            return subprocess.CompletedProcess(argv, 0, b"text/plain\nx-kde-passwordManagerHint\n", b"")
        found = ls.clipboard_read({"WAYLAND_DISPLAY": "w"}, which=have("wl-paste", "wl-copy"), run=run)
        self.assertIn("held", found)
        self.assertNotIn("text", found)

    def test_empty_and_too_long(self):
        env = {"DISPLAY": ":0"}
        self.assertEqual(ls.clipboard_read(env, which=have("xsel"), run=Recorder(1)), {"empty": True})
        self.assertEqual(ls.clipboard_read(env, which=have("xsel"), run=Recorder(0, b"  \n")), {"empty": True})
        big = b"a" * (ls.CLIP_CHARS + 1)
        self.assertIn("held", ls.clipboard_read(env, which=have("xsel"), run=Recorder(0, big)))
        huge = b"a" * (ls.CLIP_BYTES + 1)
        self.assertIn("held", ls.clipboard_read(env, which=have("xsel"), run=Recorder(0, huge)))

    def test_write_argv_and_input(self):
        run = Recorder()
        ls.clipboard_write("héllo", {"DISPLAY": ":0"}, which=have("xclip"), run=run)
        argv, kw = run.calls[0]
        self.assertEqual(argv, ["/usr/bin/xclip", "-selection", "clipboard", "-in"])
        self.assertEqual(kw["input"], "héllo".encode())
        self.assertIs(kw["shell"], False)

    def test_write_truncates(self):
        run = Recorder()
        ls.clipboard_write("a" * (ls.CLIP_CHARS + 50), {"WAYLAND_DISPLAY": "w"}, which=have("wl-paste", "wl-copy"), run=run)
        self.assertEqual(len(run.calls[0][1]["input"]), ls.CLIP_CHARS)

    def test_contents_never_in_errors(self):
        secret = "hunter2-very-secret"
        try:
            ls.clipboard_write(secret, {"DISPLAY": ":0"}, which=have("xclip"), run=Recorder(returncode=1))
        except OSError as error:
            self.assertNotIn(secret, str(error))


class FlagWiring(unittest.TestCase):
    def test_adapter_refuses_when_flag_off(self):
        platform = desktop_platform.get_platform("linux", flags={"linux_input": False})
        with self.assertRaises(NotAvailableHere):
            platform.clipboard.read()
        with self.assertRaises(NotAvailableHere):
            platform.system.press_media("mute")

    def test_adapter_runs_when_flag_on(self):
        platform = desktop_platform.get_platform("linux", flags={"linux_input": True})
        with mock.patch.object(ls, "press_media", return_value={"ok": True}) as press, \
                mock.patch.object(ls, "clipboard_read", return_value={"empty": True}):
            self.assertEqual(platform.system.press_media("mute", 2), {"ok": True})
            press.assert_called_once_with("mute", 2)
            self.assertEqual(platform.clipboard.read(), {"empty": True})

    def test_connect_clipboard_off_keeps_message(self):
        with mock.patch.object(sys, "platform", "linux"), mock.patch.object(ls, "flag_on", return_value=False):
            for call in (connect_clipboard.read_pc, lambda: connect_clipboard.write_pc("x")):
                with self.assertRaises(OSError) as ctx:
                    call()
                self.assertIn("not available on Linux", str(ctx.exception))

    def test_connect_clipboard_on_holds_sensitive_text(self):
        with mock.patch.object(sys, "platform", "linux"), mock.patch.object(ls, "flag_on", return_value=True), \
                mock.patch.object(ls, "clipboard_read", return_value={"text": "482913"}):
            self.assertIn("held", connect_clipboard.read_pc())
        with mock.patch.object(sys, "platform", "linux"), mock.patch.object(ls, "flag_on", return_value=True), \
                mock.patch.object(ls, "clipboard_read", return_value={"text": "plain note"}):
            self.assertEqual(connect_clipboard.read_pc(), {"text": "plain note"})

    def test_tools_system_linux_branch_gated(self):
        with mock.patch.object(sys, "platform", "linux"), \
                mock.patch.object(desktop_platform, "_flags", return_value={"linux_input": False}):
            for call in (lambda: tools_system.press_media("mute"), tools_system.lock_computer,
                         lambda: tools_system.power("shutdown", 60), tools_system.cancel_shutdown):
                with self.assertRaises(NotAvailableHere):
                    call()

    def test_power_tool_stays_consequential(self):
        tool = next(t for t in tools_system.TOOLS if t.name == "schedule_power_action")
        self.assertEqual(tool.assess({"action": "shutdown"}).risk, "consequential")


class ShareRoot(unittest.TestCase):
    HOME = "/home/u"

    def check(self, path, links=(), real=None, dirs=True, **kw):
        links = set(links)
        return ls.check_linux_share_root(
            path, self.HOME, protected=kw.pop("protected", ["/home/u/.local/share/iris-local"]), extra_roots=kw.pop("extra", ()),
            realpath=lambda p: real.get(p, p) if real else p, islink=lambda p: p in links, isdir=lambda p: dirs)

    def test_ok(self):
        self.assertEqual(PurePosixPath(self.check("/home/u/Documents/work").as_posix()), PurePosixPath("/home/u/Documents/work"))
        self.check("/home/u/Downloads")

    def test_dotfiles_denied(self):
        for path in ("/home/u/.ssh", "/home/u/.config/x", "/home/u/Documents/.git", "/home/u/.mozilla/firefox",
                     "/home/u/.local/share/keyrings", "/home/u/.var/app/x"):
            with self.assertRaises(PermissionError, msg=path):
                self.check(path)

    def test_home_itself_and_outside_denied(self):
        for path in ("/home/u", "/etc", "/var/log", "/proc/self/root", "/home/other/Documents", "/mnt/c/Users", "/root"):
            with self.assertRaises(PermissionError, msg=path):
                self.check(path)

    def test_dotdot_denied(self):
        for path in ("/home/u/Documents/../.ssh", "/home/u/../../etc"):
            with self.assertRaises(PermissionError):
                self.check(path)

    def test_symlink_component_denied(self):
        with self.assertRaises(PermissionError):
            self.check("/home/u/Documents/link/sub", links=["/home/u/Documents/link"])

    def test_realpath_mismatch_denied(self):
        with self.assertRaises(PermissionError):
            self.check("/home/u/Documents/mnt", real={"/home/u/Documents/mnt": "/etc"})

    def test_iris_data_protected_both_ways(self):
        with self.assertRaises(PermissionError):
            self.check("/home/u/.local/share/iris-local/app", protected=["/home/u/.local/share/iris-local"])
        with self.assertRaises(PermissionError):
            self.check("/home/u/Data", protected=["/home/u/Data/iris"])  # would contain Iris's own folder
        with self.assertRaises(PermissionError):
            self.check("/home/u/Data/iris/x", protected=["/home/u/Data/iris"])

    def test_snap_trash_denied(self):
        for path in ("/home/u/snap/firefox", "/home/u/Trash"):
            with self.assertRaises(PermissionError):
                self.check(path)

    def test_extra_root_confirmed_mount(self):
        self.check("/media/u/usb/photos", extra=["/media/u/usb"])
        with self.assertRaises(PermissionError):
            self.check("/media/u/usb/.Trash-1000", extra=["/media/u/usb"])
        with self.assertRaises(PermissionError):
            self.check("/var/data", extra=["/var/data"])

    def test_bad_input(self):
        for path in ("", "relative/dir", None, "/home/u/x\x00y"):
            with self.assertRaises(ValueError, msg=repr(path)):
                self.check(path)
        with self.assertRaises(ValueError):
            self.check("/home/u/Documents/missing", dirs=False)

    def test_sharing_uses_this_rule(self):
        from jarvis_core import connect_files
        with mock.patch.object(sys, "platform", "linux"), mock.patch.object(
                ls, "check_linux_share_root", side_effect=PermissionError("the rule")) as rule:
            with self.assertRaisesRegex(PermissionError, "the rule"):
                connect_files.check_share_root("/home/u/Documents")
        self.assertEqual(rule.call_args.args[0], "/home/u/Documents")


@unittest.skipUnless(sys.platform.startswith("linux"), "real argv resolution needs Linux (WSL)")
class RealResolutionWithAbsentTools(unittest.TestCase):
    def test_absent_tools_fail_closed(self):
        import shutil
        if shutil.which("wpctl") or shutil.which("pactl"):
            self.skipTest("an audio tool is installed here")
        with self.assertRaises(NotAvailableHere):
            ls.press_media("mute")
        if not shutil.which("playerctl"):
            with self.assertRaises(NotAvailableHere):
                ls.press_media("play_pause")
        if not shutil.which("loginctl"):
            with self.assertRaises(NotAvailableHere):
                ls.lock()

    def test_no_session_no_clipboard(self):
        with self.assertRaises(NotAvailableHere):
            ls.clipboard_backend({})


if __name__ == "__main__":
    unittest.main()
