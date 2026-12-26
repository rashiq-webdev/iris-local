"""Website release data comes only from a published GitHub Release (milestone E). No network: the API reply is canned
and the download is a stub."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import release_metadata as rm  # noqa: E402

REPO = "example/jarvis"
SHA = "a" * 64


def release(**changes):
    base = {
        "tag_name": "v2.0.0-beta.1", "draft": False, "published_at": "2026-12-01T10:00:00Z",
        "html_url": f"https://github.com/{REPO}/releases/tag/v2.0.0-beta.1",
        "assets": [
            {"name": "Jarvis_2.0.0_x64-setup.exe", "size": 2_700_000, "digest": f"sha256:{SHA}",
             "browser_download_url": f"https://github.com/{REPO}/releases/download/v2.0.0-beta.1/Jarvis_2.0.0_x64-setup.exe"},
            {"name": "jarvis-2.0.0.apk", "size": 59_000_000, "digest": f"sha256:{'b' * 64}",
             "browser_download_url": f"https://github.com/{REPO}/releases/download/v2.0.0-beta.1/jarvis-2.0.0.apk"},
            {"name": "SHA256SUMS.txt", "size": 200, "digest": f"sha256:{'c' * 64}",
             "browser_download_url": f"https://github.com/{REPO}/releases/download/v2.0.0-beta.1/SHA256SUMS.txt"},
        ],
    }
    return {**base, **changes}


class ReleaseMetadataTests(unittest.TestCase):
    def test_linux_tarball_is_listed_but_other_tarballs_are_not(self):
        name = "iris-2.0.0-linux.tar.gz"
        extra = [{"name": name, "size": 12_000_000, "digest": f"sha256:{'d' * 64}",
                  "browser_download_url": f"https://github.com/{REPO}/releases/download/v2.0.0-beta.1/{name}"},
                 {"name": "source.tar.gz", "size": 5, "digest": f"sha256:{'e' * 64}",
                  "browser_download_url": f"https://github.com/{REPO}/releases/download/v2.0.0-beta.1/source.tar.gz"}]
        base = release()
        item = rm.entry(release(assets=base["assets"] + extra), REPO, "beta", fetch=lambda url: self.fail("no download"))
        linux = [a for a in item["assets"] if a["platform"] == "linux"]
        self.assertEqual([(a["name"], a["kind"], a["sha256"]) for a in linux], [(name, "tar.gz", "d" * 64)])
        self.assertNotIn("source.tar.gz", [a["name"] for a in item["assets"]])

    def test_only_attached_installers_with_githubs_checksums(self):
        item = rm.entry(release(), REPO, "beta", fetch=lambda url: self.fail("no download needed"))
        self.assertEqual((item["version"], item["date"], item["channel"]), ("2.0.0-beta.1", "2026-12-01", "beta"))
        self.assertEqual([(a["platform"], a["kind"]) for a in item["assets"]], [("windows", "EXE installer"), ("android", "APK")])
        self.assertEqual(item["assets"][0]["sha256"], SHA)
        self.assertNotIn("SHA256SUMS.txt", [a["name"] for a in item["assets"]])

    def test_the_releases_own_checksum_file_is_linked_and_only_for_files_it_lists(self):
        item = rm.entry(release(), REPO, "beta")
        text = f"{SHA}  Jarvis_2.0.0_x64-setup.exe\n{'e' * 64} *something-else.aab\n"
        done = rm.add_checksums(item, release(), REPO, fetch=lambda url: text)
        self.assertEqual(done["checksums_url"], f"https://github.com/{REPO}/releases/download/v2.0.0-beta.1/SHA256SUMS.txt")
        self.assertEqual([a["in_checksums_file"] for a in done["assets"]], [True, False])

    def test_a_checksum_file_that_disagrees_with_github_is_refused(self):
        with self.assertRaises(SystemExit):
            rm.add_checksums(rm.entry(release(), REPO, "beta"), release(), REPO,
                             fetch=lambda url: f"{'0' * 64}  Jarvis_2.0.0_x64-setup.exe\n")

    def test_no_checksum_file_means_no_link(self):
        bare = release(assets=release()["assets"][:2])
        item = rm.add_checksums(rm.entry(bare, REPO, "beta"), bare, REPO, fetch=lambda url: self.fail("nothing to read"))
        self.assertNotIn("checksums_url", item)

    def test_drafts_and_foreign_urls_are_refused(self):
        with self.assertRaises(SystemExit):
            rm.entry(release(draft=True), REPO, "beta")
        foreign = release()
        foreign["assets"][0]["browser_download_url"] = "https://evil.example/Jarvis_2.0.0_x64-setup.exe"
        with self.assertRaises(SystemExit):
            rm.entry(foreign, REPO, "beta", fetch=lambda url: SHA)

    def test_download_is_checked_against_githubs_digest(self):
        self.assertEqual(rm.entry(release(), REPO, "beta", download=True,
                                  fetch=lambda url: SHA if url.endswith(".exe") else "b" * 64)["assets"][0]["sha256"], SHA)
        with self.assertRaises(SystemExit):
            rm.entry(release(), REPO, "beta", download=True, fetch=lambda url: "0" * 64)

    def test_no_digest_means_the_file_is_hashed(self):
        plain = release()
        for asset in plain["assets"]:
            asset.pop("digest")
        item = rm.entry(plain, REPO, "beta", fetch=lambda url: "d" * 64)
        self.assertTrue(all(a["sha256"] == "d" * 64 for a in item["assets"]))

    def test_newest_first_and_same_version_replaced(self):
        old = {"_comment": "x", "releases": [{"version": "2.0.0-beta.1", "assets": []}, {"version": "1.9.0"}]}
        merged = rm.merge(old, {"version": "2.0.0-beta.1", "assets": [1]})
        self.assertEqual([r["version"] for r in merged["releases"]], ["2.0.0-beta.1", "1.9.0"])
        self.assertEqual(merged["releases"][0]["assets"], [1])
        self.assertEqual(merged["_comment"], "x")

    def test_older_release_added_later_sorts_by_date(self):
        newest = {"version": "2.0", "date": "2026-12-01"}
        older = {"version": "1.9", "date": "2026-11-01"}
        undated = {"version": "1.8"}
        self.assertEqual(rm.merge({"releases": [undated, newest]}, older)["releases"], [newest, older, undated])

    def test_tag_is_encoded_as_a_path_segment(self):
        with patch.object(rm.subprocess, "run") as run:
            run.return_value.stdout = "{}"
            self.assertEqual(rm.gh_release(REPO, "v1#x"), {})
        self.assertEqual(run.call_args.args[0], ["gh", "api", f"repos/{REPO}/releases/tags/v1%23x"])

    def test_no_installer_attached_is_refused(self):
        with self.assertRaises(SystemExit):
            rm.entry(release(assets=[]), REPO, "beta")
