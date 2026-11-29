"""Check website feature states against the public implementation status."""

import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
FEATURES = re.compile(r"\bconst FEATURES\s*(?::\s*Feature\[\])?\s*=\s*\[(.*?)^\s*\];", re.M | re.S)
ENTRY = re.compile(
    r'\{\s*area:\s*"(?:\\.|[^"\\])*"\s*,\s*'
    r'state:\s*"(verified|experimental|coming)"\s*,\s*'
    r'title:\s*("(?:\\.|[^"\\])*")\s*,\s*'
    r'text:\s*"(?:\\.|[^"\\])*"\s*,\s*'
    r'evidence:\s*(\[(?:\s|,|"(?:\\.|[^"\\])*")*\])\s*,?\s*\}\s*,?'
)


def _parse_features(features_text: str) -> list[tuple[str, str, list[str]]]:
    array = FEATURES.search(features_text)
    if array is None:
        raise ValueError("Could not find the FEATURES array")
    remaining = array[1].strip()
    features = []
    while remaining:
        entry = ENTRY.match(remaining)
        if entry is None:
            raise ValueError(f"Could not parse a FEATURES entry near {remaining[:100]!r}")
        state, title_literal, evidence_literal = entry.groups()
        try:
            title = json.loads(title_literal)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid feature title {title_literal}") from exc
        try:
            evidence = json.loads(evidence_literal)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{title}: invalid evidence array") from exc
        features.append((title, state, evidence))
        remaining = remaining[entry.end():].strip()
    return features


def _evaluate(features_text: str, status_text: str) -> tuple[list[str], int]:
    try:
        features = _parse_features(features_text)
    except ValueError as exc:
        return [str(exc)], 0
    statuses = {}
    for line in status_text.splitlines():
        cells = re.match(r"^\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|", line)
        if cells:
            statuses[cells[1]] = cells[2]
    problems = []
    for title, state, evidence in features:
        if state == "verified" and not evidence:
            problems.append(f"{title}: verified feature has no evidence")
        for name in evidence:
            status = statuses.get(name)
            if state == "verified" and status is None:
                problems.append(f"{title}: status row {name!r} is missing")
            elif state == "verified" and "Hardware verified" not in status:
                problems.append(f"{title}: status row {name!r} says {status!r}; expected Hardware verified")
            elif state == "experimental" and status == "Planned":
                problems.append(f"{title}: status row {name!r} is only Planned")
    return problems, len(features)


def check(features_text: str, status_text: str) -> list[str]:
    return _evaluate(features_text, status_text)[0]


def main() -> int:
    problems, count = _evaluate(
        (ROOT / "website/app/features.ts").read_text(encoding="utf-8"),
        (ROOT / "docs/product/IMPLEMENTATION_STATUS.md").read_text(encoding="utf-8"),
    )
    if problems:
        print("\n".join(problems))
        return 1
    print(f"site claims ok ({count} features)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
