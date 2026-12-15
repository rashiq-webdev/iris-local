"""PC files: whole drives and the user folder may be shared, but what's private never leaves the PC (owner,
2026-12-02: "give access to all folders"). These read this PC's real folders (never write or create there) to check
the ways a fence leaks: short 8.3 names, case, a trailing dot, the other account, keys outside AppData."""
import ctypes
import os
from pathlib import Path
import sys
import unittest

from jarvis_core import connect_files, tools_files
from tests.test_core import IsolatedState
from tests.test_connect_files import Base

HOME = Path(os.environ.get("USERPROFILE") or Path.home())


def short(path):
    buffer = ctypes.create_unicode_buffer(400)
    ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, 400)
    return buffer.value or str(path)


class RealFenceTests(unittest.TestCase):
    def test_private_places_in_every_spelling(self):
        private = [
            HOME / "AppData", HOME / "AppData" / "Local" / "OpenJarvisLocal",
            Path(short(HOME / "AppData")), Path(short(HOME)) / "AppData",       # USER~1, APPDAT~1
            Path(str(HOME / "AppData").upper()), Path(str(HOME / "AppData") + "."),
            HOME / ".claude.json", HOME / ".ssh", HOME / ".codex" / "auth.json", HOME / "project" / ".env",
            HOME / "keys",
            Path(os.environ.get("WINDIR", r"C:\Windows")), Path(short(os.environ.get("ProgramFiles", r"C:\Program Files"))),
            Path(r"C:\ProgramData\JarvisUnlock"), Path(r"C:\ProgramData\JarvisShared"),
            Path(r"C:\$Recycle.Bin"), Path(r"C:\pagefile.sys"), Path(r"C:\System Volume Information"),
        ]
        try:
            private.append(Path(tools_files.known_folder("documents")) / "Jarvis signing" / "release.jks")
        except (OSError, ValueError):
            pass
        others = [p for p in HOME.parent.iterdir() if p.name.casefold() not in (HOME.name.casefold(), "public")]
        private += others[:3]                                                    # the other Windows account(s)
        for path in private:
            with self.subTest(path=str(path)):
                self.assertTrue(connect_files._private(path), path)  # noqa: SLF001

    def test_ordinary_folders_stay_reachable(self):
        for path in (HOME / "Documents", HOME / "Downloads", HOME / "OneDrive" / "Pictures", Path(r"C:\Users\Public"),
                     Path(r"D:\Projects\notes.txt")):
            with self.subTest(path=str(path)):
                self.assertFalse(connect_files._private(path), path)  # noqa: SLF001


class OwnListTests(IsolatedState):
    def test_the_owners_own_private_folders_from_the_settings(self):
        from jarvis_core import state

        extra = HOME / "a-private-folder"
        self.assertFalse(connect_files._private(extra / "x.txt"))  # noqa: SLF001
        state.save_settings({"connect_private_folders": [str(extra)]})
        self.assertTrue(connect_files._private(extra / "x.txt"))  # noqa: SLF001


@unittest.skipUnless(sys.platform == "win32", "shares of C:\\ are Windows-only")
class WholeDriveTests(IsolatedState):
    """A share of C:\\ on the real disk (settings are isolated; nothing is written)."""

    def setUp(self):
        super().setUp()
        self.drive = connect_files.add_share("C:\\", "This PC (C:)")["id"]

    def test_private_folders_are_unreachable_and_unlisted(self):
        me = HOME.relative_to("C:\\").as_posix()
        short_me = Path(short(HOME)).relative_to("C:\\").as_posix()
        for rel in ("Windows", "Windows/System32", "ProgramData/JarvisUnlock", "Program Files",
                    f"{me}/AppData", f"{short_me}/AppData", f"{me}/AppData/Local/OpenJarvisLocal",
                    f"{me}/.ssh", f"{me}/.claude.json"):
            with self.subTest(rel=rel), self.assertRaises((PermissionError, FileNotFoundError)):
                connect_files.resolve(self.drive, rel)
        top = {i["name"].casefold() for i in connect_files.listing(self.drive, "")["items"]}
        self.assertTrue({"windows", "programdata", "program files", "$recycle.bin", "pagefile.sys"}.isdisjoint(top))
        self.assertIn("users", top)
        mine = {i["name"].casefold() for i in connect_files.listing(self.drive, me)["items"]}
        self.assertNotIn("appdata", mine)
        self.assertFalse(any(name.startswith(".") for name in mine))
        self.assertIn("documents", mine) if (HOME / "Documents").is_dir() else None

    def test_search_never_returns_private_paths_and_is_bounded(self):
        result = connect_files.search(self.drive, HOME.relative_to("C:\\").as_posix(), "jarvis")
        for item in result["items"]:
            path = item["path"].casefold()
            self.assertNotIn("/appdata/", "/" + path + "/")
            self.assertFalse(any(part.startswith(".") for part in path.split("/")), path)


class WriteFenceTests(Base):
    """Writes through a writable share that holds a private place (the test home's own AppData)."""

    def test_uploads_and_deletes_never_reach_private_places(self):
        appdata = self.home / "AppData" / "Roaming"
        appdata.mkdir(parents=True)
        (appdata / "token.txt").write_text("secret", encoding="utf-8")
        home_share = connect_files.add_share(str(self.home), "Home", write=True)["id"]
        with self.assertRaises(PermissionError):
            connect_files.start_upload(home_share, "AppData/Roaming", "x.txt", 1, "0" * 64, "phone")
        with self.assertRaises(PermissionError):
            connect_files.delete(home_share, "AppData/Roaming/token.txt")
        with self.assertRaises(PermissionError):
            connect_files.preview(home_share, "AppData/Roaming/token.txt")
        self.assertTrue((appdata / "token.txt").exists())


if __name__ == "__main__":
    unittest.main()
