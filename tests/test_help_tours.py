"""Guided tours (validated data, fixed anchor registry), the quick check and the support report, in the service and over HTTP."""
import copy
import json
import re
import unittest
from pathlib import Path
from unittest import mock

from jarvis_core import help_diagnostics, help_kb, help_registry, help_service, help_tours, permissions, state
from tests.test_models_recommendation import SignedIn

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "desktop" / "src"
BASE = "/api/v1/help"


def tours_file():
    return json.loads((ROOT / "help" / "kb" / "tours.json").read_text(encoding="utf-8"))


class TourData(unittest.TestCase):
    def test_the_shipped_tours_load_with_the_kb(self):
        kb = help_kb.load_kb()
        self.assertEqual(set(kb.tours), {"dashboard", "first-conversation", "phone-pairing", "privacy-mode"})
        for tour in kb.tours.values():
            self.assertFalse(tour.tamil_reviewed, "Tamil tour text has not been reviewed by a native speaker")
            self.assertTrue(tour.has_tamil)

    def test_tamil_view_carries_the_not_reviewed_notice_and_english_view_none(self):
        kb = help_kb.load_kb()
        self.assertEqual(kb.tours["dashboard"].render("ta")["notice"], "tamil_not_reviewed")
        self.assertNotIn("notice", kb.tours["dashboard"].render("en"))

    def test_every_anchor_is_registered_and_on_the_steps_screen(self):
        for tour in help_kb.load_kb().tours.values():
            for step in tour.steps:
                if step["anchor"]:
                    self.assertIn(step["anchor"], help_registry.TOUR_ANCHORS)
                    self.assertIn(help_registry.TOUR_ANCHORS[step["anchor"]], (None, step["screen"]))

    def test_the_python_registry_matches_the_app_registry_and_the_data_tour_attributes(self):
        ts = (SRC / "tourAnchors.ts").read_text(encoding="utf-8")
        listed = re.findall(r'"([a-z-]+)"', ts[ts.index("TOUR_ANCHORS = ["):ts.index("] as const")])
        self.assertEqual(sorted(listed), sorted(help_registry.TOUR_ANCHORS))
        used = set()
        for path in list(SRC.glob("*.tsx")) + list(SRC.glob("views/*.tsx")) + list(SRC.glob("ui/*.tsx")):
            if ".test." in path.name:
                continue
            used.update(re.findall(r'data-tour="([a-z-]+)"', path.read_text(encoding="utf-8")))
        used.update(f"nav-{section}" for section in help_registry.DESKTOP_SECTIONS)  # the sidebar sets nav-<id> for every section
        for anchor in help_registry.TOUR_ANCHORS:
            self.assertIn(anchor, used, f"{anchor} has no data-tour attribute in the app")

    def test_tabs_named_by_tours_exist_in_the_views(self):
        for tour in help_kb.load_kb().tours.values():
            for step in tour.steps:
                if step["tab"]:
                    self.assertIn(step["tab"], help_registry.TABS_BY_SCREEN[step["screen"]])

    def test_the_loader_refuses_bad_tours(self):
        def bad(change):
            data = copy.deepcopy(tours_file())
            change(data["tours"][0])
            with self.assertRaises(help_kb.KBError, msg=change.__doc__):
                help_tours.build_tours(data, {"gs.first-steps", "con.pair-phone", "rd.privacy-mode"})

        bad(lambda t: t["steps"][0].update(anchor="not-registered"))
        bad(lambda t: t["steps"][0].update(anchor="chat-input"))  # a real anchor, but on another screen
        bad(lambda t: t["steps"][0].update(anchor="div > a[href^=javascript]"))
        bad(lambda t: t["steps"][0].update(screen="nowhere"))
        bad(lambda t: t["steps"][0].update(tab="made-up"))
        bad(lambda t: t["steps"][0].update(selector="#x"))  # unknown key
        bad(lambda t: t["steps"][0]["body"].update(en="Open https://example.com now"))
        bad(lambda t: t["steps"][0]["body"].update(en="Hi {nope}"))
        bad(lambda t: t.update(article_id="no.such"))
        bad(lambda t: t.update(steps=[]))
        bad(lambda t: t.pop("tamil_reviewed"))
        bad(lambda t: t.update(id="Bad Id"))

    def test_the_tours_file_ships_with_the_payload_and_the_export(self):
        import sys
        sys.path.insert(0, str(ROOT / "scripts"))
        import export_public_repo
        import fnmatch
        import stage_payload
        self.assertIn("help/kb/tours.json", stage_payload.selected(["help/kb/tours.json"]))
        self.assertFalse(any(fnmatch.fnmatchcase("help/kb/tours.json", pattern) for pattern in export_public_repo.PRIVATE))

    def test_the_tours_file_is_not_read_as_an_article_file(self):
        self.assertEqual(len(help_kb.load_kb()), 68)


class QuickCheckAndReport(SignedIn):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(state, "paused", return_value=False))
        sources = {"version": lambda: {"app_version": "2.0.0"}, "inventory": lambda: {"free_memory_gb": 8, "installed_model_count": 0,
                                                                                         "token": "sk-SECRET-VALUE-1234567890"}}
        self.enterContext(mock.patch.object(help_diagnostics, "DEFAULT_SOURCES", sources))
        self.enterContext(mock.patch.object(help_service, "_default_errors", return_value=[
            {"code": "MODEL_DOWNLOAD_FAILED", "when": "2026-12-01"}, {"code": "C:" + chr(92) + "Users" + chr(92) + "bob", "when": "x"},
            {"code": "ok lower", "when": "2026-12-02"}, "not a dict"]))

    def post(self, path, **body):
        return self.desk.post(BASE + path, headers=self.auth, json=body)

    def test_tour_routes_need_sign_in_and_show_the_not_reviewed_notice(self):
        self.assertEqual(self.desk.get(BASE + "/tours").status_code, 401)
        self.assertEqual(self.desk.get(BASE + "/tour/dashboard").status_code, 401)
        listed = self.desk.get(BASE + "/tours?lang=ta", headers=self.auth).json()["tours"]
        self.assertEqual({t["id"] for t in listed}, {"dashboard", "first-conversation", "phone-pairing", "privacy-mode"})
        self.assertTrue(all(t["notice"] == "tamil_not_reviewed" and not t["tamil_reviewed"] for t in listed))
        one = self.desk.get(BASE + "/tour/phone-pairing", headers=self.auth).json()
        self.assertEqual(one["steps"][1]["anchor"], "devices-pair")
        self.assertEqual(self.desk.get(BASE + "/tour/nope", headers=self.auth).status_code, 404)

    def test_quick_check_reports_problems_from_the_previewed_snapshot_only(self):
        found = self.post("/troubleshoot/quick", snapshot={"installed_model_count": 0, "path": "C:" + chr(92) + "x"}).json()
        self.assertIn("no_model_installed", [f["flow_id"] for f in found["findings"]])
        self.assertEqual(found["checked"], len(help_service.help_troubleshoot.FLOWS))
        empty = self.post("/troubleshoot/quick", snapshot={"installed_model_count": 3, "model_status": "ready"}).json()
        self.assertNotIn("no_model_installed", [f["flow_id"] for f in empty["findings"]])
        self.assertIn(BASE + "/troubleshoot/quick", permissions.ROUTES)

    def test_support_report_needs_a_confirmation_from_this_pc(self):
        self.assertGreaterEqual(self.post("/support-report", action="preview").status_code, 400)  # no click, no read
        self.assertIn(self.desk.post(BASE + "/support-report", json={"action": "preview", "confirmed": True}).status_code, (401, 403))
        self.assertEqual(permissions.ROUTES[BASE + "/support-report"], "help.support_report")
        self.assertEqual(self.post("/support-report", action="explode", confirmed=True).status_code, 400)

    def test_the_preview_has_only_allowed_fields_and_sanitised_codes(self):
        report = self.post("/support-report", action="preview", confirmed=True).json()
        text = report["text"]
        self.assertIn("app_version: 2.0.0", text)
        self.assertIn("free_memory_gb: 8", text)
        self.assertIn("2026-12-01  MODEL_DOWNLOAD_FAILED", text)
        for forbidden in ("SECRET", "token:", "sk-", "bob", "C:", "not a dict", "ok lower", "last_error"):
            self.assertNotIn(forbidden, text)
        self.assertEqual([c["code"] for c in report["error_codes"]], ["MODEL_DOWNLOAD_FAILED"])
        self.assertIn("Nothing was sent anywhere", text)

    def test_save_writes_exactly_the_previewed_report_locally_and_never_sends(self):
        shown = self.post("/support-report", action="preview", confirmed=True).json()
        saved = self.post("/support-report", action="save", digest=shown["digest"], confirmed=True)
        self.assertEqual(saved.status_code, 200, saved.text)
        written = (state.ROOT / "support_reports" / saved.json()["file"]).read_text(encoding="utf-8")
        self.assertTrue(written.endswith(shown["text"]))
        self.assertTrue(written.startswith("Generated: "))

    def test_save_writes_the_previewed_text_even_when_a_live_value_moved(self):
        values = {"free": 8.0}
        sources = {"version": lambda: {"app_version": "2.0.0"}, "inventory": lambda: {"free_memory_gb": values["free"]}}
        self.enterContext(mock.patch.object(help_diagnostics, "DEFAULT_SOURCES", sources))
        shown = self.post("/support-report", action="preview", confirmed=True).json()
        values["free"] = 7.43  # free memory changed while the user was reading
        saved = self.post("/support-report", action="save", digest=shown["digest"], confirmed=True)
        self.assertEqual(saved.status_code, 200, saved.text)
        written = (state.ROOT / "support_reports" / saved.json()["file"]).read_text(encoding="utf-8")
        self.assertTrue(written.endswith(shown["text"]))
        self.assertIn("free_memory_gb: 8.0", written)
        self.assertNotIn("7.43", written)

    def test_save_is_refused_without_a_matching_preview(self):
        self.assertEqual(self.post("/support-report", action="save", confirmed=True).status_code, 409)
        self.assertEqual(self.post("/support-report", action="save", digest="stale", confirmed=True).status_code, 409)
        self.assertFalse((state.ROOT / "support_reports").exists())

    def test_old_report_files_are_trimmed(self):
        folder = state.ROOT / "support_reports"
        folder.mkdir(parents=True)
        for i in range(25):
            (folder / f"iris-support-report-2020010{i // 10}-0000{i % 10}0.txt").write_text("x", encoding="utf-8")
        shown = self.post("/support-report", action="preview", confirmed=True).json()
        self.post("/support-report", action="save", digest=shown["digest"], confirmed=True)
        self.assertLessEqual(len(list(folder.glob("iris-support-report-*.txt"))), help_service.MAX_REPORT_FILES)


if __name__ == "__main__":
    unittest.main()
