import json
import unittest
from pathlib import Path

from scripts.check_site_claims import check


ROOT = Path(__file__).resolve().parents[1]


class SiteClaimsTests(unittest.TestCase):
    def test_real_files_pass(self):
        features = (ROOT / "website/app/features.ts").read_text(encoding="utf-8")
        status = (ROOT / "docs/product/IMPLEMENTATION_STATUS.md").read_text(encoding="utf-8")
        self.assertEqual(check(features, status), [])

    def test_verified_requires_hardware_verification_for_every_row(self):
        features = self.feature("verified", ["First", "Second"])
        status = "| First | Hardware verified | |\n| Second | Integration tested | Hardware verified elsewhere |"
        (problem,) = check(features, status)
        self.assertIn("Second", problem)
        self.assertIn("Integration tested", problem)

    def test_verified_missing_row_fails(self):
        (problem,) = check(self.feature("verified", ["Missing"]), "| Other | Hardware verified | |")
        self.assertIn("status row 'Missing' is missing", problem)

    def test_verified_empty_evidence_fails(self):
        (problem,) = check(self.feature("verified", []), "| Other | Hardware verified | |")
        self.assertIn("has no evidence", problem)

    def test_experimental_planned_row_fails(self):
        (problem,) = check(self.feature("experimental", ["Later"]), "| Later | Planned | |")
        self.assertIn("only Planned", problem)

    @staticmethod
    def feature(state: str, evidence: list[str]) -> str:
        return f'''export const FEATURES: Feature[] = [
  {{ area: "Connect", state: "{state}", title: "Example", text: "Example text", evidence: {json.dumps(evidence)} }},
];'''
