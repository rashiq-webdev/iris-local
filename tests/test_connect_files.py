"""Jarvis Connect C5: shared folders and transfers (real files in a temporary folder; a real junction)."""
import sys as _sys
import unittest as _unittest

if _sys.platform != "win32":
    raise _unittest.SkipTest("Windows-only feature: not available on Linux yet (see docs/linux/LINUX_SUPPORT.md)")
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import app_devices, connect_files, state, tools_files  # noqa: E402
from tests.test_core import IsolatedState  # noqa: E402

LOCAL = ("127.0.0.1", 50123)


def junction(link, target):
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


class Base(IsolatedState):
    def setUp(self):
        super().setUp()
        self.home = self.root / "home"
        self.data = self.root / "jarvis-data"              # stands in for %LOCALAPPDATA%\OpenJarvisLocal
        self.shared = self.home / "Shared"
        (self.shared / "docs").mkdir(parents=True)
        (self.shared / "docs" / "notes.txt").write_text("hello notes", encoding="utf-8")
        (self.shared / "secret-outside").mkdir()
        self.data.mkdir()
        for patch in (mock.patch.object(state, "ROOT", self.data),
                      mock.patch.object(connect_files, "UPLOADS", self.data / "connect" / "uploads"),
                      mock.patch.object(connect_files, "HISTORY", self.data / "connect" / "transfers.json"),
                      mock.patch.object(tools_files, "protected_dirs", return_value=[self.home / "Protected"]),
                      # The test home's own private places (the real ones would fence the temp folders, which live
                      # in the real AppData).
                      mock.patch.object(connect_files, "_private_places", lambda: [
                          connect_files.canon(self.home / "AppData"), connect_files.canon(self.home.parent / "OtherUser")])):
            patch.start()
            self.addCleanup(patch.stop)
        (self.home / "Protected").mkdir()
        self.share = connect_files.add_share(str(self.shared), "Shared", write=True)
        self.sid = self.share["id"]


class ShareRootTests(Base):
    def test_jarvis_data_and_protected_folders_cant_be_shared(self):
        # A folder holding Jarvis's data may be shared now (owner, 2026-12-02: "all folders"), but the data inside
        # stays out of reach on every access.
        parent = connect_files.add_share(str(self.root), "Parent")
        with self.assertRaises(PermissionError):
            connect_files.resolve(parent["id"], self.data.name)
        self.assertNotIn(self.data.name, [i["name"] for i in connect_files.listing(parent["id"], "")["items"]])
        (self.data / "connect").mkdir(exist_ok=True)
        with self.assertRaises(PermissionError):
            connect_files.check_share_root(str(self.data / "connect"))  # inside it
        with self.assertRaises(PermissionError):
            connect_files.check_share_root(str(self.home / "Protected"))
        with self.assertRaises(PermissionError):
            connect_files.check_share_root(os.environ.get("WINDIR", r"C:\Windows"))
        with self.assertRaises(ValueError):
            connect_files.check_share_root(r"\\server\share")
        self.assertEqual(connect_files.check_share_root(str(self.shared / "docs")), (self.shared / "docs").resolve())

    def test_windows_known_folders_by_name(self):
        from jarvis_core.tools_files import known_folder

        self.assertEqual(connect_files.check_share_root("known:downloads"), connect_files.canon(known_folder("downloads")))
        with self.assertRaises(ValueError):
            connect_files.check_share_root("known:system32")

    def test_a_share_may_hold_a_protected_folder_which_stays_out_of_reach(self):
        inner = self.home / "Docs"
        (inner / "WindowsPowerShell").mkdir(parents=True)                   # like Documents with the PS profile
        (inner / "letter.txt").write_text("hi", encoding="utf-8")
        with mock.patch.object(tools_files, "protected_dirs", return_value=[inner / "WindowsPowerShell"]):
            docs = connect_files.add_share(str(inner), "Documents")
            names = [i["name"] for i in connect_files.listing(docs["id"], "")["items"]]
            self.assertEqual(names, ["letter.txt"])                          # the profile folder isn't shown
            with self.assertRaises(PermissionError):
                connect_files.resolve(docs["id"], "WindowsPowerShell")

    def test_paths_stay_inside_the_share(self):
        for bad in ("../x", "docs/../../x", "C:/Windows", "docs/a:stream", "con", "docs/NUL.txt", "//server/x"):
            with self.assertRaises((ValueError, PermissionError), msg=bad):
                connect_files.resolve(self.sid, bad)
        self.assertEqual(connect_files.resolve(self.sid, "docs/notes.txt")[1].name, "notes.txt")

    def test_short_names_dont_sidestep_the_rules(self):
        import ctypes

        def short(path):
            buffer = ctypes.create_unicode_buffer(400)
            ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, 400)
            return buffer.value

        inside = self.shared / "ProtectedLongFolderName"
        inside.mkdir()
        with mock.patch.object(tools_files, "protected_dirs", return_value=[inside]):
            short_inside = short(inside)
            if "~" not in short_inside:
                self.skipTest("8.3 names are off on this drive")
            with self.assertRaises(PermissionError):
                connect_files.resolve(self.sid, Path(short_inside).name)     # PROTEC~1 is still the protected folder
        long_data_parent = self.data.parent
        (self.data / "connect").mkdir(exist_ok=True)
        parent = connect_files.add_share(short(long_data_parent), "Parent")  # a short spelling of Jarvis's parent
        with self.assertRaises(PermissionError):                             # ...still never reaches Jarvis's data
            connect_files.resolve(parent["id"], Path(short(self.data)).name)

    def test_a_junction_is_never_followed(self):
        junction(self.shared / "jump", self.home / "Protected")
        with self.assertRaises(PermissionError):
            connect_files.resolve(self.sid, "jump")
        names = [item["name"] for item in connect_files.listing(self.sid, "")["items"]]
        self.assertNotIn("jump", names)                              # not even listed

    def test_listing_search_and_previews(self):
        listed = connect_files.listing(self.sid, "")
        self.assertEqual([i["name"] for i in listed["items"]][:2], ["docs", "secret-outside"])  # folders first
        self.assertEqual(connect_files.search(self.sid, "", "note")["items"][0]["path"], "docs/notes.txt")
        self.assertEqual(connect_files.preview(self.sid, "docs/notes.txt")["text"], "hello notes")
        from PIL import Image

        Image.new("RGB", (900, 600), (10, 200, 30)).save(self.shared / "pic.png")
        shown = connect_files.preview(self.sid, "pic.png")
        self.assertEqual(shown["kind"], "image")
        self.assertTrue(shown["jpeg"].startswith(b"\xff\xd8"))        # re-encoded JPEG, never the original bytes


class UploadTests(Base):
    def upload(self, data, name="report.pdf", digest=None, device="dev1", conflict="rename"):
        started = connect_files.start_upload(self.sid, "docs", name, len(data),
                                             digest if digest is not None else hashlib.sha256(data).hexdigest(), device)
        offset = 0
        for i in range(0, len(data), 3):
            offset = connect_files.write_chunk(started["id"], device, offset, data[i:i + 3])
        return started["id"], connect_files.finish_upload(started["id"], device, conflict)

    def test_an_upload_arrives_whole_and_checked(self):
        _, done = self.upload(b"0123456789")
        self.assertEqual((done["name"], done["size"]), ("report.pdf", 10))
        self.assertEqual((self.shared / "docs" / "report.pdf").read_bytes(), b"0123456789")
        self.assertEqual(list(self.shared.glob("docs/.jarvis-upload-*")), [])
        _, again = self.upload(b"abc")
        self.assertEqual(again["name"], "report (1).pdf")             # no silent overwrite
        _, skipped = self.upload(b"zzz", conflict="skip")
        self.assertTrue(skipped["skipped"])

    def test_resume_offsets_limits_and_damage(self):
        started = connect_files.start_upload(self.sid, "docs", "a.bin", 6, "", "dev1")
        connect_files.write_chunk(started["id"], "dev1", 0, b"abc")
        with self.assertRaises(ValueError) as wrong:
            connect_files.write_chunk(started["id"], "dev1", 0, b"abc")  # already have 3: resume from there
        self.assertEqual(str(wrong.exception), "offset:3")
        with self.assertRaises(ValueError):
            connect_files.write_chunk(started["id"], "dev1", 3, b"abcd")  # more than declared
        with self.assertRaises(PermissionError):
            connect_files.write_chunk(started["id"], "dev2", 3, b"def")   # another device's upload
        with self.assertRaises(ValueError):
            self.upload(b"hello", name="b.bin", digest="0" * 64)          # damaged in transit
        self.assertFalse((self.shared / "docs" / "b.bin").exists())

    def test_what_is_never_uploaded(self):
        with self.assertRaises(PermissionError):
            connect_files.start_upload(self.sid, "docs", "tool.exe", 3, "", "dev1")
        with self.assertRaises(ValueError):
            connect_files.start_upload(self.sid, "docs", "a/b.txt", 3, "", "dev1")
        connect_files.update_share(self.sid, write=False)
        with self.assertRaises(PermissionError):
            connect_files.start_upload(self.sid, "docs", "x.txt", 3, "", "dev1")

    def test_a_retry_of_the_same_file_resumes(self):
        first = connect_files.start_upload(self.sid, "docs", "big.bin", 6, "", "dev1")
        connect_files.write_chunk(first["id"], "dev1", 0, b"abc")
        again = connect_files.start_upload(self.sid, "docs", "big.bin", 6, "", "dev1")
        self.assertEqual((again["id"], again["offset"], again.get("resumed")), (first["id"], 3, True))
        other = connect_files.start_upload(self.sid, "docs", "big.bin", 6, "", "dev2")   # not someone else's
        self.assertNotEqual(other["id"], first["id"])

    def test_unfinished_uploads_count_against_free_space_across_devices(self):
        """Phase 6 review #8: each upload was checked alone against the same free space, so several started one after another
        could promise more than the drive has."""
        gib = 1024 ** 3
        usage = mock.Mock(free=10 * gib + 300 * 1024 * 1024)  # room for one 10 GiB upload plus the 200 MiB reserve, not two
        with mock.patch.object(connect_files.shutil, "disk_usage", return_value=usage):
            first = connect_files.start_upload(self.sid, "docs", "one.bin", 10 * gib, "", "dev1")
            with self.assertRaises(OSError) as refused:  # another device, same drive: the first one's bytes are promised
                connect_files.start_upload(self.sid, "docs", "two.bin", 10 * gib, "", "dev2")
            self.assertIn("free space", str(refused.exception))
            small = connect_files.start_upload(self.sid, "docs", "small.bin", 50 * 1024 * 1024, "", "dev2")  # still fits
            connect_files.cancel_upload(first["id"], "dev1")
            connect_files.cancel_upload(small["id"], "dev2")
            again = connect_files.start_upload(self.sid, "docs", "two.bin", 10 * gib, "", "dev2")  # promised bytes released
            self.assertTrue(again["id"])

    def test_staging_stays_out_of_synced_folders(self):
        started = connect_files.start_upload(self.sid, "docs", "s.bin", 3, "", "dev1")
        meta = connect_files._load_meta(started["id"])  # noqa: SLF001
        self.assertTrue(Path(meta["part"]).is_relative_to(connect_files.UPLOADS))  # same drive: Jarvis's folder

    def test_read_only_takes_effect_for_uploads_in_flight(self):
        started = connect_files.start_upload(self.sid, "docs", "r.bin", 6, "", "dev1")
        connect_files.write_chunk(started["id"], "dev1", 0, b"abc")
        connect_files.update_share(self.sid, write=False)
        with self.assertRaises(PermissionError):
            connect_files.write_chunk(started["id"], "dev1", 3, b"def")
        with self.assertRaises(PermissionError):
            connect_files.finish_upload(started["id"], "dev1")

    def test_dot_folders_and_dot_files_are_never_written(self):
        (self.shared / ".git" / "hooks").mkdir(parents=True)
        for call in (lambda: connect_files.start_upload(self.sid, ".git/hooks", "pre-commit.txt", 3, "", "dev1"),
                     lambda: connect_files.start_upload(self.sid, "docs", ".bashrc", 3, "", "dev1"),
                     lambda: connect_files.make_folder(self.sid, ".git", "x"),
                     lambda: connect_files.rename(self.sid, "docs/notes.txt", ".notes")):
            with self.assertRaises((PermissionError, ValueError)):
                call()

    def test_at_most_three_unfinished_per_device(self):
        for i in range(3):
            connect_files.start_upload(self.sid, "docs", f"{i}.txt", 3, "", "dev1")
        with self.assertRaises(OSError):
            connect_files.start_upload(self.sid, "docs", "4.txt", 3, "", "dev1")
        connect_files.start_upload(self.sid, "docs", "other.txt", 3, "", "dev2")  # someone else still can


class ChangeTests(Base):
    def test_folders_renames_and_recycle_bin(self):
        connect_files.make_folder(self.sid, "", "New")
        self.assertTrue((self.shared / "New").is_dir())
        connect_files.rename(self.sid, "docs/notes.txt", "notes2.txt")
        with self.assertRaises(PermissionError):
            connect_files.rename(self.sid, "docs/notes2.txt", "notes2.ps1")  # never into a script
        # The real Recycle Bin move was checked once from a windowless process (it lands there, restorable); here it
        # is simulated so test runs don't fill the owner's Recycle Bin.
        with mock.patch.object(connect_files, "_recycle", side_effect=lambda path: Path(path).unlink()) as recycle:
            connect_files.delete(self.sid, "docs/notes2.txt")
        recycle.assert_called_once()
        self.assertFalse((self.shared / "docs" / "notes2.txt").exists())
        with self.assertRaises(PermissionError):
            connect_files.delete(self.sid, "")                               # not the share itself


class RouteTests(Base):
    def setUp(self):
        super().setUp()
        from starlette.testclient import TestClient

        import voice_call_server as server

        for patch in (mock.patch.object(app_devices, "FILE", self.root / "app-devices.json"),
                      mock.patch.object(server, "_sessions", server._SessionStore(self.root / "web-sessions.json")),
                      mock.patch.object(server, "pc_locked", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)
        self.server = server
        self.key = app_devices.register("Pixel")
        self.device_id = app_devices.devices()[0]["id"]
        self.phone = TestClient(server.build_app(), base_url="https://jarvis-pc.example.ts.net")
        self.headers = {"X-Jarvis-Device": self.key}

    def grant(self, *grants):
        app_devices.update(self.device_id, grants=list(grants))

    def test_a_pin_browser_session_gets_no_files_and_no_privacy(self):
        self.server._sessions.add("pin-session", time.time() + 600)       # signed in with the PIN, no device
        browser = self.phone
        browser.cookies.set("jarvis_call", "pin-session")
        for path in ("/api/v1/connect/files", "/api/v1/connect/privacy"):
            reply = browser.get(path)
            self.assertEqual(reply.status_code, 403, path)
            self.assertIn("paired Iris app", reply.json()["error"])
        self.assertEqual(browser.post("/api/v1/connect/privacy", json={"on": True, "confirmed": True}).status_code, 403)

    def test_reading_follows_the_grant(self):
        self.assertEqual(self.phone.get("/api/v1/connect/files", headers=self.headers).status_code, 403)
        self.grant("files.read")
        home = self.phone.get("/api/v1/connect/files", headers=self.headers).json()
        self.assertEqual(home["shares"][0]["name"], "Shared")
        self.assertNotIn("path", home["shares"][0])                        # the PC's paths stay private
        listed = self.phone.get(f"/api/v1/connect/files/list?share={self.sid}&path=docs", headers=self.headers)
        self.assertEqual(listed.json()["items"][0]["name"], "notes.txt")

    def test_downloads_are_attachments_and_resumable(self):
        self.grant("files.read")
        url = f"/api/v1/connect/files/download?share={self.sid}&path=docs/notes.txt"
        whole = self.phone.get(url, headers=self.headers)
        self.assertEqual(whole.content, b"hello notes")
        self.assertEqual(whole.headers["content-type"], "application/octet-stream")
        self.assertIn("attachment", whole.headers["content-disposition"])
        self.assertEqual(whole.headers["x-content-type-options"], "nosniff")
        part = self.phone.get(url, headers={**self.headers, "Range": "bytes=6-"})
        self.assertEqual((part.status_code, part.content), (206, b"notes"))

    def test_no_download_while_paused(self):
        self.grant("files.read")
        state.pause()
        self.addCleanup(state.resume)
        reply = self.phone.get(f"/api/v1/connect/files/download?share={self.sid}&path=docs/notes.txt", headers=self.headers)
        self.assertEqual(reply.status_code, 409)

    def test_a_download_stops_when_the_grant_goes(self):
        self.grant("files.read")
        (self.shared / "big.bin").write_bytes(os.urandom(2 * 1024 * 1024))
        with mock.patch.object(app_devices, "allowed", side_effect=[True] + [False] * 50):
            reply = self.phone.get(f"/api/v1/connect/files/download?share={self.sid}&path=big.bin", headers=self.headers)
        self.assertLess(len(reply.content), 2 * 1024 * 1024)
        self.assertIn("stopped", connect_files.history()[0]["outcome"])

    def test_writing_needs_its_grant_and_delete_is_confirmed(self):
        self.grant("files.read")
        refused = self.phone.post("/api/v1/connect/files/change", json={"op": "mkdir", "share": self.sid, "name": "x"},
                                  headers=self.headers)
        self.assertEqual(refused.status_code, 403)
        self.grant("files.read", "files.write")
        made = self.phone.post("/api/v1/connect/files/change", json={"op": "mkdir", "share": self.sid, "name": "x"},
                               headers=self.headers)
        self.assertEqual(made.status_code, 200, made.text)
        unconfirmed = self.phone.post("/api/v1/connect/files/change",
                                      json={"op": "delete", "share": self.sid, "path": "x"}, headers=self.headers)
        self.assertGreaterEqual(unconfirmed.status_code, 400)
        self.assertTrue((self.shared / "x").exists())

    def test_an_upload_over_http(self):
        self.grant("files.read", "files.write")
        data = b"phone photo bytes"
        started = self.phone.post("/api/v1/connect/files/upload", headers=self.headers, json={
            "share": self.sid, "dir": "", "name": "photo.jpg", "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest()}).json()
        chunk = self.phone.post(f"/api/v1/connect/files/upload/{started['id']}/chunk?offset=0", content=data[:5],
                                headers={**self.headers, "Content-Type": "application/octet-stream"})
        self.assertEqual(chunk.json()["offset"], 5)
        wrong = self.phone.post(f"/api/v1/connect/files/upload/{started['id']}/chunk?offset=0", content=data[:5],
                                headers={**self.headers, "Content-Type": "application/octet-stream"})
        self.assertEqual((wrong.status_code, wrong.json()["offset"]), (409, 5))   # tells where to resume
        self.phone.post(f"/api/v1/connect/files/upload/{started['id']}/chunk?offset=5", content=data[5:],
                        headers={**self.headers, "Content-Type": "application/octet-stream"})
        done = self.phone.post(f"/api/v1/connect/files/upload/{started['id']}/finish", json={}, headers=self.headers)
        self.assertEqual(done.json()["name"], "photo.jpg")
        self.assertEqual((self.shared / "photo.jpg").read_bytes(), data)

    def test_what_sending_a_file_from_the_phone_needs(self):
        """The phone's "Send file to PC" lists shares (files.read) then uploads (files.write): a device with only
        files.write can upload when it knows a share id but cannot list shares, so the app gates the action on both."""
        self.grant("files.write")
        self.assertEqual(self.phone.get("/api/v1/connect/files", headers=self.headers).status_code, 403)
        started = self.phone.post("/api/v1/connect/files/upload", headers=self.headers, json={
            "share": self.sid, "dir": "", "name": "w.txt", "size": 1, "sha256": ""})
        self.assertEqual(started.status_code, 200, started.text)
        self.grant("files.read")
        self.assertEqual(self.phone.get("/api/v1/connect/files", headers=self.headers).status_code, 200)
        self.assertEqual(self.phone.post("/api/v1/connect/files/upload", headers=self.headers, json={
            "share": self.sid, "dir": "", "name": "r.txt", "size": 1, "sha256": ""}).status_code, 403)

    def test_only_the_pc_shares_folders(self):
        self.grant("files.read", "files.write")
        refused = self.phone.post("/api/v1/connect/files/shares", json={"op": "add", "path": str(self.home)},
                                  headers=self.headers)
        self.assertIn(refused.status_code, (401, 403))
        self.assertEqual(self.phone.get("/api/v1/connect/files/shares", headers=self.headers).status_code, 403)


if __name__ == "__main__":
    unittest.main()
