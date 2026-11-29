"""Agent routing eval (Jarvis 2.0 milestone 8.2), offline: no model, no network, runs in CI.

For each natural request it checks what Jarvis decides before any model runs:
- the tool that should do the job is among the tools offered to the model;
- requests touching personal data stay on the local brain when the optional cloud brain is on (privacy guard);
- groups that must not appear don't (a regression guard for keyword changes).

The model-in-the-loop suite (does the model then call that tool?) is `python tests/e2e_natural_language.py`,
or `scripts/verify.ps1 -EndToEnd`; it needs the local Ollama listener, so it runs on demand on the PC.

    python tests/test_routing_eval.py          # also prints a per-case report
"""
from pathlib import Path
import sys
import unittest
from unittest import mock

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from jarvis_core import runtime  # noqa: E402

# (request, tool that must be offered, where it may run with the cloud brain on in "safe" scope, groups that must
#  not be selected). "local" = must stay on this PC; "any" = either is fine.
CASES = [
    ("What is Claude's status?", "claude_status_check", "any", ()),
    ("Is Claude down right now?", "claude_status_check", "any", ()),
    ("Tell Claude Code to continue", "claude_code_send", "local", ()),
    ("Is my phone connected?", "android_devices", "local", ()),
    ("Call Mom", "android_call", "local", ()),
    ("Take a screenshot of my phone", "android_screenshot", "local", ()),
    ("Send a WhatsApp message to Ravi saying I'm late", "android_whatsapp_draft", "local", ()),
    ("Draft an email to my boss", "draft_email", "any", ()),
    ("Open Calculator", "open_app", "local", ()),
    ("Open my Downloads folder", "open_path", "local", ()),
    ("Check my GPU temperature", "gpu_metrics", "any", ()),
    ("How much disk space is free?", "disk_space", "any", ()),
    ("Mute the volume", "media_key", "any", ()),
    ("Lock the computer", "lock_computer", "any", ()),
    ("Shut down the PC at 11 pm", "schedule_power_action", "any", ()),
    ("Unload the qwen model", "unload_model", "any", ()),
    ("Find files named report in my downloads", "search_files", "local", ()),
    ("Read the file report.docx in Documents", "read_document", "local", ()),
    ("Move notes.txt to the recycle bin", "move_to_recycle_bin", "local", ("memory",)),
    ("Open https://example.com", "open_website", "any", ()),
    ("Search the web for the Ollama GitHub repository", "web_search", "any", ()),
    ("Who won the match yesterday?", "web_search", "any", ()),
    ("Play lo-fi music on YouTube", "play_on_youtube", "any", ()),
    ("Summarise this page in the browser", "browser_read", "local", ()),
    ("Join my Teams meeting", "join_meeting", "local", ()),
    ("Run git status in my project", "run_dev_command", "local", ()),
    ("What's on my screen?", "describe_screen", "local", ()),
    ("Remind me at 6 pm to call the bank", "add_reminder", "local", ()),
    ("Show my reminders", "list_reminders", "local", ()),
    ("Watch the GPU and tell me when it's over 80 degrees", "add_watch", "local", ()),
    ("Remember that my car is a Nexon", "remember_preference", "local", ()),
    ("What do you remember about me?", "list_memories", "local", ()),
    ("What did I note about the spare key?", "memory_search", "local", ()),
    ("Search my documents for the insurance renewal", "memory_search", "local", ()),
    ("Find in my notes what we decided about the logo", "memory_search", "local", ()),
    ("Teach you a new skill", "learn_skill", "any", ()),
    ("What is my wifi password?", None, "local", ()),
]


def route(prompt):
    """(offered tool names, brain, groups) as Jarvis decides them, with the cloud brain on in "safe" scope."""
    settings = {"cloud_brain": True, "cloud_scope": "safe", "cloud_provider": "groq"}
    with mock.patch.object(runtime, "cloud_ready", return_value=True):
        groups, matched = runtime.select_groups_info(prompt, "assistant")
        brain, groups = runtime.choose_brain(prompt, groups, matched, settings)
        offered = runtime.pick_tools(TOOLS, groups)
        if brain == "cloud":
            offered = [tool for tool in offered if tool.name in runtime.CLOUD_SAFE_TOOLS]
    return {tool.name for tool in offered}, brain, groups


TOOLS = runtime.all_tools(None)


class RoutingEval(unittest.TestCase):
    def test_every_case(self):
        names = {tool.name for tool in TOOLS}
        for prompt, tool, where, never in CASES:
            with self.subTest(prompt=prompt):
                offered, brain, groups = route(prompt)
                if tool:
                    self.assertIn(tool, names, "the eval names a tool that doesn't exist")
                    self.assertIn(tool, offered, f"groups {groups}, brain {brain}")
                if where == "local":
                    self.assertEqual(brain, "local", f"personal request went to the cloud (groups {groups})")
                for group in never:
                    self.assertNotIn(group, groups)


if __name__ == "__main__":
    passed = 0
    for prompt, tool, where, never in CASES:
        offered, brain, groups = route(prompt)
        ok = (tool is None or tool in offered) and (where != "local" or brain == "local") \
            and not set(never) & set(groups)
        passed += ok
        print(f"{'ok  ' if ok else 'FAIL'} {brain:5} {prompt[:55]:55} -> {tool or '-'}  {groups}")
    print(f"\n{passed}/{len(CASES)} routing cases pass")
    sys.exit(0 if passed == len(CASES) else 1)
