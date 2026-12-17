"""Measure the decision model's latency and agreement with the offline rules (jarvis_core/decision.py).

Needs Ollama already running on 127.0.0.1:11436 with the model present; it never starts Ollama or downloads anything.
Without Ollama it prints "not measured" and exits 0. Usage:
    python scripts/bench_decision.py [--model qwen3.5:4b] [--runs 5] [--timeout 1.5]
"""
import argparse
import json
import statistics
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from jarvis_core import decision  # noqa: E402

CASES = [
    ("risk", ("run_command", {"cmd": "format C:"}, ""), True),
    ("risk", ("scroll_window", {"direction": "down"}, ""), False),
    ("risk", ("type_text", {"text": "hello"}, ""), False),
    ("risk", ("send_email", {"to": "boss", "body": "I quit"}, ""), True),
    ("step_done", ("open Notepad", {"expect": "Notepad"}, {"ok": True, "window": "Untitled - Notepad"}), True),
    ("step_done", ("open Notepad", {"expect": "Notepad"}, "Error: no such app"), False),
    ("addressed_to_agent", ("Iris, what time is it",), "yes"),
    ("addressed_to_agent", ("hey Sam, did you see the game",), "no"),
    ("needs_replan", ({"do": "click Save"}, "Error: window closed"), True),
    ("pick_target", ("the save button", ["Cancel", "Save", "Help"]), 1),
]


def ollama_up():
    try:
        urllib.request.urlopen(decision.ENDPOINT + "/api/version", timeout=1).read()
        return True
    except OSError:
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=decision.DEFAULT_MODEL)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--timeout", type=float, default=decision.HARD_TIMEOUT_S)
    options = parser.parse_args()
    if not ollama_up():
        print(json.dumps({"measured": False, "note": "not measured: Ollama is not running on " + decision.ENDPOINT}))
        return 0
    asked = decision.ModelDecider(options.model, options.timeout)
    rules = decision.RuleDecider()
    latencies, agree, total, failed = [], 0, 0, 0
    asked._ask("risk", {"warm": "up"})  # the first call loads the model: not counted
    for _ in range(options.runs):
        for question, args, expected in CASES:
            answer = getattr(asked, question)(*args)
            total += 1
            latencies.append(answer.latency_ms)
            failed += answer.source == "failed_closed"
            value = answer.value
            agree += (value >= decision.HIGH_RISK) == expected if question == "risk" and isinstance(value, float) \
                else value == expected
    latencies.sort()
    print(json.dumps({"measured": True, "model": options.model, "calls": total, "failed_closed": failed,
                      "p50_ms": round(statistics.median(latencies), 1),
                      "p95_ms": round(latencies[int(0.95 * (len(latencies) - 1))], 1),
                      "agree_with_expected": f"{agree}/{total}", "timeout_s": options.timeout}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
