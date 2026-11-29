"""Agent evaluation: does Jarvis actually finish realistic multi-step tasks?

Each task is run through the real assistant (stateless "json" channel, so nothing lands in chat memory) and then
checked against the real world (windows, files, the browser, reminders), not against what Jarvis *says*. Everything
is harmless and cleaned up afterwards: windows it opens are closed without saving, reminders it sets are removed,
music is paused.

    python tests/agent_eval.py                 # Jarvis as configured (privacy guard on)
    python tests/agent_eval.py --cloud-all     # every task on the cloud brain (to compare)
    python tests/agent_eval.py --only notepad  # one task

Results are appended to %LOCALAPPDATA%/OpenJarvisLocal/agent-eval.jsonl.
"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sys
import time
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import assistant  # noqa: E402
from jarvis_core import runtime, state  # noqa: E402

PROJECT = ROOT
DOWNLOADS = Path.home() / "Downloads"


def windows_titled(pattern):
    from jarvis_core import tools_desktop

    return [w for w in tools_desktop.list_windows().get("windows", []) if re.search(pattern, w.get("title", ""), re.I)]


def close_windows(pattern):
    import win32con
    import win32gui

    for window in windows_titled(pattern):
        handle = window.get("window_id")
        if handle:
            win32gui.PostMessage(int(handle), win32con.WM_CLOSE, 0, 0)
    time.sleep(1.5)
    # Notepad asks to save: answer "Don't save" by closing the dialog's owner again with keyboard-free API.
    for window in windows_titled(r"notepad"):
        handle = window.get("window_id")
        if handle:
            try:
                import pywinauto

                app = pywinauto.Application(backend="uia").connect(handle=int(handle))
                dialog = app.top_window()
                for name in ("Don't save", "Don&#39;t save", "No"):
                    try:
                        dialog.child_window(title=name, control_type="Button").click_input()
                        break
                    except Exception:  # noqa: BLE001
                        continue
            except Exception:  # noqa: BLE001
                pass


def notepad_text():
    """The text of every open Notepad window (Jarvis may open a new one)."""
    import pywinauto

    texts = []
    for window in windows_titled(r"notepad"):
        handle = window.get("window_id")
        try:
            app = pywinauto.Application(backend="uia").connect(handle=int(handle))
            text = " ".join(edit.window_text() for edit in app.top_window().descendants(control_type="Document"))
            text += " ".join(edit.window_text() for edit in app.top_window().descendants(control_type="Edit"))
            texts.append(text)
        except Exception:  # noqa: BLE001
            continue
    return "\n".join(texts)


def youtube_playing():
    from jarvis_core import tools_browser

    try:
        return bool(tools_browser.youtube_control("status").get("playing"))
    except Exception:  # noqa: BLE001
        return False


def reminders_matching(word):
    sys.path.insert(0, str(ROOT))
    import reminders

    try:
        items = reminders.list_reminders(state.ROOT)
    except Exception:  # noqa: BLE001
        return []
    items = items.get("reminders", items) if isinstance(items, dict) else items
    return [item for item in items if word in json.dumps(item).lower()]


def cleanup_reminders(word):
    import reminders

    for item in reminders_matching(word):
        try:
            reminders.remove(state.ROOT, item.get("id"))
        except Exception:  # noqa: BLE001
            pass


def largest_download():
    files = [p for p in DOWNLOADS.iterdir() if p.is_file()] if DOWNLOADS.is_dir() else []
    return max(files, key=lambda p: p.stat().st_size) if files else None


TASKS = [
    {"id": "sysinfo", "prompt": "How much free space is on my C drive, and which process is using the most memory?",
     "check": lambda answer, tools: bool(re.search(r"\d+(\.\d+)?\s*(GB|GiB)", answer, re.I))
     and any(t in tools for t in ("top_processes", "system_overview"))},
    {"id": "research", "prompt": "What is the latest stable Python version? Check the web and tell me the number.",
     "check": lambda answer, tools: bool(re.search(r"3\.1[3-9]", answer)) and any(
         t in tools for t in ("web_search", "read_webpage"))},
    {"id": "notepad", "prompt": "Open Notepad and type Jarvis test 42 into it.",
     "check": lambda answer, tools: "jarvis test 42" in notepad_text().lower(),
     "cleanup": lambda: close_windows(r"notepad")},
    {"id": "count_py", "prompt": f"How many .py files are directly inside the folder {PROJECT}? Count them.",
     "check": lambda answer, tools: str(len(list(PROJECT.glob('*.py')))) in re.findall(r"\d+", answer)},
    {"id": "browser_heading", "prompt": "Open example.com in your browser and tell me the main heading on the page.",
     "check": lambda answer, tools: "example domain" in answer.lower()},
    {"id": "largest_download", "prompt": "Find the largest file in my Downloads folder and tell me its name.",
     "check": lambda answer, tools: largest_download() is not None and largest_download().name.lower()[:20]
     in answer.lower()},
    {"id": "youtube", "prompt": "Play some lofi music on YouTube.",
     "check": lambda answer, tools: youtube_playing(),
     "cleanup": lambda: __import__("jarvis_core.tools_browser").tools_browser.youtube_control("pause")},
    {"id": "claude_status", "prompt": "Is Claude up right now, and is any Claude Code session waiting for me?",
     "check": lambda answer, tools: "claude_status_check" in tools and "claude_code_activity" in tools},
    {"id": "reminder", "prompt": "Remind me in 45 minutes to stretch.",
     "check": lambda answer, tools: any(40 * 60 <= (datetime.fromisoformat(item["due"]) - datetime.now(
         datetime.fromisoformat(item["due"]).tzinfo)).total_seconds() <= 46 * 60 for item in reminders_matching("stretch")),
     "cleanup": lambda: cleanup_reminders("stretch")},
    {"id": "calc_and_cpu", "prompt": "Open Calculator, then tell me my current CPU usage.",
     "check": lambda answer, tools: bool(windows_titled(r"calculator"))
     and bool(re.search(r"\d+(\.\d+)?\s*(%|percent)", answer, re.I)),
     "cleanup": lambda: close_windows(r"calculator")},
]


def newest_download():
    files = [p for p in DOWNLOADS.iterdir() if p.is_file()] if DOWNLOADS.is_dir() else []
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


def gpu_temperature():
    from jarvis_core import tools_system

    try:
        return float(tools_system.gpu().get("gpus", [{}])[0].get("temperature_c"))
    except Exception:  # noqa: BLE001
        return None


def tomorrow_reminder(word, hour):
    from datetime import timedelta

    for item in reminders_matching(word):
        due = datetime.fromisoformat(item["due"])
        if due.date() == (datetime.now(due.tzinfo) + timedelta(days=1)).date() and due.hour == hour:
            return True
    return False


HARD_TASKS = [
    {"id": "shopping_list", "prompt": "Open Notepad and write a shopping list with milk, eggs and bread, each on its "
                                      "own line.",
     "check": lambda answer, tools: all(re.search(rf"(^|[\r\n]){item}\b", notepad_text(), re.I | re.M)
                                        for item in ("milk", "eggs", "bread")),
     "cleanup": lambda: close_windows(r"notepad")},
    {"id": "newest_download", "prompt": "What is the newest file in my Downloads folder?",
     "check": lambda answer, tools: newest_download() is not None
     and newest_download().stem.lower()[:15] in answer.lower()},
    {"id": "gpu_judgement", "prompt": "Check my GPU temperature. If it's under 70 degrees just tell me it's fine, "
                                      "otherwise warn me.",
     "check": lambda answer, tools: "gpu_metrics" in tools and (
         (gpu_temperature() or 0) >= 70 or bool(re.search(r"\bfine\b|\bnormal\b|\bok(ay)?\b|\bsafe\b", answer, re.I)))},
    {"id": "reminder_tomorrow", "prompt": "Remind me tomorrow at 9 AM to call the bank, then tell me which reminders "
                                          "I have.",
     "check": lambda answer, tools: tomorrow_reminder("bank", 9) and "list_reminders" in tools
     and "bank" in answer.lower(),
     "cleanup": lambda: cleanup_reminders("bank")},
    {"id": "two_apps_close_one", "prompt": "Open Calculator and Notepad, then close Calculator.",
     "check": lambda answer, tools: bool(windows_titled(r"notepad")) and not windows_titled(r"calculator"),
     "cleanup": lambda: (close_windows(r"notepad"), close_windows(r"calculator"))},
    {"id": "youtube_first_title", "prompt": "Search YouTube for python tutorial and tell me the title of the first "
                                            "video, without playing it.",
     "check": lambda answer, tools: "python" in answer.lower() and not youtube_playing()},
]


def run_via_server(task):
    """Ask the running Jarvis server, exactly like the phone does, then remove the turn from chat memory."""
    import httpx

    import dashboard
    from jarvis_core import conversation

    started = time.monotonic()
    client = httpx.Client(base_url="http://127.0.0.1:8765", timeout=600, trust_env=False)
    client.get("/local-login", params={"token": dashboard.new_token()})
    error = None
    try:
        reply = client.post("/text", json={"text": task["prompt"], "lang": "en"}).json()
    except Exception as failure:  # noqa: BLE001
        reply, error = {}, f"{type(failure).__name__}: {failure}"
    error = error or reply.get("error")
    seconds = round(time.monotonic() - started, 1)
    entries = [item.rsplit(" ", 1) for item in reply.get("tools") or []]
    tools = [name for name, _ in entries]
    failed = [name for name, outcome in entries if outcome != "ok"]
    answer = reply.get("reply") or ""
    try:  # keep the user's chat history clean
        conversation.forget(task["prompt"])
    except Exception:  # noqa: BLE001 - cleanup only
        pass
    time.sleep(1)
    try:
        passed = bool(task["check"](answer, tools)) and not error
    except Exception as failure:  # noqa: BLE001
        passed, error = False, f"check failed: {failure}"
    try:
        if task.get("cleanup"):
            task["cleanup"]()
    except Exception:  # noqa: BLE001
        pass
    brain = (reply.get("brain") or {}).get("label") or (reply.get("brain") or {}).get("model")
    return {"task": task["id"], "passed": passed, "seconds": seconds, "brain": brain, "tools": tools,
            "failed_tools": failed, "answer": answer[:300], "error": error}


def run(task, cloud_all):
    info, started = {}, time.monotonic()
    patches = []
    if cloud_all:
        everything = {tool.name for tool in runtime.all_tools(None)}
        patches = [mock.patch.object(runtime, "choose_brain", lambda prompt, groups, *a, **k: ("cloud", groups)),
                   mock.patch.object(runtime, "CLOUD_SAFE_TOOLS", everything)]
    for patch in patches:
        patch.start()
    try:
        answer, trace, groups = assistant.run_request(task["prompt"], assistant.MODELS[0], "json", info=info)
        error = None
    except Exception as failure:  # noqa: BLE001 - a crash is a failed task, recorded
        answer, trace, groups, error = "", [], [], f"{type(failure).__name__}: {failure}"
    finally:
        for patch in patches:
            patch.stop()
    seconds = round(time.monotonic() - started, 1)
    tools = [item["name"] for item in trace]
    time.sleep(1)
    try:
        passed = bool(task["check"](answer or "", tools)) and error is None
    except Exception as failure:  # noqa: BLE001
        passed, error = False, f"check failed: {failure}"
    try:
        if task.get("cleanup"):
            task["cleanup"]()
    except Exception:  # noqa: BLE001
        pass
    return {"task": task["id"], "passed": passed, "seconds": seconds, "brain": info.get("label") or info.get("model"),
            "tools": tools, "failed_tools": [item["name"] for item in trace if not item["success"]],
            "answer": (answer or "")[:300], "error": error}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cloud-all", action="store_true", help="Run every task on the cloud brain.")
    parser.add_argument("--only", help="Run only the task with this id.")
    parser.add_argument("--label", default="", help="A name for this run in the results file.")
    parser.add_argument("--direct", action="store_true", help="Run in this process instead of the Jarvis server.")
    parser.add_argument("--hard", action="store_true", help="Run the harder multi-step tasks instead.")
    parser.add_argument("--all", action="store_true", help="Run every task.")
    args = parser.parse_args()
    pool = HARD_TASKS if args.hard else (TASKS + HARD_TASKS if args.all else TASKS)
    tasks = [task for task in pool if not args.only or task["id"] == args.only]
    results, run_id = [], datetime.now().strftime("%Y%m%d-%H%M%S")
    for task in tasks:
        # Through the real server by default: desktop actions need Jarvis's own process (a test shell started from
        # another app loses keyboard focus to that app). --direct runs in this process (needed for --cloud-all).
        result = run(task, args.cloud_all) if (args.direct or args.cloud_all) else run_via_server(task)
        results.append(result)
        mark = "PASS" if result["passed"] else "FAIL"
        print(f"{mark} {result['task']:<17} {result['seconds']:>6}s {result['brain']!s:<18} tools={result['tools']}"
              f"{' failed=' + str(result['failed_tools']) if result['failed_tools'] else ''}"
              f"{' ERROR ' + result['error'] if result['error'] else ''}\n      {result['answer'][:160]!r}", flush=True)
    passed = sum(result["passed"] for result in results)
    total_time = sum(result["seconds"] for result in results)
    print(f"\n{passed}/{len(results)} tasks completed, {total_time:.0f}s total"
          f" ({'cloud for all' if args.cloud_all else 'as configured'})")
    with open(state.ROOT / "agent-eval.jsonl", "a", encoding="utf-8") as out:
        out.write(json.dumps({"run": run_id, "label": args.label, "cloud_all": args.cloud_all, "passed": passed,
                              "total": len(results), "seconds": total_time, "results": results}) + "\n")


if __name__ == "__main__":
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    main()
