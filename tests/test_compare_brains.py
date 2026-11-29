"""Offline tests for comparison of saved brain evaluation reports."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import compare_brains  # noqa: E402


def make_report(model, first, decode, correct=(1, 2)):
    cases = []
    for index, (first_token, rate) in enumerate(zip(first, decode)):
        kind = "tool" if index < 2 else "reasoning"
        cases.append({
            "prompt": f"Case {index}",
            "kind": kind,
            "expected": f"Expected {index}",
            "expected_arguments": {} if kind == "tool" else None,
            "passed": index % 2 < correct[index // 2],
            "first_token_s": first_token,
            "decode_tokens_s": rate,
        })
    return {
        "model": model, "engine": "ollama", "max_tokens": 256,
        "summary": {
            "tool": {"correct": correct[0], "total": 2},
            "reasoning": {"correct": correct[1], "total": 2},
        },
        "cases": cases,
    }


class CompareBrainsTests(unittest.TestCase):
    def setUp(self):
        self.baseline = make_report("baseline", (2, 4, None, 6), (10, 20, None, 30))
        self.candidate = make_report("candidate", (1, 2, None, 3), (20, 40, None, 60))

    def test_medians_and_speed_directions(self):
        table = compare_brains.format_comparison([self.baseline, self.candidate])
        self.assertIn("| baseline (ollama) | 1/2 | 2/2 | 4.00 (3/4) | 20.00 (3/4) | Baseline |", table)
        self.assertIn("| candidate (ollama) | 1/2 | 2/2 | 2.00 (3/4) | 40.00 (3/4) |", table)
        self.assertIn("same tool-call accuracy, same answer accuracy, faster first token (0.5x baseline), "
                      "faster decode (2x baseline)", table)

    def test_accuracy_tradeoff_and_slower_response(self):
        candidate = make_report("tradeoff", (4, 8, None, 12), (10, 20, None, 30), correct=(2, 1))
        table = compare_brains.format_comparison([self.baseline, candidate])
        self.assertIn("higher tool-call accuracy, lower answer accuracy", table)
        self.assertIn("slower first token (2x baseline), same decode", table)

    def test_missing_timings_and_different_case_coverage(self):
        self.candidate["cases"][0]["first_token_s"] = None
        self.candidate["cases"][2]["first_token_s"] = 2
        for case in self.candidate["cases"]:
            case.pop("decode_tokens_s")
        table = compare_brains.format_comparison([self.baseline, self.candidate])
        self.assertIn("2.00 (3/4) | — (0/4)", table)
        self.assertIn("first token comparison unavailable, decode comparison unavailable", table)

    def test_mismatched_token_cap_and_case_fixture(self):
        self.candidate["max_tokens"] = 128
        self.assertIn("Different token cap or cases", compare_brains.format_comparison([self.baseline, self.candidate]))
        self.candidate["max_tokens"] = 256
        self.candidate["cases"][0]["expected"] = "Different"
        self.assertIn("Different token cap or cases", compare_brains.format_comparison([self.baseline, self.candidate]))

    def test_cli_reads_three_reports_in_argument_order(self):
        output = StringIO()
        with tempfile.TemporaryDirectory() as directory:
            paths = []
            for report in (self.baseline, self.candidate, {**self.candidate, "model": "third"}):
                path = Path(directory) / f"{report['model']}.json"
                path.write_text(json.dumps(report), encoding="utf-8")
                paths.append(str(path))
            with redirect_stdout(output):
                self.assertEqual(compare_brains.main(paths), 0)
        self.assertEqual([line.split("|")[1].strip() for line in output.getvalue().splitlines()[2:]],
                         ["baseline (ollama)", "candidate (ollama)", "third (ollama)"])


if __name__ == "__main__":
    unittest.main()
