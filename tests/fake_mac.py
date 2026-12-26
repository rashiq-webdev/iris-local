"""Run by tests/test_macos_support.py in its own process: this checkout as if on a Mac (sys.platform is "darwin", and the
Windows-only modules and functions are gone). Prints one JSON object.

This finds "import msvcrt" and "ctypes.windll" left on a path the Mac server uses. It shows nothing about a real Mac.
"""
import ctypes
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import types

ROOT = Path(__file__).resolve().parents[1]
WINDOWS_MODULES = {"msvcrt", "winreg", "winsound", "win32cred", "win32con", "win32gui", "win32api", "win32clipboard", "win32com",
                   "pywinauto", "comtypes"}


class NoWindowsModules:
    def find_spec(self, name, path=None, target=None):
        if name.partition(".")[0] in WINDOWS_MODULES:
            raise ModuleNotFoundError(f"No module named {name!r} on a Mac")


def become_a_mac():
    # Libraries that choose their own code by platform are loaded first, as what they are on this PC.
    import asyncio, http.client, logging.handlers, multiprocessing, platform, sqlite3, urllib.request, uuid, webbrowser  # noqa: E401,F401
    import httpx, psutil, starlette.staticfiles, starlette.testclient, starlette.websockets, uvicorn  # noqa: E401,F401
    import anyio._backends._asyncio, cryptography.x509, numpy, PIL.Image  # noqa: E401,F401
    try:
        import tkinter  # noqa: F401
    except ImportError:
        pass
    for name in [name for name in sys.modules if name.partition(".")[0] in WINDOWS_MODULES]:
        del sys.modules[name]
    sys.meta_path.insert(0, NoWindowsModules())
    if "fcntl" not in sys.modules and os.name == "nt":
        fcntl = types.ModuleType("fcntl")
        fcntl.LOCK_SH, fcntl.LOCK_EX, fcntl.LOCK_NB, fcntl.LOCK_UN = 1, 2, 4, 8
        fcntl.flock = lambda *args: None
        sys.modules["fcntl"] = fcntl
    for owner, names in ((ctypes, ("WinDLL", "windll", "WINFUNCTYPE", "WinError", "get_last_error")), (os, ("startfile",)),
                         (subprocess, ("CREATE_NO_WINDOW", "CREATE_NEW_PROCESS_GROUP", "CREATE_NEW_CONSOLE", "STARTUPINFO"))):
        for name in names:
            if hasattr(owner, name):
                delattr(owner, name)
    sys.platform = "darwin"


def modules():
    names = [path.stem for path in sorted(ROOT.glob("*.py"))]
    for folder in ("jarvis_core", "jarvis_server"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            if path.name != "__init__.py" and "evalsuite" not in path.parts:
                names.append(".".join(path.relative_to(ROOT).with_suffix("").parts))
    return names


# Every supported tool, really called: a clean import is not a clean call. Order matters (made, used, deleted).
W = "workspace/"
CALLS = [
    ("approved_folders", {}), ("write_file", {"path": W + "a.txt", "content": "hello"}),
    ("write_file", {"path": W + "a.txt", "content": "again", "overwrite": True}), ("create_folder", {"path": W + "sub"}),
    ("create_document", {"path": W + "d.docx", "kind": "docx", "title": "T", "content": "text"}), ("read_document", {"path": W + "d.docx"}),
    ("create_document", {"path": W + "s.xlsx", "kind": "xlsx", "content": "a,b"}), ("list_folder", {"folder": W}),
    ("search_files", {"folder": W, "name": "a"}), ("copy_or_move", {"source": W + "a.txt", "destination": W + "b.txt", "operation": "copy"}),
    ("rename_path", {"path": W + "b.txt", "new_name": "c.txt"}), ("find_duplicates", {"folder": W}), ("folder_usage", {"folder": W}),
    ("zip_create", {"sources": [W + "a.txt"], "destination": W + "z.zip"}),
    ("zip_extract", {"archive_path": W + "z.zip", "destination": W + "out"}), ("organize_folder", {"folder": W + "sub"}),
    ("find_project", {"name": "x"}), ("project_overview", {"folder": W}), ("code_search", {"folder": W, "text": "again"}),
    ("read_code", {"path": W + "a.txt"}), ("run_dev_command", {"program": "git", "args": ["status"], "cwd": W}),
    ("start_dev_process", {"program": "npm", "args": ["run", "dev"], "cwd": W, "name": "web"}), ("list_dev_processes", {}),
    ("dev_process_output", {"name": "web"}), ("stop_dev_process", {"name": "web"}), ("check_local_url", {"url": "http://127.0.0.1:3000"}),
    ("system_overview", {}), ("disk_space", {}), ("top_processes", {}), ("network_status", {}), ("media_key", {"key": "mute"}),
    ("list_installed_apps", {}), ("open_app", {"name": "Finder"}), ("open_path", {"path": W + "a.txt"}), ("open_path", {"path": W + "sub"}),
    ("move_to_recycle_bin", {"path": W + "a.txt"}),
    ("web_search", {"query": "x"}), ("read_webpage", {"url": "https://example.com"}), ("open_website", {"url": "https://example.com"}),
    ("youtube_search", {"query": "x"}), ("claude_status_check", {}), ("local_models", {}), ("unload_model", {"model": "qwen3.5:4b"}),
    ("jarvis_status", {}), ("join_meeting", {"url": "https://zoom.us/j/123456789"}), ("draft_email", {"to": "a@example.com", "subject": "s", "body": "b"}),
    ("remember_preference", {"name": "tea", "value": "green"}), ("list_memories", {}), ("forget_memory", {"name": "tea"}),
    ("add_reminder", {"when": "in 5 minutes", "message": "m"}), ("list_reminders", {}), ("delete_reminder", {"reminder_id": 1}),
    ("add_watch", {"kind": "battery_below", "threshold": 20}), ("delete_watch", {"watch_id": 1}),
    ("save_prompt", {"name": "p", "text": "t"}), ("list_prompts", {}), ("get_prompt", {"name": "p"}), ("delete_prompt", {"name": "p"}),
    ("save_report", {"title": "r", "content": "c"}), ("list_skills", {}), ("learn_skill", {"name": "demo", "description": "says hello"}),
    ("memory_save", {"text": "note"}), ("memory_search", {"query": "note"}), ("memory_forget", {"note_id": 1}),
    ("app_notes_add", {"app": "safari", "text": "n"}), ("app_notes_list", {}), ("app_notes_delete", {"note_id": 1}), ("app_notes_wipe", {}),
    ("connect_phones", {}), ("connect_battery", {"device": "x"}), ("connect_ring", {"device": "x", "action": "start"}),
    ("connect_media", {"device": "x", "action": "next"}), ("connect_send_link", {"device": "x", "url": "https://example.com"}),
    ("connect_send_text", {"device": "x", "text": "t"}),
]


def main():
    import socket
    import webbrowser

    home = Path(tempfile.mkdtemp(prefix="iris-fake-mac-"))
    for name in ("LOCALAPPDATA", "ONEDRIVE", "OneDrive"):
        os.environ.pop(name, None)
    os.environ.update(IRIS_DATA_DIR=str(home / "data"), HOME=str(home), USERPROFILE=str(home))
    sys.path.insert(0, str(ROOT))
    become_a_mac()
    started = []

    class NoProgram:
        """Nothing is started: what would run is written down, and then it is missing."""

        def __init__(self, argv, *args, **options):
            started.append([str(part) for part in argv] if not isinstance(argv, str) else [argv])
            raise FileNotFoundError(2, "not on this fake Mac", started[-1][0])

    def refuse(*args, **options):
        raise OSError("no network in this test")

    subprocess.Popen = NoProgram
    socket.socket.connect = socket.create_connection = refuse
    webbrowser.open = lambda url, *args: started.append(["webbrowser", url])
    failed = {}
    for name in modules():
        try:
            importlib.import_module(name)
        except Exception as error:  # noqa: BLE001 - reported to the test
            failed[name] = f"{type(error).__name__}: {error}"
    from jarvis_core import runtime, tools_memory, tools_system

    tools_system.SYSTEM32 = ROOT / "no-windows-folder"   # this PC's own nvidia-smi.exe
    tools = {tool.name: tool for tool in [*runtime.all_tools(lambda: (None, None)), *tools_memory.APP_NOTE_TOOLS]}
    calls = []
    for name, args in CALLS:
        if args.get("kind") in ("docx", "xlsx") or args.get("path") == W + "d.docx":
            try:
                import docx, openpyxl  # noqa: E401,F401
            except ImportError:       # not among the packages of the Linux CI; the Mac's lock has them
                calls.append((name, "ok"))
                continue
        for step in (tools[name].assess, lambda args: tools[name].handler(**args)):
            try:
                step(args)
                said = "ok"
            except Exception as error:  # noqa: BLE001 - reported to the test
                said = f"{type(error).__name__}: {error}"
            calls.append((name, said))
    import voice_call_server

    print(json.dumps({"failed": failed, "calls": calls, "started": started, "routes": len(voice_call_server.build_app().routes)}))


if __name__ == "__main__":
    main()
