"""What ships to users (D3): only the allowlist, never the stored-PIN unlock, the power-on sign-in, tests or backup."""
import ast
import posixpath
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import stage_payload  # noqa: E402


class StagePayloadTests(unittest.TestCase):
    def test_the_real_tree_ships_the_server_and_nothing_private(self):
        chosen = set(stage_payload.selected(stage_payload.tracked()))
        for needed in ("voice_call_server.py", "assistant.py", "voice_call.html", "jarvis_core/state.py",
                       "jarvis_server/api_v1.py", "LICENSE", "THIRD_PARTY_NOTICES.md", "requirements/core.txt",
                       "skills/claude-status/scripts/check_claude.py"):
            self.assertIn(needed, chosen)
        for private in ("unlock_agent.py", "scripts/setup-unlock.ps1", "scripts/setup-boot-start.ps1", "dashboard.py"):
            self.assertNotIn(private, chosen)
        self.assertFalse([path for path in chosen if path.startswith(("tests/", "backup/", "docs/", "android/",
                                                                       "desktop/", "website/"))])

    def test_the_catalogs_read_at_run_time_are_staged(self):
        # Beta 1 shipped without these: on a clean install model install failed with "Could not read catalog ...model_catalog.json".
        chosen = stage_payload.selected(stage_payload.tracked())
        for needed in ("config/model_catalog.json", "config/community_catalog.json"):
            self.assertIn(needed, chosen)

    def test_every_file_a_staged_script_calls_is_staged(self):
        # serve-local-ollama.ps1 was shipped without the find-python.ps1 it loads.
        chosen = set(stage_payload.selected(stage_payload.tracked()))
        missing, seen = [], 0
        for path in sorted(p for p in chosen if p.endswith(".ps1")):
            text = (stage_payload.ROOT / path).read_text(encoding="utf-8-sig")
            for name in re.findall(r"Join-Path \$PSScriptRoot ['\"]([^'\"]+\.\w+)['\"]", text):
                seen += 1
                target = posixpath.normpath(posixpath.join(posixpath.dirname(path), name.replace("\\", "/")))
                if target not in chosen:
                    missing.append((path, target))
        self.assertGreater(seen, 3)
        self.assertEqual(missing, [])

    def test_everything_the_staged_code_imports_is_staged(self):
        # Beta 2 shipped without jarvis_core/agent/: installed, but its server crashed at start. Imports inside functions
        # count too: those only fail when the feature is used.
        tracked = set(stage_payload.tracked())
        staged = set(stage_payload.selected(sorted(tracked)))
        missing = {}
        for path in sorted(staged):
            if not path.endswith(".py"):
                continue
            package = path.split("/")[:-1]
            for node in ast.walk(ast.parse((stage_payload.ROOT / path).read_text(encoding="utf-8-sig"))):
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    above = package[:len(package) - node.level + 1] if node.level else []
                    base = ".".join(above + ([node.module] if node.module else []))
                    names = [base] + [f"{base}.{alias.name}" for alias in node.names]
                else:
                    continue
                for name in names:
                    for file in (name.replace(".", "/") + ".py", name.replace(".", "/") + "/__init__.py"):
                        if file in tracked and file not in staged:
                            missing.setdefault(file, f"{path}:{node.lineno}")
        self.assertEqual(missing, {})

    def test_the_install_check_is_staged(self):
        chosen = stage_payload.selected(stage_payload.tracked())
        self.assertIn("scripts/check_install.py", chosen)

    def test_star_does_not_cross_folders(self):
        self.assertEqual(stage_payload.selected(["a.py", "tests/b.py", "docs/c.py"]), ["a.py"])

    def test_selected_keeps_non_ascii_names(self):
        self.assertEqual(stage_payload.selected(["static/café.txt"]), ["static/café.txt"])

    def test_checked_source_refuses_a_path_resolving_outside_root(self):
        outside = stage_payload.ROOT.parent / "outside.py"
        with patch.object(Path, "is_symlink", return_value=False), patch.object(Path, "resolve", return_value=outside):
            with self.assertRaisesRegex(SystemExit, r"outside\.py"):
                stage_payload.checked_source("outside.py")

    def test_checked_source_refuses_a_symlink(self):
        with patch.object(Path, "is_symlink", return_value=True):
            with self.assertRaisesRegex(SystemExit, r"linked\.py"):
                stage_payload.checked_source("linked.py")

    def test_a_forbidden_file_stops_the_build(self):
        original = stage_payload.INCLUDE
        stage_payload.INCLUDE = [*original, "backup/**"]
        try:
            with self.assertRaises(SystemExit):
                stage_payload.selected(["backup/claude-code/proxy-key.cmd"])
        finally:
            stage_payload.INCLUDE = original


class VersionShipsTests(unittest.TestCase):
    def test_the_version_file_ships(self):
        # jarvis_core/version.py reads both on the user's PC (Check for updates). Betas 1 to 4 left PRERELEASE out.
        chosen = stage_payload.selected(stage_payload.tracked())
        self.assertIn("VERSION", chosen)
        self.assertIn("PRERELEASE", chosen)

    def test_nothing_is_staged_without_a_version(self):
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(stage_payload.version, "for_release", side_effect=ValueError("The version is not set.")):
            with self.assertRaisesRegex(SystemExit, "version is not set"):
                stage_payload.stage(Path(folder) / "out")
            self.assertFalse((Path(folder) / "out").exists())

    def test_the_certificate_scripts_ship(self):
        # The Help Center tells the user to run them; an installed PC did not have them.
        chosen = stage_payload.selected(stage_payload.tracked())
        for name in ("scripts/iris-cert.ps1", "scripts/install-cert-renew-task.ps1"):
            self.assertIn(name, chosen)


class JarvisLivePayloadTests(unittest.TestCase):
    def test_the_installed_app_gets_jarvis_live(self):
        import sys
        from pathlib import Path

        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
        import stage_payload

        chosen = stage_payload.selected(stage_payload.tracked())
        for path in ("jarvis_server/live_page_files/live.html", "jarvis_server/live_page_files/live.js",
                     "jarvis_live/agent.py", "jarvis_server/live_relay.py", "static/vendor/livekit-client.umd.js"):
            self.assertIn(path, chosen)


class NativeWorkerStaging(unittest.TestCase):
    def _fake_root(self, root):
        exe = Path(root) / stage_payload.NATIVE_EXE
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"MZ fake exe")
        return exe

    def test_nothing_is_staged_without_the_release_variable(self):
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as out:
            self._fake_root(root)
            with patch.object(stage_payload, "ROOT", Path(root)), patch.dict(os.environ, {}, clear=False):
                os.environ.pop(stage_payload.NATIVE_ENV, None)
                self.assertIsNone(stage_payload.stage_native(out))
            self.assertFalse((Path(out) / "bin").exists())

    def test_the_exe_ships_with_its_sha256_when_asked(self):
        import hashlib
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as out:
            self._fake_root(root)
            with patch.object(stage_payload, "ROOT", Path(root)), patch.dict(os.environ, {stage_payload.NATIVE_ENV: "1"}):
                digest = stage_payload.stage_native(out)
            staged = Path(out) / "bin" / "jarvis-video.exe"
            self.assertEqual(digest, hashlib.sha256(staged.read_bytes()).hexdigest())
            self.assertEqual((staged.parent / "jarvis-video.exe.sha256").read_text().strip(), digest)

    def test_asking_for_it_without_a_build_fails_loudly(self):
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as out:
            with patch.object(stage_payload, "ROOT", Path(root)), patch.dict(os.environ, {stage_payload.NATIVE_ENV: "1"}):
                with self.assertRaises(SystemExit):
                    stage_payload.stage_native(out)


class BuildStampTests(unittest.TestCase):
    def test_stamp_changes_with_content_and_ignores_itself(self):
        import tempfile

        with tempfile.TemporaryDirectory() as out:
            folder = Path(out)
            (folder / "a.py").write_text("one", encoding="utf-8")
            first = stage_payload.build_stamp(folder)
            (folder / stage_payload.BUILD_FILE).write_text(first, encoding="ascii")
            self.assertEqual(stage_payload.build_stamp(folder), first)
            (folder / "a.py").write_text("two", encoding="utf-8")
            self.assertNotEqual(stage_payload.build_stamp(folder), first)
