"""Compare saved eval_brains.py JSON reports against the first report."""
import argparse
import json
import math
from pathlib import Path
from statistics import median


def case_signature(cases):
    return [
        (case["kind"], case["prompt"], case["expected"], case["expected_arguments"])
        for case in cases
    ]


def available_timings(cases, key):
    values = {}
    for index, case in enumerate(cases):
        value = case.get(key)
        if type(value) in (int, float) and math.isfinite(value) and value >= 0:
            values[index] = value
    return values


def format_median(values, total):
    if not values:
        return f"— (0/{total})"
    return f"{median(values.values()):.2f} ({len(values)}/{total})"


def accuracy_verdict(baseline, candidate, label):
    if not baseline["total"] or not candidate["total"]:
        return f"{label} accuracy unavailable"
    candidate_score = candidate["correct"] * baseline["total"]
    baseline_score = baseline["correct"] * candidate["total"]
    if candidate_score == baseline_score:
        return f"same {label} accuracy"
    direction = "higher" if candidate_score > baseline_score else "lower"
    return f"{direction} {label} accuracy"


def timing_verdict(baseline, candidate, label, *, lower_is_better):
    if not baseline or baseline.keys() != candidate.keys():
        return f"{label} comparison unavailable"
    baseline_median = median(baseline.values())
    candidate_median = median(candidate.values())
    if candidate_median == baseline_median:
        return f"same {label}"
    improved = candidate_median < baseline_median if lower_is_better else candidate_median > baseline_median
    direction = "faster" if improved else "slower"
    result = f"{direction} {label}"
    if baseline_median:
        ratio = f"{candidate_median / baseline_median:.3g}"
        if ratio != "1":
            result += f" ({ratio}x baseline)"
    return result


def format_comparison(reports):
    if len(reports) < 2:
        raise ValueError("Provide at least two reports.")
    baseline = reports[0]
    baseline_signature = case_signature(baseline["cases"])
    baseline_first = available_timings(baseline["cases"], "first_token_s")
    baseline_decode = available_timings(baseline["cases"], "decode_tokens_s")
    lines = [
        "| Brain | Tool-call accuracy | Answer correctness | Median first token (s) | Median decode (tokens/s) | Verdict |",
        "| --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for index, report in enumerate(reports):
        cases = report["cases"]
        first = available_timings(cases, "first_token_s")
        decode = available_timings(cases, "decode_tokens_s")
        tool = report["summary"]["tool"]
        reasoning = report["summary"]["reasoning"]
        if index == 0:
            verdict = "Baseline"
        elif report["max_tokens"] != baseline["max_tokens"] or case_signature(cases) != baseline_signature:
            verdict = "Different token cap or cases"
        else:
            verdict = ", ".join((
                accuracy_verdict(baseline["summary"]["tool"], tool, "tool-call"),
                accuracy_verdict(baseline["summary"]["reasoning"], reasoning, "answer"),
                timing_verdict(baseline_first, first, "first token", lower_is_better=True),
                timing_verdict(baseline_decode, decode, "decode", lower_is_better=False),
            ))
        brain = f"{report['model']} ({report['engine']})"
        brain = brain.replace("\\", "\\\\").replace("|", r"\|")
        brain = " ".join(brain.splitlines())
        cells = (
            brain, f"{tool['correct']}/{tool['total']}",
            f"{reasoning['correct']}/{reasoning['total']}",
            format_median(first, len(cases)), format_median(decode, len(cases)), verdict,
        )
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports", nargs="+", type=Path, help="Paths to saved report.json files")
    args = parser.parse_args(argv)
    if len(args.reports) < 2:
        parser.error("Provide at least two reports.")
    reports = []
    for path in args.reports:
        try:
            reports.append(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as error:
            parser.exit(1, f"Could not read {path}: {error}\n")
    try:
        output = format_comparison(reports)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError) as error:
        parser.exit(1, f"Invalid evaluation report: {error}\n")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
