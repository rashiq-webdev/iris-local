"""The Help Center navigation registry: only registered ids with fixed parameters, and no drift from the real screens."""
import re
import unittest
from pathlib import Path

from jarvis_core import help_registry as reg

ROOT = Path(__file__).resolve().parents[1]
NAV = ROOT / "desktop" / "src" / "nav.tsx"
ANDROID = ROOT / "android" / "app" / "src" / "main" / "java" / "com" / "jarvis" / "local" / "companion" / "core"


class RegistryRejectsTests(unittest.TestCase):
    def bad(self, entry):
        self.assertIsNotNone(reg.validate_action(entry), entry)
        with self.assertRaises(reg.InvalidAction):
            reg.resolve(entry)

    def test_arbitrary_urls_are_not_actions(self):
        for url in ("http://evil.example/x", "https://example.org", "jarvis://pair?x=1", "file:///etc/passwd",
                    "javascript:alert(1)", "//host/share"):
            self.bad({"action": url})
            self.bad({"action": "desktop.open_section", "params": {"section": url}})
            self.bad({"action": "desktop.open_section", "params": {"section": "chat"}, "url": url})

    def test_commands_are_not_actions(self):
        for command in ("powershell -c calc", "cmd /c del *", "rm -rf /", "run_shell", "exec", "desktop.run", "open_path"):
            self.bad({"action": command})
            self.bad({"action": "desktop.open_section", "params": {"section": command}})
        self.bad({"action": "desktop.open_section", "params": {"section": "chat", "command": "calc"}})
        self.bad({"command": "calc"})

    def test_unknown_ids_and_wrong_shapes(self):
        self.bad({"action": "desktop.open_section", "params": {"section": "no-such-screen"}})
        self.bad({"action": "desktop.open_section"})  # required parameter missing
        self.bad({"action": "desktop.open_ai_hub", "params": {"tab": "nope"}})
        self.bad({"action": "android.open_feature", "params": {"feature": "voice_assistant"}})  # a local action
        self.bad({"action": "android.open_feature", "params": {"feature": "emergency_stop"}})
        self.bad({"action": "desktop.open_section", "params": {"section": ["chat"]}})
        self.bad({"action": "desktop.open_section", "params": ["chat"]})
        self.bad({"action": 7})
        self.bad("desktop.open_section")
        self.bad(None)
        self.bad({"action": "desktop.open_section", "params": {"section": "chat"}, "label": "x" * 200})
        self.bad({"action": "desktop.open_section", "params": {"section": "chat"}, "label": {"fr": "x"}})

    def test_valid_entries_resolve_to_fixed_descriptors(self):
        self.assertEqual(reg.resolve({"action": "desktop.open_section", "params": {"section": "chat"}})["target"],
                         {"screen": "chat"})
        self.assertEqual(reg.resolve({"action": "desktop.open_section", "params": {"section": "models"}})["target"],
                         {"screen": "ai-hub", "tab": "brains"})
        self.assertEqual(reg.resolve({"action": "desktop.open_ai_hub"})["target"], {"screen": "ai-hub", "tab": "overview"})
        self.assertEqual(reg.resolve({"action": "android.open_tab", "params": {"tab": "devices"}})["target"],
                         {"kind": "tab", "value": "devices"})
        self.assertEqual(reg.resolve({"action": "android.open_feature", "params": {"feature": "ai_hub"}})["target"],
                         {"kind": "screen", "value": "ai_hub"})
        self.assertEqual(reg.resolve({"action": "desktop.open_section", "params": {"section": "chat"},
                                      "label": {"en": "Open Chat", "ta": "Chat"}})["platform"], "windows")


class RegistryDriftTests(unittest.TestCase):
    """The Python tables must equal the sources they were derived from."""

    @unittest.skipUnless(NAV.is_file(), "desktop sources are not in this checkout")
    def test_desktop_sections_match_nav_tsx(self):
        text = NAV.read_text(encoding="utf-8")
        union = text[text.index("export type Section"):text.index("export type Parent")]
        self.assertEqual(tuple(re.findall(r'"([a-z-]+)"', union)), reg.DESKTOP_SECTIONS)
        groups = text[text.index("export const SECTIONS"):]
        labelled = re.findall(r'\{ id: "([a-z-]+)", label: ["`]([^"`]+)["`],', groups)
        self.assertEqual({i for i, _ in labelled} | {"models"}, set(reg.DESKTOP_SECTIONS))  # models: legacy alias, no row

    @unittest.skipUnless(NAV.is_file(), "desktop sources are not in this checkout")
    def test_tab_ids_match_the_views(self):
        views = ROOT / "desktop" / "src" / "views"
        ids = lambda name, var: tuple(re.findall(r'id: "([a-z]+)"', (views / name).read_text(encoding="utf-8").split(var)[1].split("];")[0]))  # noqa: E731
        self.assertEqual(ids("Settings.tsx", "SETTINGS_TABS = ["), reg.SETTINGS_TABS)
        self.assertEqual(ids("Devices.tsx", "DEVICE_TABS = ["), reg.DEVICES_TABS)
        hub = (views / "AiHub.tsx").read_text(encoding="utf-8")
        hub = hub[hub.index("const tabs = ["):].split("];")[0]
        self.assertEqual(tuple(re.findall(r'id: "([a-z]+)"', hub)), reg.AI_HUB_TABS)

    @unittest.skipUnless((ANDROID / "FeatureRegistry.kt").is_file(), "android sources are not in this checkout")
    def test_android_features_match_the_kotlin_registry(self):
        text = (ANDROID / "FeatureRegistry.kt").read_text(encoding="utf-8")
        pattern = re.compile(r'\bf\("(\w+)",.*?,\s*(true|false),\s*FeatureTarget\.(\w+)\(([^)]*)\)', re.S)
        found = {m.group(1): (m.group(2) == "true", m.group(3), m.group(4).strip('"')) for m in pattern.finditer(text)}
        self.assertEqual(set(found), set(reg.ANDROID_FEATURES))
        for feature_id, (stable, kind, value) in reg.ANDROID_FEATURES.items():
            kotlin_stable, kotlin_kind, kotlin_value = found[feature_id]
            self.assertEqual(kotlin_stable, stable, feature_id)
            if kotlin_kind == "LocalAction":
                self.assertEqual(kind, "local", feature_id)
            else:
                self.assertEqual((kotlin_kind.lower(), kotlin_value), (kind, value), feature_id)

    @unittest.skipUnless((ANDROID / "CompanionNotifier.kt").is_file(), "android sources are not in this checkout")
    def test_android_screens_are_the_ones_the_intent_resolver_opens(self):
        text = (ANDROID / "CompanionNotifier.kt").read_text(encoding="utf-8")
        screens = re.findall(r'"(\w+)" -> Intent\(context, \w+Activity', text)
        self.assertEqual(tuple(screens), reg.ANDROID_SCREENS)
        app = re.search(r"APP_SCREENS = setOf\(([^)]*)\)", text).group(1)
        self.assertEqual(tuple(re.findall(r'"(\w+)"', app)), reg.ANDROID_APP_SCREENS)
        feature_text = (ANDROID / "FeatureRegistry.kt").read_text(encoding="utf-8")
        tabs = re.search(r"Tab: a tab of the native shell.*?: ([a-z, ]+)\.", feature_text).group(1)
        self.assertEqual(tuple(t.strip() for t in tabs.split(",")), reg.ANDROID_TABS)
        classic = re.search(r"Classic: a tab of the classic web UI \(MainActivity\.internalTab\): ([a-z, ]+)\.", feature_text).group(1)
        self.assertEqual(tuple(t.strip() for t in classic.split(",")), reg.ANDROID_CLASSIC)

    def test_every_android_navigation_target_is_a_registered_tab_screen_or_classic(self):
        for feature_id, (_stable, kind, value) in reg.ANDROID_FEATURES.items():
            if kind == "tab":
                self.assertIn(value, reg.ANDROID_TABS, feature_id)
            elif kind == "screen":
                self.assertIn(value, reg.ANDROID_SCREENS + reg.ANDROID_APP_SCREENS, feature_id)
            elif kind == "classic":
                self.assertIn(value, reg.ANDROID_CLASSIC, feature_id)
            else:
                self.assertEqual(kind, "local")

    def test_unstable_features_are_carried_over(self):
        self.assertFalse(reg.feature("brain_profiles").stable)
        self.assertFalse(reg.feature("jarvis-live").stable)
        self.assertFalse(reg.feature("hey_iris").stable)
        self.assertTrue(reg.feature("ai_hub").stable)


if __name__ == "__main__":
    unittest.main()
