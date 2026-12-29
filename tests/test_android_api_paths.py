"""Every /api/v1/... path the Android app calls must be a route the PC really serves (found on the emulator, 2026-12-06:
the Companion's PC status tile and the lock-screen availability call used GET /api/v1/live, which does not exist -> 404)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PREFIXES = {"/api/v1/companion"}  # base paths the app extends with a suffix at run time (EventSync.kt)


def served_routes():
    routes = set()
    for source in [*(ROOT / "jarvis_server").glob("*.py"), ROOT / "voice_call_server.py"]:
        text = source.read_text(encoding="utf-8")
        for match in re.finditer(r'Route\(\s*(ROOT\s*\+\s*)?"([^"]*)"', text):
            routes.add(("/api/v1/live" if match.group(1) else "") + match.group(2))
    return routes


class AndroidApiPathTests(unittest.TestCase):
    def test_every_path_the_app_calls_exists_on_the_pc(self):
        routes = served_routes()
        patterns = [re.compile(re.sub(r"\{[^}]*\}", "[^/]+", route)) for route in routes if "{" in route]
        missing = []
        for source in (ROOT / "android" / "app" / "src" / "main").rglob("*.kt"):
            for number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
                for match in re.finditer(r'"(/api/v1/[A-Za-z0-9_./-]*)', line):
                    path = match.group(1)
                    if path in PREFIXES or path.rstrip("/") in routes or any(p.fullmatch(path) for p in patterns):
                        continue
                    missing.append(f"{path} ({source.name}:{number})")
        self.assertEqual([], missing, "the app calls paths the PC does not serve")


    def test_send_file_gate_matches_the_pc_routes(self):
        """The Companion's "Send file to PC" feature must require exactly the grants the PC's routes check: the share list
        (files.read) and the upload (files.write)."""
        registry = (ROOT / "android" / "app" / "src" / "main" / "java" / "com" / "jarvis" / "local" / "companion" / "core" / "FeatureRegistry.kt").read_text(encoding="utf-8")
        line = next(l for l in registry.splitlines() if 'f("file_transfer"' in l)
        grants = set(re.search(r"pc\(([^)]*)\)", line).group(1).replace('"', "").replace(" ", "").split(","))
        files = (ROOT / "jarvis_server" / "files.py").read_text(encoding="utf-8")
        self.assertIn('"/api/v1/connect/files", web.needs_device(read, files_home)', files)
        self.assertIn('"/api/v1/connect/files/upload", web.needs_device(write, upload_start', files)
        self.assertEqual({"files.read", "files.write"}, grants)


if __name__ == "__main__":
    unittest.main()
