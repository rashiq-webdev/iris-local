"""Static security properties of the Android app that no JVM test can reach, proven by reading the manifest and sources
(companion abuse cases S03, S04, S12, S13, S14; no emulator, no gradle). A new exported component, a mutable
PendingIntent or code that flips a system setting makes these fail and needs a decision."""
import re
import unittest
from pathlib import Path
from xml.etree import ElementTree

MAIN = Path(__file__).resolve().parent.parent / "android" / "app" / "src" / "main"
ANDROID = "{http://schemas.android.com/apk/res/android}"
# Components other apps may reach, and why. Everything else must be exported="false".
EXPORTED = {
    ".MainActivity": "launcher",
    ".ShareActivity": "share target: shows the shared item for the user to confirm",
    ".companion.access.ShareAskActivity": "share target: shows the shared item for the user to confirm",
    ".JarvisNotifications": "notification listener: only the system can bind (BIND_NOTIFICATION_LISTENER_SERVICE)",
    ".companion.access.JarvisTileService": "Quick Settings tile: only the system can bind (BIND_QUICK_SETTINGS_TILE)",
}
SYSTEM_BOUND = {".JarvisNotifications": "android.permission.BIND_NOTIFICATION_LISTENER_SERVICE",
                ".companion.access.JarvisTileService": "android.permission.BIND_QUICK_SETTINGS_TILE"}


def sources():
    return sorted(MAIN.rglob("*.kt"))


class Manifest(unittest.TestCase):
    def setUp(self):
        self.root = ElementTree.parse(MAIN / "AndroidManifest.xml").getroot()
        self.components = [node for tag in ("activity", "service", "receiver", "provider")
                           for node in self.root.iter(tag)]

    def test_backup_is_off(self):
        self.assertEqual(self.root.find("application").get(ANDROID + "allowBackup"), "false")  # S14

    def test_only_the_known_components_are_exported(self):
        exported = {node.get(ANDROID + "name"): node for node in self.components if node.get(ANDROID + "exported") == "true"}
        self.assertEqual(sorted(EXPORTED), sorted(exported), "a new exported component needs a decision (S12)")
        missing = [node.get(ANDROID + "name") for node in self.components if node.get(ANDROID + "exported") is None
                   and node.find("intent-filter") is not None]
        self.assertEqual([], missing, "a component with an intent filter must say exported explicitly")

    def test_system_bound_components_demand_the_system_permission(self):
        for node in self.components:
            name = node.get(ANDROID + "name")
            if name in SYSTEM_BOUND:
                self.assertEqual(node.get(ANDROID + "permission"), SYSTEM_BOUND[name], name)

    def test_the_accessibility_service_is_not_exported_and_is_system_bound(self):
        node = next(n for n in self.components if n.get(ANDROID + "name") == ".PhoneControl")
        self.assertEqual(node.get(ANDROID + "exported"), "false")
        self.assertEqual(node.get(ANDROID + "permission"), "android.permission.BIND_ACCESSIBILITY_SERVICE")


class SourceRules(unittest.TestCase):
    def test_every_pending_intent_is_immutable(self):  # S13
        bad, seen = [], 0
        for path in sources():
            text = path.read_text(encoding="utf-8")
            for match in re.finditer(r"PendingIntent\.get(?:Activity|Activities|Service|ForegroundService|Broadcast)\(", text):
                seen += 1
                depth, index = 1, match.end()
                while index < len(text) and depth:
                    depth += {"(": 1, ")": -1}.get(text[index], 0)
                    index += 1
                call = text[match.start():index]
                if "FLAG_IMMUTABLE" not in call or "FLAG_MUTABLE" in call:
                    bad.append(f"{path.name}:{text.count(chr(10), 0, match.start()) + 1}")
        self.assertGreater(seen, 8)
        self.assertEqual([], bad)

    def test_no_code_changes_system_settings_or_enables_its_own_services(self):  # S04
        pattern = re.compile(r"Settings\.(Secure|Global|System)\.put(String|Int|Long|Float)|WRITE_SECURE_SETTINGS|"
                             r"DevicePolicyManager|setNotificationListenerAccessGranted|"
                             r"ENABLED_ACCESSIBILITY_SERVICES\s*,\s*[^)]*put|Runtime\.getRuntime\(\)\.exec\([^)]*settings put")
        offenders = []
        for path in sources():
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if pattern.search(line) and not line.lstrip().startswith(("//", "*", "/*")):
                    offenders.append(f"{path.name}:{number}: {line.strip()[:90]}")
        self.assertEqual([], offenders)
        manifest = (MAIN / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertNotIn("WRITE_SECURE_SETTINGS", manifest)

    def test_only_the_companion_opt_in_toggles_components_and_only_its_own(self):  # S12
        users = {}
        for path in sources():
            text = path.read_text(encoding="utf-8")
            for match in re.finditer(r"setComponentEnabledSetting\((.*)", text):
                users.setdefault(path.name, []).append(match.group(1))
        self.assertEqual(["CompanionAccess.kt"], sorted(users))
        self.assertTrue(all("app.packageName" in call for call in users["CompanionAccess.kt"]))

    def test_the_approval_panel_ignores_obscured_touches(self):  # S03
        text = (MAIN / "java/com/jarvis/local/companion/ui/CompanionPanelView.kt").read_text(encoding="utf-8")
        self.assertIn("filterTouchesWhenObscured = true", text)


if __name__ == "__main__":
    unittest.main()
