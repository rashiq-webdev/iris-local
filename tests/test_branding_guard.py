"""Branding guards (IRIS program P1a).

1. The central constants agree on every platform (Python, desktop TypeScript, desktop Rust, Android Kotlin and XML,
   window titles, the HTML title).
2. Internal identifiers are untouched: the Android application ID, the Tauri productName and identifier, the data
   folder, the credential prefix, the env var names and the Rust crate names. The expected values are written out
   here on purpose: changing one needs an edit to this file and so a reviewer's eye (REBRANDING_PLAN.md section 4).
3. No new hard-coded legacy display name outside the constants: a per-file ratchet over user-facing sources.
   `tests/fixtures/branding_baseline.json` holds today's counts (prompts, spoken text, server messages and
   documentation strings that are P2a or later work). A count may go down; it may not go up, and a file that is not
   in the baseline may not gain the name. After removing occurrences run
   `python -m tests.test_branding_guard --update` to lower the baseline.

The old wake phrase "Hey Jarvis" is still masked before counting, but no code says it any more (owner decision 2026-12-08).
"""
import ast
import json
import re
import sys
import unittest
from pathlib import Path

from jarvis_core import branding

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "tests" / "fixtures" / "branding_baseline.json"

# The same rule the migration used: a standalone display word, not an identifier (JarvisClient, Jarvis-Server,
# Jarvis.kt, JarvisWake, Jarvis::listening).
LEGACY = re.compile(r"(?<![\w\-./$@])Jarvis(?![\w\-]|\.\w|::)")
WAKE = re.compile(r"Hey,? Jarvis", re.I)

EXCLUDED_PARTS = {"node_modules", "dist", "target", "__pycache__", "build", ".gradle", "payload", "test", "tests",
                  "androidTest", "fixtures"}
EXCLUDED_NAMES = {"branding.py", "branding.ts", "branding.rs", "Branding.kt", "branding.xml"}
SCANNED_SUFFIXES = {".py", ".ts", ".tsx", ".kt", ".xml", ".html", ".js", ".json", ".nsh", ".rs"}
SCAN_ROOTS = ["desktop/src", "desktop/index.html", "desktop/src-tauri/src", "desktop/src-tauri/tauri.conf.json",
              "desktop/src-tauri/installer-hooks.nsh", "android/app/src/main", "jarvis_core", "jarvis_server",
              "jarvis_live", "jarvis_skills", "skills", "static", "voice_call.html"]
ROOT_PY = sorted(p.name for p in ROOT.glob("*.py"))

# Second ratchet (the 2026-12 "no Jarvis anywhere" rename): the surfaces a person reads that the first one never scanned.
# Scripts and the installer's PowerShell, the READMEs, the help articles, the website and the GitHub templates. Markdown
# headings start with "#", so for these files only PowerShell comment lines are skipped. Historical records (docs/,
# CHANGELOG, IMPLEMENTATION_*, release and test reports) are deliberately outside it.
SURFACE_BASELINE = ROOT / "tests" / "fixtures" / "branding_baseline_surfaces.json"
SURFACE_ROOTS = ["scripts", "README.md", "PRIVACY.md", "SECURITY.md", "CONTRIBUTING.md", "CAPABILITIES.md", "help",
                 "website", ".github", "requirements", "config"]
SURFACE_SUFFIXES = {".ps1", ".md", ".mdx", ".json", ".yml", ".yaml", ".txt", ".tsx", ".xml", ".py"}
SURFACE_EXCLUDED = {"node_modules", ".next", "sandbox", "release_privacy_allowlist.toml"}


def _files():
    paths = []
    for entry in SCAN_ROOTS + ROOT_PY:
        base = ROOT / entry
        found = [base] if base.is_file() else sorted(base.rglob("*")) if base.is_dir() else []
        for path in found:
            relative = path.relative_to(ROOT)
            if (path.is_file() and path.suffix in SCANNED_SUFFIXES and path.name not in EXCLUDED_NAMES
                    and not (set(relative.parts) & EXCLUDED_PARTS)
                    and not path.name.endswith((".test.ts", ".test.tsx"))
                    and "mipmap" not in relative.parts):
                paths.append(path)
    return paths


def _python_strings(text):
    """String literals that are not docstrings (docstrings and comments are developer text, not display text)."""
    tree = ast.parse(text)
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant):
                docstrings.add(id(body[0].value))
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings]


def count_legacy(path):
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix == ".py":
        try:
            return sum(len(LEGACY.findall(WAKE.sub("", s))) for s in _python_strings(text))
        except SyntaxError:
            pass
    total = 0
    in_block = False
    for line in text.splitlines():
        stripped = line.strip()
        if in_block:
            in_block = "*/" not in line and "-->" not in line
            continue
        if stripped.startswith(("/*", "<!--")) and not ("*/" in stripped or "-->" in stripped):
            in_block = True
            continue
        if stripped.startswith(("//", "*", "/*", "#", "<!--", ";")):
            continue
        total += len(LEGACY.findall(WAKE.sub("", line)))
    return total


def surface_files():
    paths = []
    for entry in SURFACE_ROOTS:
        base = ROOT / entry
        found = [base] if base.is_file() else sorted(base.rglob("*")) if base.is_dir() else []
        for path in found:
            if (path.is_file() and path.suffix in SURFACE_SUFFIXES and not (set(path.relative_to(ROOT).parts) & SURFACE_EXCLUDED)
                    and not (path.suffix == ".py" and path.parent.name == "scripts")):   # dev tooling: first ratchet's call
                paths.append(path)
    return paths


def count_surface(path):
    total = 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if path.suffix == ".ps1" and line.strip().startswith("#"):
            continue
        total += len(LEGACY.findall(WAKE.sub("", line)))
    return total


def surface_counts():
    counts = {}
    for path in surface_files():
        found = count_surface(path)
        if found:
            counts[path.relative_to(ROOT).as_posix()] = found
    return counts


def current_counts():
    counts = {}
    for path in _files():
        found = count_legacy(path)
        if found:
            counts[path.relative_to(ROOT).as_posix()] = found
    return counts


class Constants(unittest.TestCase):
    def test_names(self):
        self.assertEqual(branding.PRODUCT_NAME, "IRIS Local")
        self.assertEqual(branding.ASSISTANT_NAME, "Iris")
        self.assertNotEqual(branding.PRODUCT_NAME, branding.ASSISTANT_NAME)
        self.assertEqual(branding.WAKE_PHRASE, "Hey Iris")        # 2026-12-08: Hey Iris only
        self.assertEqual(branding.SETUP_NAME, "Iris Setup")
        self.assertEqual(branding.HELP_NAME, "Iris Help")

    def test_every_platform_agrees(self):
        ts = (ROOT / "desktop/src/branding.ts").read_text(encoding="utf-8")
        for key, value in (("product", branding.PRODUCT_NAME), ("assistant", branding.ASSISTANT_NAME),
                           ("legacyName", branding.LEGACY_NAME), ("tagline", branding.TAGLINE),
                           ("taglineAlt", branding.TAGLINE_ALT), ("wakePhrase", branding.WAKE_PHRASE),
                           ("desktopApp", branding.DESKTOP_APP_NAME), ("mobileApp", branding.MOBILE_APP_NAME),
                           ("live", branding.LIVE_NAME), ("setup", branding.SETUP_NAME), ("help", branding.HELP_NAME)):
            self.assertIn(f'{key}: "{value}"', ts, key)
        kt = (ROOT / "android/app/src/main/java/com/jarvis/local/Branding.kt").read_text(encoding="utf-8")
        for key, value in (("PRODUCT", branding.PRODUCT_NAME), ("ASSISTANT", branding.ASSISTANT_NAME),
                           ("LEGACY_NAME", branding.LEGACY_NAME), ("TAGLINE", branding.TAGLINE),
                           ("TAGLINE_ALT", branding.TAGLINE_ALT), ("WAKE_PHRASE", branding.WAKE_PHRASE)):
            self.assertIn(f'const val {key} = "{value}"', kt, key)
        rust = (ROOT / "desktop/src-tauri/src/branding.rs").read_text(encoding="utf-8")
        self.assertIn(f'ASSISTANT_NAME: &str = "{branding.ASSISTANT_NAME}"', rust)
        self.assertIn(f'PRODUCT_NAME: &str = "{branding.PRODUCT_NAME}"', rust)
        self.assertIn(f'DESKTOP_APP_NAME: &str = "{branding.DESKTOP_APP_NAME}"', rust)
        xml = (ROOT / "android/app/src/main/res/values/branding.xml").read_text(encoding="utf-8")
        self.assertIn(f'name="brand_assistant_name" translatable="false">{branding.ASSISTANT_NAME}<', xml)
        self.assertIn(f'name="brand_product_name" translatable="false">{branding.PRODUCT_NAME}<', xml)

    def test_window_titles_follow_the_assistant_name(self):
        config = json.loads((ROOT / "desktop/src-tauri/tauri.conf.json").read_text(encoding="utf-8"))
        self.assertEqual([w["title"] for w in config["app"]["windows"]], [branding.ASSISTANT_NAME] * 2)
        html = (ROOT / "desktop/index.html").read_text(encoding="utf-8")
        self.assertIn(f"<title>{branding.ASSISTANT_NAME}</title>", html)

    def test_compat_block_is_the_reviewed_list(self):
        self.assertEqual(branding.COMPAT, {
            "android_application_id": "com.jarvis.local",
            "android_namespace": "com.jarvis.local",
            "tauri_product_name": "Iris",
            "tauri_identifier": "local.jarvis.desktop",
            "data_dir_name": "OpenJarvisLocal",
            "credential_prefix": "iris/",
            "legacy_credential_prefix": "local-jarvis/",
            "python_distribution": "local-jarvis",
            "scheduled_task": "Jarvis-Server",
            "deep_link_scheme": "jarvis-connect",
            "env_vars": ("JARVIS_DIR", "JARVIS_URL", "JARVIS_VERSION", "JARVIS_ANDROID_BUILD_DIR",
                         "JARVIS_STAGE_NATIVE", "JARVIS_SIGNING_ENV_FILE", "JARVIS_KEYSTORE", "JARVIS_KEY_ALIAS",
                         "JARVIS_KEYSTORE_PASSWORD", "JARVIS_SIGNING_PASSWORD"),
            "rust_crates": ("jarvis-desktop", "jarvis-audio", "jarvis-capture", "jarvis-common", "jarvis-gpu-probe",
                            "jarvis-video"),
        })


class InternalIdentifiersAreUntouched(unittest.TestCase):
    def read(self, path):
        return (ROOT / path).read_text(encoding="utf-8")

    def test_tauri_product_name_and_identifier(self):
        config = json.loads(self.read("desktop/src-tauri/tauri.conf.json"))
        self.assertEqual(config["productName"], "Iris")                 # 2026-12 rename; the installer replaces "Jarvis"
        self.assertEqual(config["mainBinaryName"], "iris-desktop")
        self.assertEqual(config["bundle"]["publisher"], "Iris")
        self.assertEqual(config["identifier"], "local.jarvis.desktop")  # WebView data folder and onboarding flags

    def test_android_application_id_and_namespace(self):
        gradle = self.read("android/app/build.gradle.kts")
        self.assertIn('namespace = "com.jarvis.local"', gradle)
        self.assertIn('applicationId = "com.jarvis.local"', gradle)

    def test_data_folder_credentials_and_distribution(self):
        self.assertIn('Path(os.environ["LOCALAPPDATA"]) / "OpenJarvisLocal"', self.read("jarvis_core/state.py"))
        self.assertIn('PREFIX = "iris/"', self.read("jarvis_core/secret_store.py"))
        self.assertIn('LEGACY_PREFIX = "local-jarvis/"', self.read("jarvis_core/secret_store.py"))
        self.assertIn('name = "local-jarvis"', self.read("pyproject.toml"))
        self.assertIn('OpenJarvisLocal', self.read("desktop/src-tauri/src/main.rs"))

    def test_rust_crate_names(self):
        for crate, path in (("jarvis-desktop", "desktop/src-tauri/Cargo.toml"),
                            ("jarvis-audio", "native/crates/jarvis-audio/Cargo.toml"),
                            ("jarvis-capture", "native/crates/jarvis-capture/Cargo.toml"),
                            ("jarvis-common", "native/crates/jarvis-common/Cargo.toml"),
                            ("jarvis-gpu-probe", "native/crates/jarvis-gpu-probe/Cargo.toml"),
                            ("jarvis-video", "native/crates/jarvis-video/Cargo.toml")):
            self.assertIn(f'name = "{crate}"', self.read(path))

    def test_environment_variable_names_are_still_read_somewhere(self):
        corpus = ""
        for folder in ("scripts", "android", "jarvis_core", "backup"):
            for path in (ROOT / folder).rglob("*"):
                if path.is_file() and path.suffix in {".py", ".ps1", ".kts", ".kt", ".xml", ".json", ".md"} \
                        and not (set(path.parts) & {"build", ".gradle"}):
                    corpus += path.read_text(encoding="utf-8", errors="replace")
        for name in branding.COMPAT["env_vars"]:
            self.assertIn(name, corpus, name)

    def test_scheduled_task_deep_link_and_android_components(self):
        self.assertIn("Jarvis-Server", self.read("scripts/install.ps1"))
        manifest = self.read("android/app/src/main/AndroidManifest.xml")
        self.assertIn('android:scheme="jarvis-connect"', manifest)
        for component in (".JarvisService", ".JarvisNotifications", ".companion.access.JarvisTileService"):
            self.assertIn(f'android:name="{component}"', manifest)

    def test_wake_word_hears_iris_only(self):
        wake = self.read("jarvis_core/wakeword.py")
        self.assertNotIn("jarvis", wake.lower().replace("openjarvislocal", ""))
        self.assertNotIn("hey_jarvis", wake.lower())
        self.assertIn("iris", wake.lower())


class RenamedSurfaces(unittest.TestCase):
    """The names the OS shows (Apps & features, Task Manager, Task Scheduler, Credential Manager) after the 2026-12 rename.
    The display-word regex cannot see these (Jarvis-Server, jarvis-desktop.exe, lower case), so they are asserted here."""

    def read(self, path):
        return (ROOT / path).read_text(encoding="utf-8")

    def test_installer_and_exe_names(self):
        config = json.loads(self.read("desktop/src-tauri/tauri.conf.json"))
        self.assertEqual((config["productName"], config["mainBinaryName"], config["bundle"]["publisher"]),
                         ("Iris", "iris-desktop", "Iris"))
        self.assertEqual(config["identifier"], "local.jarvis.desktop")      # WebView storage + settings carry over
        self.assertNotIn("Jarvis", self.read("desktop/src-tauri/Cargo.toml").split("[build-dependencies]")[0].split("description")[1])

    def test_installer_replaces_the_old_install(self):
        hooks = self.read("desktop/src-tauri/installer-hooks.nsh")
        for needle in ('"Software\\jarvis\\Jarvis"', "Uninstall\\Jarvis", 'uninstall.exe" /S _?=', 'Run" "Jarvis"',
                       'Run" "${PRODUCTNAME}"', "Iris HUD.lnk", "Abort "):
            self.assertIn(needle, hooks)
        code = "\n".join(line for line in hooks.splitlines() if not line.strip().startswith(";"))
        self.assertNotIn("DeleteAppData", code)                               # user data is never removed
        self.assertNotIn("OpenJarvisLocal", code)
        self.assertNotIn("RMDir /r \"$LOCALAPPDATA", code)
        self.assertNotIn("local.jarvis.desktop", code)

    def test_scheduled_tasks_are_registered_under_iris_names_and_the_old_ones_are_removed(self):
        for script, new, old in (("scripts/install.ps1", "Iris-Server", "Jarvis-Server"),
                                 ("scripts/remote-call.ps1", "Iris-VoiceCallServer", "OpenJarvis-VoiceCallServer"),
                                 ("scripts/monitor.ps1", "Iris-BackgroundMonitor", "OpenJarvis-BackgroundMonitor"),
                                 ("scripts/startup.ps1", "Iris-LocalDashboard", "OpenJarvis-LocalDashboard"),
                                 ("scripts/setup-boot-start.ps1", "Iris-VoiceCallServer-Boot", "OpenJarvis-VoiceCallServer-Boot"),
                                 ("scripts/setup-unlock.ps1", "Iris-Unlocker", "OpenJarvis-Unlocker"),
                                 ("scripts/run-secure-desktop-probe.ps1", "Iris-SecureProbe", "OpenJarvis-SecureProbe")):
            if not (ROOT / script).exists():  # owner-only scripts are not in the public export
                continue
            text = self.read(script)
            self.assertRegex(text, rf"""\$(task|TaskName|startupTask) = ['"]{new}['"]""", script)
            self.assertIn(old, text, script)                                   # the migration knows the old name
            self.assertRegex(text, r"Unregister-ScheduledTask", script)

    def test_credentials_are_copied_to_the_new_prefix_not_lost(self):
        from jarvis_core import secret_store
        self.assertEqual((secret_store.PREFIX, secret_store.LEGACY_PREFIX), ("iris/", "local-jarvis/"))
        stored = {"local-jarvis/groq-api-key": "gsk-test"}
        written = {}

        class Fake:
            CRED_TYPE_GENERIC = 1
            CRED_PERSIST_LOCAL_MACHINE = 2

            @staticmethod
            def CredRead(target, kind):
                if target in written:
                    return {"CredentialBlob": written[target]}
                if target in stored:
                    return {"CredentialBlob": stored[target]}
                raise OSError("missing")

            @staticmethod
            def CredWrite(cred, flags):
                written[cred["TargetName"]] = cred["CredentialBlob"]

            @staticmethod
            def CredDelete(target, kind):
                if target in stored or target in written:
                    stored.pop(target, None)
                    written.pop(target, None)
                else:
                    raise OSError("missing")

        from unittest import mock
        with mock.patch.object(secret_store, "win32cred", Fake):
            self.assertEqual(secret_store.get_secret("groq-api-key"), "gsk-test")
            self.assertEqual(written, {"iris/groq-api-key": "gsk-test"})
            self.assertIn("local-jarvis/groq-api-key", stored)                 # copied, not moved
            self.assertTrue(secret_store.delete_secret("groq-api-key"))
            self.assertEqual((stored, written), ({}, {}))                     # deleting removes both

    def test_iris_settings_command_and_compat_forwarders(self):
        self.assertIn("settings.py", self.read("scripts/iris-settings.ps1"))
        self.assertIn("iris-settings.ps1", self.read("scripts/jarvis-settings.ps1"))
        self.assertIn("iris-settings", self.read("desktop/src/views/Models.tsx"))
        self.assertIn("iris-desktop.exe", self.read("scripts/build-release.ps1"))
        self.assertIn("iris-desktop.exe", self.read("voice_call_server.py"))
        self.assertIn("jarvis-desktop.exe", self.read("voice_call_server.py"))   # the pre-rename exe is still accepted


class NoNewHardCodedDisplayName(unittest.TestCase):
    def test_counts_never_go_up(self):
        baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
        now = current_counts()
        grew = {path: (baseline.get(path, 0), count) for path, count in now.items() if count > baseline.get(path, 0)}
        self.assertEqual(grew, {}, "a hard-coded legacy display name was added; use the branding constant "
                                   "(jarvis_core/branding.py, desktop/src/branding.ts, Branding.kt)")

    def test_baseline_is_tight(self):
        baseline = json.loads(BASELINE.read_text(encoding="utf-8"))
        now = current_counts()
        # the public export leaves some files out (internal docs, scripts): only files present here can be stale
        stale = sorted(path for path, count in baseline.items() if (ROOT / path).exists() and now.get(path, 0) < count)
        self.assertEqual(stale, [], "occurrences were removed: run `python -m tests.test_branding_guard --update`")

    def test_surface_counts_never_go_up(self):
        baseline = json.loads(SURFACE_BASELINE.read_text(encoding="utf-8"))
        now = surface_counts()
        grew = {path: (baseline.get(path, 0), count) for path, count in now.items() if count > baseline.get(path, 0)}
        self.assertEqual(grew, {}, "a hard-coded legacy display name was added to a script, README, help article, "
                                   "website page or GitHub template; write the assistant name instead")
        stale = sorted(path for path, count in baseline.items() if (ROOT / path).exists() and now.get(path, 0) < count)
        self.assertEqual(stale, [], "occurrences were removed: run `python -m tests.test_branding_guard --update`")

    def test_served_pages_and_toasts_use_the_assistant_name(self):
        live = (ROOT / "jarvis_server/live_page_files/live.html").read_text(encoding="utf-8")
        self.assertIn(f"<title>{branding.LIVE_NAME}</title>", live)
        for name in ("android/app/src/main/assets/offline.html", "jarvis_server/live_page_files/live.html",
                     "jarvis_server/live_page_files/live.js"):
            self.assertEqual(count_legacy(ROOT / name), 0, name)
        self.assertIn("ASSISTANT_NAME", (ROOT / "notify.py").read_text(encoding="utf-8"))

    def test_the_guard_catches_a_new_name(self):
        self.assertTrue(LEGACY.search("Jarvis is ready"))
        self.assertTrue(LEGACY.search('title = "Ask Jarvis"'))
        for allowed in ("JarvisClient", "Jarvis-Server", "Jarvis.kt", "Jarvis::listening", "JarvisWake", "OpenJarvisLocal"):
            self.assertFalse(LEGACY.search(allowed), allowed)
        self.assertFalse(LEGACY.search(WAKE.sub("", 'Say "Hey Jarvis"')))


if __name__ == "__main__":
    if "--update" in sys.argv:
        BASELINE.parent.mkdir(parents=True, exist_ok=True)
        BASELINE.write_text(json.dumps(dict(sorted(current_counts().items())), indent=1) + "\n", encoding="utf-8")
        print(f"wrote {BASELINE} ({len(current_counts())} files)")
        SURFACE_BASELINE.write_text(json.dumps(dict(sorted(surface_counts().items())), indent=1) + "\n", encoding="utf-8")
        print(f"wrote {SURFACE_BASELINE} ({len(surface_counts())} files)")
    else:
        unittest.main()
