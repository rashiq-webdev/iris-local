"""win32ui must be loaded before other threads run, or the process can crash (jarvis_core/native_preload.py)."""
import ast
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parent.parent

BUSY = """
import sys
sys.path.insert(0, sys.argv[1])
from jarvis_core import native_preload
assert native_preload.load()
import os, threading, time
def churn():
    while True:
        rows = [{} for _ in range(300)]; rows.append(rows); time.sleep(0)
for _ in range(3):
    threading.Thread(target=churn, daemon=True).start()
def first_use():
    from pywinauto import Desktop
    from pywinauto.keyboard import send_keys
worker = threading.Thread(target=first_use); worker.start(); worker.join()
print("ok", flush=True)
os._exit(0)
"""


def loads_first(path):
    """In the program's file, native_preload.load() is called before any import that isn't the standard library."""
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if "native_preload.load()" in ast.unparse(node):
            return True
        names = ([item.name for item in node.names] if isinstance(node, ast.Import)
                 else [node.module or "."] if isinstance(node, ast.ImportFrom) else [])
        if any(name.split(".")[0] not in sys.stdlib_module_names for name in names):
            return False
    return False


class NativePreload(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_first_desktop_use_with_busy_threads_does_not_crash(self):
        done = subprocess.run([sys.executable, "-c", BUSY, str(ROOT)], capture_output=True, text=True, timeout=90)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "ok"), done.stderr[-600:])

    def test_the_server_loads_it_before_anything_else(self):
        self.assertTrue(loads_first(ROOT / "voice_call_server.py"))

    def test_the_tool_server_loads_it_before_its_threads(self):
        source = (ROOT / "jarvis_core" / "mcp_server.py").read_text(encoding="utf-8")
        block = source.split('if __name__ == "__main__":')[1]
        self.assertLess(block.index("native_preload.load()"), block.index("main()"))

    def test_other_systems_are_left_alone(self):
        from unittest import mock

        from jarvis_core import native_preload

        with mock.patch.object(native_preload.sys, "platform", "linux"):
            self.assertFalse(native_preload.load())


if __name__ == "__main__":
    unittest.main()
