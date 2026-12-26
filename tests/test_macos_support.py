"""macOS support, checked without a Mac: sys.platform is patched and every Apple command is a fake. These tests show that the
right command would be asked for and that what is missing says so. They do not show that anything works on a real Mac."""
import importlib.util
import json
import os
import plistlib
import posixpath
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import (brain_profiles, connect_clipboard, connect_continuity, connect_files, data_root, hardware, macos_support,
                         macos_system, phone_access, power, recommend, remote_access, runtime, secret_store, state, tools_desktop, tools_files, tools_system)
from jarvis_core.broker import Broker
from jarvis_core.tooling import ToolDef
from tests.test_core import IsolatedState
from tests import test_phone_access

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "macos"))
import get_model  # noqa: E402
import launch_agent  # noqa: E402  (install.sh writes the file with the same function)

MAC = mock.patch.object(sys, "platform", "darwin")
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class EveryModule(unittest.TestCase):
    """The whole checkout in a process that looks like a Mac (tests/fake_mac.py)."""

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as temp:
            result = subprocess.run([sys.executable, str(ROOT / "tests" / "fake_mac.py")], cwd=ROOT, capture_output=True, text=True,
                                    encoding="utf-8", timeout=300, creationflags=HIDDEN, check=False,
                                    env={**os.environ, "PYTHONUTF8": "1", "TEMP": temp, "TMP": temp, "TMPDIR": temp})
        if result.returncode:
            raise AssertionError(result.stderr[-2000:])
        cls.seen = json.loads(result.stdout.splitlines()[-1])

    def test_only_windows_programs_the_mac_server_never_starts_fail_to_import(self):
        expected = {"dashboard", "notify"}
        if (ROOT / "unlock_agent.py").is_file():  # the owner's private build only
            expected.add("unlock_agent")
        self.assertEqual(set(self.seen["failed"]), expected, self.seen["failed"])

    def test_the_app_builds(self):
        self.assertGreater(self.seen["routes"], 100)

    def test_every_supported_tool_was_called_and_none_met_windows_code(self):
        self.assertEqual({name for name, _ in self.seen["calls"]}, macos_support.SUPPORTED)
        # Missing programs, no network and "no such phone" are fine here. Anything else is code that expects another system.
        fine = ("ok", "FileNotFoundError", "NotAvailableHere", "ConnectError", "LookupError")
        self.assertEqual([call for call in self.seen["calls"] if call[1].partition(":")[0] not in fine], [])

    def test_only_apples_programs_are_started_and_never_a_shell(self):
        programs = {argv[0] for argv in self.seen["started"]}
        self.assertTrue({"/usr/bin/open", "/usr/bin/osascript"} <= programs, programs)
        for name in programs:
            self.assertNotRegex(name.lower(), r"powershell|cmd\.exe|system32|xdg-open|notify-send|webbrowser|gio$")


class ToolGate(IsolatedState):
    def test_every_built_in_tool_is_in_exactly_one_set(self):
        state.save_settings({**state.load_settings(), "app_memory": True})
        names = {tool.name for tool in runtime.all_tools(lambda: (None, None))}
        self.assertEqual(names - macos_support.SUPPORTED - macos_support.UNSUPPORTED, set(), "put new tools in one set")
        self.assertEqual(macos_support.SUPPORTED & macos_support.UNSUPPORTED, set())
        # These two exist only while an experimental screen setting is on.
        self.assertEqual((macos_support.SUPPORTED | macos_support.UNSUPPORTED) - names, {"screen_look", "screen_point_click"})

    def test_the_broker_refuses_an_unsupported_tool_on_a_mac_only(self):
        broker = Broker([ToolDef("lock_computer", "Lock.", lambda: {"ok": True})], "phone")
        self.assertTrue(broker.decide("lock_computer", {})[0])
        with MAC:
            self.assertEqual(broker.decide("lock_computer", {}), (False, "lock_computer is not available on macOS yet"))
            self.assertEqual(macos_support.refusal("list_folder"), "")


class Approvals(IsolatedState):
    """Something that needs the owner's yes must never just happen on a Mac, and never crash."""

    def test_without_a_place_to_ask_the_answer_is_no(self):
        done = []
        tool = ToolDef("move_to_recycle_bin", "Delete.", lambda: done.append(1), risk="consequential")
        with MAC:
            for channel in ("dashboard", "terminal", "unattended", "mcp"):
                with self.subTest(channel=channel), mock.patch("sys.stdin", mock.Mock(isatty=lambda: False)):
                    broker = Broker([tool], channel)
                    self.assertFalse(broker.before_tool_call("move_to_recycle_bin", {}))
                    self.assertFalse(broker.consume_approval("move_to_recycle_bin", {}))
        self.assertEqual(done, [])

    def test_the_apps_own_question_still_decides(self):
        tool = ToolDef("move_to_recycle_bin", "Delete.", lambda: None, risk="consequential")
        for answer in (True, False):
            with MAC, self.subTest(answer=answer):
                self.assertEqual(Broker([tool], "phone", confirmer=lambda summary: answer).decide("move_to_recycle_bin", {})[0], answer)


class PhoneRoutes(unittest.TestCase):
    """What a phone asks for directly, without a tool: the cases of tests/test_connect_linux.py that patch the system."""

    def test_the_linux_fail_closed_cases_hold_on_a_mac(self):
        from tests import test_connect_linux as linux

        names = [("FilesTests", "test_a_record_for_a_system_folder_is_never_served_on_linux"),
                 ("FilesTests", "test_delete_refuses_on_linux_instead_of_crashing"),
                 ("LanTests", "test_home_network_check_never_runs_powershell_on_linux"),
                 ("ClipboardTests", "test_watch_never_starts_on_linux")]
        with mock.patch.object(linux, "LINUX", MAC):
            for case, name in names:
                result = unittest.TestResult()
                getattr(linux, case)(name).run(result)
                self.assertTrue(result.testsRun == 1 and result.wasSuccessful(), (name, result.failures, result.errors))


class DataFolder(unittest.TestCase):
    def test_application_support(self):
        env = {key: value for key, value in os.environ.items() if key not in ("IRIS_DATA_DIR", "LOCALAPPDATA")}
        env["XDG_DATA_HOME"] = "/elsewhere"
        with MAC, mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(data_root.data_root(), Path.home() / "Library" / "Application Support" / "iris-local")
        with MAC, mock.patch.dict(os.environ, {**env, "IRIS_DATA_DIR": str(ROOT)}, clear=True):
            self.assertEqual(data_root.data_root(), ROOT)


class FakeKeychain:
    priority = 5
    kept = {}

    def set_password(self, service, name, value):
        self.kept[service, name] = value

    def get_password(self, service, name):
        return self.kept.get((service, name))

    def delete_password(self, service, name):
        del self.kept[service, name]


class Secrets(unittest.TestCase):
    """The real Credential Manager is out of reach here: win32cred is None and the only vault is FakeKeychain."""

    def setUp(self):
        FakeKeychain.kept = {}
        # A user or program setting that points keyring at a plain file must not be followed.
        self.keyring = types.SimpleNamespace(get_keyring=mock.Mock(side_effect=AssertionError("asked for the configured keyring")),
                                             errors=types.SimpleNamespace(PasswordDeleteError=KeyError, KeyringError=OSError))
        for patch in (MAC, mock.patch.object(secret_store, "win32cred", None),
                      mock.patch.object(secret_store, "keyring", self.keyring, create=True),
                      mock.patch.dict(secret_store._PRESENT, clear=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def backend(self, keyring_class):
        macos = types.ModuleType("keyring.backends.macOS")
        macos.Keyring = keyring_class
        backends = types.ModuleType("keyring.backends")
        backends.macOS = macos
        return mock.patch.dict(sys.modules, {"keyring": types.ModuleType("keyring"), "keyring.backends": backends,
                                             "keyring.backends.macOS": macos})

    def test_a_key_goes_to_the_keychain_only(self):
        with self.backend(FakeKeychain):
            secret_store.set_secret("example", "dummy-value-1")
            self.assertEqual(secret_store.get_secret("example"), "dummy-value-1")
        self.assertEqual(list(FakeKeychain.kept), [("iris-local", "iris/example")])

    def test_without_a_keychain_nothing_is_stored(self):
        class Broken:
            @property
            def priority(self):
                raise RuntimeError("needs macOS 11")

        with self.backend(Broken), self.assertRaises(secret_store.SecretStoreUnavailable):
            secret_store.set_secret("example", "dummy-value-1")


class Commands(unittest.TestCase):
    """macos_system.py: which program is asked, with what."""

    def setUp(self):
        self.ran = []
        self.answers = []

    def run_fake(self, argv, **options):
        self.assertNotIn("shell", options)
        self.assertEqual(options["creationflags"], HIDDEN)
        self.assertTrue(options["timeout"])
        self.ran.append((argv, options.get("input")))
        out, code = self.answers.pop(0) if self.answers else (b"", 0)
        return subprocess.CompletedProcess(argv, code, out, b"it said no")

    def test_text_in_a_notification_is_never_part_of_the_script(self):
        nasty = '" & (do shell script "touch /tmp/x") & "\\'
        self.assertTrue(macos_system.notify("-e", nasty, run=self.run_fake))
        argv, script = self.ran[0]
        self.assertEqual(argv, ["/usr/bin/osascript", "-", "-e", nasty])   # after "-", everything is text for the script
        self.assertEqual(script.decode(), macos_system.NOTIFY)
        self.assertNotIn("shell", macos_system.NOTIFY)

    def test_a_failing_notification_never_raises(self):
        self.answers = [(b"", 1)]
        self.assertFalse(macos_system.notify("a", "b", run=self.run_fake))
        self.assertFalse(macos_system.notify("a", "b", run=mock.Mock(side_effect=FileNotFoundError)))
        self.assertFalse(macos_system.notify("a", "b\0c", run=mock.Mock(side_effect=ValueError("null byte"))))

    def test_only_web_and_mail_links_open(self):
        macos_system.open_link("https://example.com/a?b=1&c=$(x)", run=self.run_fake)
        self.assertEqual(self.ran[0][0], ["/usr/bin/open", "https://example.com/a?b=1&c=$(x)"])
        for url in ("file:///Applications/Calculator.app", "-a", "x-apple.systempreferences:", "/bin/sh", "smb://host/share"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                macos_system.open_link(url, run=self.run_fake)
        self.assertEqual(len(self.ran), 1)

    def test_a_folder_that_could_be_an_app_is_shown_not_started(self):
        with tempfile.TemporaryDirectory() as temp:
            plain, app, hidden = Path(temp, "plain"), Path(temp, "Thing.app"), Path(temp, "disguised")
            for folder in (plain, app, hidden / "Contents"):
                folder.mkdir(parents=True)
            for folder in (plain, app, hidden):
                macos_system.open_path(folder, run=self.run_fake)
        self.assertEqual([argv[1:-1] for argv, _ in self.ran], [[], ["-R"], ["-R"]])
        with self.assertRaises(ValueError):
            macos_system.open_path("-a", run=self.run_fake)

    def test_apps_come_from_the_application_folders(self):
        with tempfile.TemporaryDirectory() as temp:
            Path(temp, "Example Notes.app").mkdir()
            Path(temp, "readme.txt").write_text("x", encoding="utf-8")
            apps = macos_system.installed_apps([Path(temp), Path(temp, "missing")])
        self.assertEqual([app["Name"] for app in apps], ["Finder", "Example Notes"])

    def test_the_trash_is_never_replaced_by_deleting(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp, "a.txt")
            target.write_text("x", encoding="utf-8")
            with self.assertRaisesRegex(OSError, "nothing was deleted"):
                macos_system.move_to_trash(target, run=self.run_fake, exists=lambda path: False)
            self.assertTrue(target.exists())
            macos_system.move_to_trash(target, run=self.run_fake, exists=lambda path: True)
        self.assertEqual(self.ran, [(["/usr/bin/trash", str(target)], None)])

    def test_volume_works_and_track_keys_say_they_do_not(self):
        macos_system.press_media("volume_up", 3, run=self.run_fake)
        self.assertEqual(len(self.ran), 3)
        with self.assertRaisesRegex(OSError, "not available on macOS yet"):
            macos_system.press_media("next_track", run=self.run_fake)

    def test_clipboard_holds_what_is_private_or_unclear(self):
        for types_seen, held in ((b'["public.utf8-plain-text","org.nspasteboard.ConcealedType"]', "password manager"),
                                 (b'["public.file-url"]', "files"), (b"not json", "did not say"), (b"null", "did not say")):
            with self.subTest(types=types_seen):
                self.answers = [(types_seen, 0), (b"secret", 0)]
                self.assertIn(held, macos_system.clipboard_read(run=self.run_fake)["held"])
        self.answers = [(b'["public.utf8-plain-text"]', 0), ("caf\u00e9".encode(), 0)]
        self.assertEqual(macos_system.clipboard_read(run=self.run_fake), {"text": "caf\u00e9"})
        self.ran.clear()
        macos_system.clipboard_write("caf\u00e9", run=self.run_fake)
        self.assertEqual(self.ran, [(["/usr/bin/pbcopy"], "caf\u00e9".encode())])

    def test_battery(self):
        import psutil

        for battery, expected in ((types.SimpleNamespace(power_plugged=True), 1), (types.SimpleNamespace(power_plugged=False), 0),
                                  (types.SimpleNamespace(power_plugged=None), None), (None, None)):
            with mock.patch.object(psutil, "sensors_battery", return_value=battery), MAC:
                self.assertEqual(power._read_ac_line(), expected)

    def test_tailscale_and_ollama_are_found_with_launchds_short_path(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("TAILSCALE_BE_CLI", None)
            self.assertIsNone(macos_system.tailscale(which=lambda name: None, exists=lambda path: False))
            self.assertNotIn("TAILSCALE_BE_CLI", os.environ)
            self.assertEqual(macos_system.tailscale(which=lambda name: None, exists=lambda path: path == macos_system.TAILSCALE_APP),
                             macos_system.TAILSCALE_APP)
            self.assertEqual(os.environ["TAILSCALE_BE_CLI"], "1")   # without it the app would open its window instead
        self.assertEqual(macos_system.ollama(exists=lambda path: "Ollama.app" in path), macos_system.OLLAMA_PLACES[0])
        self.assertIsNone(macos_system.ollama(exists=lambda path: False))


class Behaviour(IsolatedState):
    def test_sharing_files_with_a_phone_is_off(self):
        with MAC:
            for call in (lambda: connect_files.check_share_root(str(Path.home() / "Documents")),
                         lambda: connect_files.resolve("any")):
                with self.assertRaisesRegex(PermissionError, "macOS"):
                    call()
            self.assertTrue(connect_files._private(Path.home() / "Documents"))

    def test_the_clipboard_stays_off_until_the_owner_turns_it_on(self):
        with MAC, mock.patch.object(macos_system, "clipboard_read", return_value={"text": "hi"}) as read:
            with self.assertRaisesRegex(OSError, "macOS"):
                connect_clipboard.read_pc()
            read.assert_not_called()

    def test_another_spelling_of_a_protected_folder_is_still_protected(self):
        with MAC, mock.patch.object(tools_files, "PROTECTED_DIRS", [Path(self.temp.name) / "Iris" / "Caf\u00e9"]):
            for spelled in ("iris/caf\u00e9/x.py", "IRIS/Cafe\u0301/x.py"):
                with self.subTest(spelled=spelled), self.assertRaises(PermissionError):
                    tools_files.check_writable(Path(self.temp.name) / spelled)
            with self.assertRaises(PermissionError):
                tools_files.check_contains_nothing_protected(Path(self.temp.name) / "iris")
            allowed = Path(self.temp.name) / "Other" / "Name.txt"
            self.assertEqual(tools_files.check_writable(allowed), allowed)   # the name itself is not changed

    def test_a_file_a_mac_runs_on_a_double_click_counts_as_a_program(self):
        for suffix in (".command", ".app", ".PKG", ".webloc"):
            self.assertFalse(tools_files.is_executable_extension(suffix))
            with MAC:
                self.assertTrue(tools_files.is_executable_extension(suffix))
        with MAC, self.assertRaises(PermissionError):
            tools_files.check_extension_change(Path("a.txt"), Path("a.command"))

    def test_opening_a_shell_like_app_asks_like_on_windows(self):
        apps = [{"Name": name, "AppID": f"/x/{name}.app"} for name in ("Notes", "Terminal", "iTerm", "Keychain Access")]
        with MAC, mock.patch.object(tools_desktop, "start_apps", return_value=apps):
            risks = {app["Name"]: tools_desktop.assess_open_app({"name": app["Name"]}).risk for app in apps}
        self.assertEqual(risks, {"Notes": "routine", "Terminal": "advanced", "iTerm": "advanced", "Keychain Access": "advanced"})

    def test_a_link_from_the_phone_opens_with_apples_open(self):
        with MAC, mock.patch.object(macos_system, "open_link") as opened:
            connect_continuity.open_on_pc("https://example.com/page")
        opened.assert_called_once_with("https://example.com/page")

    def test_keep_awake_uses_apples_tool_and_ends_it(self):
        awake = tools_system.KeepAwake()
        awake._until = 0.0
        with MAC, mock.patch.object(tools_system.subprocess, "Popen") as popen:
            awake._run()
        self.assertEqual(popen.call_args.args[0], ["/usr/bin/caffeinate", "-d", "-i", "-w", str(os.getpid())])
        popen.return_value.terminate.assert_called_once()

    def test_the_lock_state_is_unknown_so_the_microphone_stays_shut(self):
        with MAC, self.assertRaisesRegex(OSError, "macOS"):
            tools_system.is_locked()

    def test_publishing_by_hand_limits_the_login_first(self):
        with MAC, mock.patch.object(remote_access, "LINUX", False):      # set at import, so a Linux test machine keeps it
            command = remote_access.by_hand("Enable")
            self.assertLess(command.index("--restrict-login"), command.index("tailscale serve"))
            self.assertIn(" && ", command)
            self.assertNotIn("funnel", command)
            self.assertNotIn("owershell", command + remote_access.by_hand("AllowLogin -Login a@example.com"))

    def test_a_process_group_that_has_just_ended_is_not_an_error(self):
        # The POSIX half of process_tree.py, loaded beside the Windows one.
        with MAC:
            spec = importlib.util.spec_from_file_location("process_tree_mac", ROOT / "process_tree.py")
            tree = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(tree)
        for system, fails in (("darwin", False), ("linux", True)):
            with mock.patch.object(tree.os, "getpgid", create=True, return_value=4242):
                job = tree.ProcessTree(types.SimpleNamespace(pid=4242))
            with self.subTest(system=system), mock.patch.object(sys, "platform", system), \
                    mock.patch.object(tree.os, "killpg", create=True, side_effect=PermissionError), \
                    mock.patch.object(tree.signal, "SIGKILL", 9, create=True):
                if fails:
                    self.assertRaises(PermissionError, job.cancel)
                else:
                    job.cancel()


class PhoneAccessOnAMac(test_phone_access.FakePc):
    """The one-button set-up with the Mac's words and without winget. The other tests of FakePc run here too."""
    test_a_new_pc_from_nothing_to_an_address_that_answers = None      # these three install with winget
    test_each_failure_stops_there_says_why_and_the_next_press_carries_on = None
    test_without_winget_it_points_to_the_download_page = None

    def setUp(self):
        super().setUp()
        for name, value in (("MAC", True), ("DOWNLOAD", "https://tailscale.com/download/mac"), ("TAILSCALE_MENU", "menu bar")):
            patch = mock.patch.object(phone_access, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(macos_system, "open_tailscale")
        self.app_opened = patch.start()
        self.addCleanup(patch.stop)

    def test_without_tailscale_it_opens_the_download_page_and_installs_nothing(self):
        end = self.go()
        self.assertEqual((end["done"], end["link"]), (False, "https://tailscale.com/download/mac"))
        self.assertIn("Tailscale for Mac", end["error"])
        self.assertEqual(self.ran, [])

    def test_with_the_app_there_it_signs_in_limits_the_login_and_publishes(self):
        self.installed = True
        self.assertTrue(self.go()["done"])
        self.app_opened.assert_called()                 # its command line only answers while the app runs
        self.assertEqual(self.ran, ["up", "serve"])     # FakePc checks that the login was limited before "serve"

    def test_a_failed_sign_in_points_to_the_menu_bar(self):
        self.installed, self.failing = True, "up"
        self.assertIn("menu bar", self.go()["error"])


class Hardware(IsolatedState):
    FITS = staticmethod(brain_profiles.pc_fits_balanced)

    def inventory(self, total):
        readers = {"memory": lambda: {"total_gb": total, "available_gb": total / 2}, "version": lambda: "0.40.22", "models": list,
                   "loaded": lambda: None, "storage": lambda: {"model_dir": "/x", "free_gb": 200.0, "total_gb": 500.0}}
        with MAC, mock.patch.object(hardware.platform, "machine", return_value="arm64"), \
                mock.patch.object(hardware.platform, "mac_ver", return_value=("15.2", ("", "", ""), "arm64")), \
                mock.patch.object(macos_system, "chip", return_value="Apple M2"):
            return hardware.inventory({}, readers=readers)

    def test_an_apple_chip_is_seen_and_its_memory_is_counted_once(self):
        found = self.inventory(16.0)
        self.assertEqual(found["errors"], [])
        self.assertEqual((found["os"]["name"], found["cpu"]["name"], found["cpu"]["arch"]), ("macOS", "Apple M2", "arm64"))
        gpu_budget, ram_budget = recommend._budgets(found, {}, recommend._primary_discrete(found))
        self.assertGreater(gpu_budget, 0)
        self.assertLess(gpu_budget, 8)
        self.assertEqual(ram_budget, 0)

    def test_a_bigger_mac_gets_a_bigger_model_and_none_is_too_big(self):
        chosen = []
        for total in (8.0, 16.0, 32.0):
            hw = self.inventory(total)
            patches = [mock.patch.object(brain_profiles, "_hardware", return_value=hw),
                       mock.patch.object(brain_profiles, "pc_fits_balanced", self.FITS)]   # IsolatedState answers yes for it
            with patches[0], patches[1]:
                tag, size = get_model.choice()
            self.assertGreater(size, 0)
            entry = brain_profiles.model_catalog.by_tag(tag)
            self.assertIn(recommend.classify(entry, hw)["class"], ("compatible", "compatible_reduced_context"), (total, tag))
            chosen.append(entry["params_b"])
        self.assertEqual(chosen, sorted(chosen))
        self.assertLess(chosen[0], chosen[-1])


class GetModel(unittest.TestCase):
    def test_it_pulls_through_iriss_own_ollama_and_ends_only_the_copy_it_started(self):
        for started in (mock.Mock(), None):
            with mock.patch.object(get_model, "choice", return_value=("example:1b", 1.0)), \
                    mock.patch("ollama_runtime.ensure_running", return_value=started), \
                    mock.patch("ollama_runtime.command", return_value=["/x/ollama", "serve"]), \
                    mock.patch.object(get_model.subprocess, "call", return_value=0) as call:
                self.assertEqual(get_model.main([]), 0)
            self.assertEqual(call.call_args.args[0], ["/x/ollama", "pull", "example:1b"])
            self.assertEqual(call.call_args.kwargs["env"]["OLLAMA_HOST"], "127.0.0.1:11436")
            if started:
                started.terminate.assert_called_once()


class Launcher(unittest.TestCase):
    def test_it_starts_the_shared_server_with_mac_notifications(self):
        spec = importlib.util.spec_from_file_location("iris_server_mac", ROOT / "scripts" / "macos" / "iris_server.py")
        launcher = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(launcher)
        shared = mock.Mock()
        shared.main.return_value = 0
        loader = mock.Mock()
        with mock.patch.object(launcher.importlib.util, "spec_from_file_location", return_value=mock.Mock(loader=loader)) as found, \
                mock.patch.object(launcher.importlib.util, "module_from_spec", return_value=shared), \
                mock.patch.object(launcher.os, "umask") as umask:
            self.assertEqual(launcher.main(), 0)
        umask.assert_called_once_with(0o077)            # logs, chats and the token: this account only
        self.assertEqual(Path(found.call_args.args[1]), ROOT / "scripts" / "linux" / "iris_server.py")
        shared.main.assert_called_once_with(mode="macos", toast=macos_system.notify)

    def test_the_launch_agent(self):
        base = "/Users/u/Library/Application Support/iris-local"
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp, "LaunchAgents", launch_agent.FILE)
            launch_agent.write(target, launch_agent.agent(f"{base}/app", f"{base}/venv", f"{base}/tools", base))
            job = plistlib.loads(target.read_bytes())
            self.assertEqual([path.name for path in target.parent.iterdir()], [launch_agent.FILE])
        self.assertEqual(job["Label"], "local.iris.server")
        self.assertEqual(job["ProgramArguments"], [f"{base}/venv/bin/python", f"{base}/app/scripts/macos/iris_server.py"])
        self.assertEqual((job["RunAtLoad"], job["KeepAlive"], job["Umask"]), (True, {"SuccessfulExit": False}, 0o077))
        self.assertTrue(job["EnvironmentVariables"]["PATH"].startswith(f"{base}/tools/ollama:"))
        self.assertNotIn("IRIS_DATA_DIR", job["EnvironmentVariables"])
        self.assertNotIn("0.0.0.0", str(job))

    def test_a_path_that_would_break_the_file_is_refused(self):
        good = "/Users/u/iris"
        for bad in ("relative", "/Users/a:b/iris", "/Users/a\nb"):
            with self.subTest(bad=bad), mock.patch.object(launch_agent.os.path, "isabs", posixpath.isabs), \
                    self.assertRaises(ValueError):
                launch_agent.agent(good, good, good, bad)


if __name__ == "__main__":
    unittest.main()
