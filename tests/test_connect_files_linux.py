"""Sharing PC files with a phone on Linux: only the home folder and the owner's own drives, never what is private in them.
Real files, links and a real pipe in a temporary home folder."""
import hashlib
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import connect_files, state, tools_connect  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402


@unittest.skipIf(sys.platform == "win32", "the Linux rules (Windows: tests/test_connect_files.py)")
class LinuxSharing(IsolatedState):
    def setUp(self):
        super().setUp()
        self.home = self.root / "home" / "asha"
        self.data = self.home / ".local/share/iris-local"
        for folder in (self.data, self.home / "Documents", self.home / ".ssh", self.home / "snap/firefox/common", self.root / "home/ravi"):
            folder.mkdir(parents=True)
        (self.home / "Documents/notes.txt").write_text("hello", encoding="utf-8")
        (self.home / ".ssh/id_ed25519").write_text("secret", encoding="utf-8")
        (self.home / "snap/firefox/common/logins.json").write_text("secret", encoding="utf-8")
        (self.root / "home/ravi/private.txt").write_text("secret", encoding="utf-8")
        for patch in (mock.patch.dict(os.environ, {"HOME": str(self.home)}), mock.patch.object(state, "ROOT", self.data),
                      mock.patch.object(connect_files, "UPLOADS", self.data / "connect/uploads"),
                      mock.patch.object(connect_files, "HISTORY", self.data / "connect/transfers.json")):
            patch.start()
            self.addCleanup(patch.stop)

    def names(self, share, rel=""):
        return [i["name"] for i in connect_files.listing(share["id"], rel)["items"]]

    def test_only_folders_inside_the_home_folder_can_be_shared(self):
        for bad in ("/", "/etc", "/proc", "/sys", "/dev", "/root", "/var", "/usr", "/tmp", "/mnt", "/mnt/c", "/media", str(self.home), str(self.root), str(self.root / "home"),
                    str(self.root / "home/ravi"), str(self.home / ".ssh"), str(self.data), str(self.home / "snap")):
            if os.path.isdir(bad):
                with self.assertRaises(PermissionError, msg=bad):
                    connect_files.check_share_root(bad)
        self.assertEqual(connect_files.check_share_root(str(self.home / "Documents")), self.home / "Documents")
        self.assertEqual(connect_files.check_share_root("known:documents"), self.home / "Documents")

    def test_a_hand_written_record_for_the_whole_home_folder_shows_no_private_place(self):
        share = {"id": "home", "path": str(self.home), "name": "Home", "write": True}
        state.save_settings({connect_files.SETTING: [share]})
        self.assertEqual(self.names(share), ["Documents"])
        for rel in (".ssh/id_ed25519", ".ssh", "snap/firefox/common/logins.json", ".local/share/iris-local"):
            with self.assertRaises(PermissionError, msg=rel):
                connect_files.resolve(share["id"], rel)
        with self.assertRaises(ValueError):
            connect_files.resolve(share["id"], "../ravi/private.txt")
        self.assertEqual(connect_files.search(share["id"], "", "logins")["items"], [])

    def test_a_link_out_of_the_share_is_not_followed(self):
        os.symlink(self.root / "home/ravi", self.home / "Documents/ravi")
        os.symlink("/etc/passwd", self.home / "Documents/users.txt")
        share = connect_files.add_share(str(self.home / "Documents"), "Docs")
        self.assertEqual(self.names(share), ["notes.txt"])
        for rel in ("ravi/private.txt", "users.txt"):
            with self.assertRaises(PermissionError, msg=rel):
                connect_files.resolve(share["id"], rel)

    def test_a_pipe_is_refused_instead_of_waiting_for_ever(self):
        os.mkfifo(self.home / "Documents/pipe.txt")
        share = connect_files.add_share(str(self.home / "Documents"), "Docs")
        with self.assertRaises(PermissionError):
            connect_files.preview(share["id"], "pipe.txt")

    def test_a_link_swapped_in_after_the_check_is_not_opened(self):
        link = self.home / "Documents/late.txt"
        os.symlink(self.home / ".ssh/id_ed25519", link)
        with self.assertRaises(OSError):
            connect_files.open_shared(link)
        os.mkfifo(self.home / "Documents/pipe")
        with self.assertRaises(PermissionError):
            connect_files.open_shared(self.home / "Documents/pipe")
        with connect_files.open_shared(self.home / "Documents/notes.txt") as handle:
            self.assertEqual(handle.read(), b"hello")

    def test_another_drive_mounted_inside_a_share_is_refused(self):
        share = connect_files.add_share(str(self.home / "Documents"), "Docs")
        real = os.stat

        def other_drive(path, *args, **kwargs):
            info = real(path, *args, **kwargs)
            if str(path).endswith("notes.txt"):
                return os.stat_result([info.st_mode, info.st_ino, info.st_dev + 1, *info[3:10]])
            return info

        with mock.patch("os.stat", other_drive), self.assertRaisesRegex(PermissionError, "Another drive"):
            connect_files.resolve(share["id"], "notes.txt")

    def test_a_record_written_by_hand_is_still_fenced(self):
        state.save_settings({connect_files.SETTING: [{"id": "aa", "path": "/etc", "name": "x", "write": True}]})
        with self.assertRaises(PermissionError):
            connect_files.resolve("aa", "passwd")

    def test_a_file_arrives_whole_and_programs_are_refused(self):
        share = connect_files.add_share(str(self.home / "Documents"), "Docs", write=True)
        body = b"photo" * 1000
        up = connect_files.start_upload(share["id"], "", "photo.jpg", len(body), hashlib.sha256(body).hexdigest(), "phone")
        connect_files.write_chunk(up["id"], "phone", 0, body)
        connect_files.finish_upload(up["id"], "phone")
        self.assertEqual((self.home / "Documents/photo.jpg").read_bytes(), body)
        self.assertFalse(os.access(self.home / "Documents/photo.jpg", os.X_OK))
        for name in ("run.sh", "app.desktop", "tool.AppImage", ".bashrc"):
            with self.assertRaises((PermissionError, ValueError), msg=name):
                connect_files.start_upload(share["id"], "", name, 3, "", "phone")

    def test_an_upload_to_another_drive_is_staged_there(self):
        share = connect_files.add_share(str(self.home / "Documents"), "Docs", write=True)
        with mock.patch.object(connect_files, "_drive", lambda folder: str("connect" in str(folder))):
            up = connect_files.start_upload(share["id"], "", "a.jpg", 3, "", "phone")
        self.assertEqual(Path(connect_files.upload_state(up["id"], "phone")[0]["part"]).parent, self.home / "Documents")

    def test_the_assistant_cannot_offer_a_private_file(self):
        self.assertEqual(tools_connect._file_to_send(str(self.home / "Documents/notes.txt")), self.home / "Documents/notes.txt")
        for bad in (self.home / ".ssh/id_ed25519", self.root / "home/ravi/private.txt"):
            with self.assertRaises((PermissionError, ValueError), msg=str(bad)):
                tools_connect._file_to_send(str(bad))

    def test_deleting_stays_off(self):
        share = connect_files.add_share(str(self.home / "Documents"), "Docs", write=True)
        with self.assertRaises(PermissionError):
            connect_files.delete(share["id"], "notes.txt")


if __name__ == "__main__":
    unittest.main()
