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

The wake phrase "Hey Jarvis" is masked before counting: it stays as long as the wake word models do.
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
        self.assertEqual(branding.WAKE_PHRASE, "Hey Jarvis")      # no "Hey Iris" model exists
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
            "tauri_product_name": "Jarvis",
            "tauri_identifier": "local.jarvis.desktop",
            "data_dir_name": "OpenJarvisLocal",
            "credential_prefix": "local-jarvis/",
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
        self.assertEqual(config["productName"], "Jarvis")               # installer upgrade identity (P1c)
        self.assertEqual(config["identifier"], "local.jarvis.desktop")  # WebView data folder and onboarding flags

    def test_android_application_id_and_namespace(self):
        gradle = self.read("android/app/build.gradle.kts")
        self.assertIn('namespace = "com.jarvis.local"', gradle)
        self.assertIn('applicationId = "com.jarvis.local"', gradle)

    def test_data_folder_credentials_and_distribution(self):
        self.assertIn('Path(os.environ["LOCALAPPDATA"]) / "OpenJarvisLocal"', self.read("jarvis_core/state.py"))
        self.assertIn('PREFIX = "local-jarvis/"', self.read("jarvis_core/secret_store.py"))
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

    def test_wake_word_still_hears_jarvis_only(self):
        wake = self.read("jarvis_core/wakeword.py")
        self.assertIn("jarvis", wake.lower())
        self.assertNotRegex(wake, r"(?i)hey,?\s*iris")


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
    else:
        unittest.main()
