"""Request-to-first-action latency: the fast-command router and, if Ollama is already running, a short tool request.

Never starts Ollama. The router is measured in dry-run mode (nothing is done on the PC): the time from run_request()
to its result, taken from the action timeline. Usage: python scripts/bench_request_latency.py [--runs N]
"""
import argparse
import json
import os
import statistics
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OLLAMA = "http://127.0.0.1:11436"


def ollama_up():
    try:
        with urllib.request.urlopen(OLLAMA + "/api/tags", timeout=2) as reply:
            return reply.status == 200
    except OSError:
        return False


def summarize(values):
    values = sorted(values)
    return {"n": len(values), "median_ms": round(statistics.median(values), 1), "min_ms": values[0],
            "max_ms": values[-1], "p90_ms": values[min(len(values) - 1, int(len(values) * 0.9))]}


def measure(prompt, runs, dry):
    import assistant
    from jarvis_core import timeline

    totals, first_action = [], []
    for _ in range(runs):
        assistant.run_request(("dry run: " if dry else "") + prompt, assistant.MODELS[0], "terminal")
        record = timeline.load("latest")
        totals.append(record["total_ms"])
        actions = [e for e in record["events"] if e["stage"] in ("tool_dispatch", "tool_run")]
        if actions:
            first_action.append(actions[0]["at_ms"] + actions[0]["ms"])
    return totals, first_action


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=10)
    args = parser.parse_args()
    os.environ["IRIS_DATA_DIR"] = os.environ.get("IRIS_DATA_DIR") or tempfile.mkdtemp(prefix="iris-bench-")
    os.environ.pop("IRIS_TIMELINE", None)
    sys.path.insert(0, str(ROOT))
    out = {"data_dir_is_temporary": True, "runs": args.runs}
    totals, first = measure("open notepad", args.runs, dry=True)
    out["router_dry_run"] = {"prompt": "dry run: open notepad", "request_total": summarize(totals),
                             "request_to_first_action_done": summarize(first) if first else "router did not act"}
    if ollama_up():
        totals, first = measure("what files are in my downloads folder", min(args.runs, 3), dry=False)
        out["model_tool_request"] = {"request_total": summarize(totals),
                                     "request_to_first_action_done": summarize(first) if first else "no tool ran"}
    else:
        out["model_tool_request"] = "skipped: Ollama is not running on 127.0.0.1:11436 (not started by this script)"
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
