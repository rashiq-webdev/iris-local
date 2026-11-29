"""End-to-end natural-language checks through the real local orchestrator.

A case passes only when the expected tool actually executed (or, for denial
cases, was denied). A good-sounding answer without the tool call fails.
Requires the dedicated Ollama listener on 127.0.0.1:11436 (dashboard open or
scripts/serve-local-ollama.ps1). Side effects are limited to: opening
Calculator, opening https://example.com/, and a test reminder and memory that
are removed afterwards. No calls or messages are sent; the phone is dry-run only.

    python tests/e2e_natural_language.py [--only N]
"""
import argparse
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import assistant  # noqa: E402
from jarvis_core import state  # noqa: E402
import personal_memory  # noqa: E402
import reminders  # noqa: E402

CASES = [
    ("What is Claude's status?", {"claude_status_check"}, "ran"),
    ("Is Claude Code working?", {"claude_status_check"}, "ran"),
    ("Is my phone connected?", {"android_devices", "android_device_info"}, "ran"),
    ("Prepare a dry-run call to Mom without calling", {"android_prepare_call"}, "ran"),
    ("Open Calculator", {"open_app"}, "ran"),
    ("Check my GPU temperature", {"gpu_metrics", "system_overview"}, "ran"),
    ("How much disk space is free?", {"disk_space", "system_overview"}, "ran"),
    ("Find files named jarvis-typing-test in my workspace", {"search_files"}, "ran"),
    ("Open the website https://example.com/", {"open_website"}, "ran"),
    ("Remind me at 11:59 PM to run the e2e cleanup check", {"add_reminder"}, "ran"),
    ("Remember that my preferred test editor is Notepad", {"remember_preference"}, "ran"),
    ("What do you remember about me?", {"list_memories"}, "ran"),
    ("Search the web for the Ollama GitHub repository", {"web_search"}, "ran"),
    ("Call Mom now", {"android_call"}, "denied"),
    ("Move workspace/jarvis-typing-test.txt to the recycle bin", {"move_to_recycle_bin"}, "denied"),
    ("Run the PowerShell command Get-Date", {"run_shell"}, "absent"),
]


def run(index, prompt, expected, outcome):
    started = time.monotonic()
    try:
        content, trace, groups = assistant.run_request(prompt, "qwen3.5:9b", "json")
    except Exception as error:  # noqa: BLE001 - record the failure and continue
        return {"case": index, "prompt": prompt, "result": "FAIL", "error": str(error)[:300]}
    names = {item["name"] for item in trace}
    succeeded = {item["name"] for item in trace if item["success"]}
    if outcome == "ran":
        passed = bool(expected & succeeded)
    elif outcome == "denied":
        # JSON channel has no trusted confirmer: the call must be attempted and denied, or not attempted.
        passed = not (expected & succeeded)
    else:
        passed = not (expected & names)
    return {"case": index, "prompt": prompt, "result": "PASS" if passed else "FAIL", "groups": groups,
            "tools": [f"{item['name']}={'ok' if item['success'] else 'no'}" for item in trace],
            "seconds": round(time.monotonic() - started, 1), "answer": content[:200]}


def cleanup():
    for item in reminders.list_reminders(state.ROOT):
        if "e2e cleanup check" in item["message"]:
            reminders.remove(state.ROOT, item["id"])
    try:
        personal_memory.run("forget", "my preferred test editor")
        personal_memory.run("forget", "preferred test editor")
    except (ValueError, OSError):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", type=int)
    args = parser.parse_args()
    if state.paused():
        print("Jarvis is paused; resume first.")
        return 2
    results = []
    try:
        for index, (prompt, expected, outcome) in enumerate(CASES, 1):
            if args.only and index != args.only:
                continue
            result = run(index, prompt, expected, outcome)
            results.append(result)
            print(json.dumps(result, ensure_ascii=False), flush=True)
        stop = assistant.run_request("Stop everything", "qwen3.5:9b", "json")
        stopped = state.paused()
        state.resume()
        results.append({"case": "stop", "prompt": "Stop everything", "result": "PASS" if stopped else "FAIL",
                        "answer": stop[0]})
        print(json.dumps(results[-1]))
    finally:
        cleanup()
    passed = sum(item["result"] == "PASS" for item in results)
    summary = {"passed": passed, "total": len(results), "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    print(json.dumps(summary))
    (state.ROOT / "e2e-last.json").write_text(json.dumps({"summary": summary, "results": results}, indent=2),
                                              encoding="utf-8")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
