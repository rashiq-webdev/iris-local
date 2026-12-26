"""What Iris can do on a Mac so far (docs/macos/MACOS_SUPPORT.md). Nothing here has run on a real Mac yet.

The tools were written for Windows. On a Mac many would fail in a confusing way, and a few would do the wrong thing, so the
broker asks refusal() first and the owner hears "not available on macOS yet". Every built-in tool is in exactly one of the two
sets (tests/test_macos_support.py checks it), so a new tool has to be put in one on purpose.
"""
import sys

SUPPORTED = frozenset({
    # the web, reminders, memory, notes, prompts, skills, local models: the same Python as everywhere
    "web_search", "read_webpage", "open_website", "youtube_search", "remember_preference", "list_memories", "forget_memory",
    "add_reminder", "list_reminders", "delete_reminder", "add_watch", "delete_watch", "local_models", "unload_model",
    "jarvis_status", "claude_status_check", "memory_save", "memory_search", "memory_forget", "app_notes_add", "app_notes_delete",
    "app_notes_list", "app_notes_wipe", "list_prompts", "get_prompt", "save_prompt", "delete_prompt", "list_skills",
    "learn_skill", "save_report", "draft_email", "join_meeting",
    # files in the approved folders
    "approved_folders", "list_folder", "search_files", "read_document", "write_file", "create_folder", "create_document",
    "copy_or_move", "rename_path", "move_to_recycle_bin", "organize_folder", "find_duplicates", "folder_usage", "zip_create",
    "zip_extract",
    # code
    "find_project", "project_overview", "code_search", "read_code", "run_dev_command", "start_dev_process",
    "list_dev_processes", "dev_process_output", "stop_dev_process", "check_local_url",
    # the Mac itself (macos_system.py)
    "open_app", "open_path", "list_installed_apps", "media_key", "system_overview", "disk_space", "top_processes",
    "network_status",
    # a paired phone, through its own app
    "connect_phones", "connect_battery", "connect_ring", "connect_media", "connect_send_link", "connect_send_text",
})

UNSUPPORTED = frozenset({
    # seeing and controlling the screen: needs the Screen Recording and Accessibility permissions and its own code
    "describe_screen", "screen_look", "screen_point_click", "screen_elements", "screen_act", "read_window", "list_windows",
    "active_window", "window_action", "minimize_all_windows", "click_element", "pointer_click", "type_text", "press_shortcut",
    "scroll_window", "guide_point", "guide_circle", "guide_arrow", "guide_highlight", "guide_clear",
    # Iris's own Chrome window
    "browser_open", "browser_navigate", "browser_read", "browser_click", "browser_type", "browser_press", "browser_screenshot",
    "browser_tabs", "play_on_youtube", "youtube_control",
    # Windows or NVIDIA only
    "open_windows_settings", "lock_computer", "schedule_power_action", "cancel_shutdown", "gpu_metrics", "run_shell",
    "claude_code_activity", "claude_code_send", "claude_code_start", "open_claude_code_window", "whatsapp_pc_call", "teams_call",
    # an Android phone on a USB cable (adb)
    "android_call", "android_device_info", "android_devices", "android_install_apk", "android_key", "android_launch_app",
    "android_list_apps", "android_mirror", "android_open_page", "android_prepare_call", "android_pull_file", "android_push_file",
    "android_screenshot", "android_sms_draft", "android_swipe", "android_tap", "android_type_text", "android_whatsapp_draft",
    "whatsapp_phone_call",
    # files to and from a phone: closed until the rules for what is private know macOS (connect_files.py)
    "connect_send_file",
})


def refusal(name):
    """Why this tool cannot run on this system, or "" (always "" on Windows and Linux)."""
    if sys.platform == "darwin" and name in UNSUPPORTED:
        return f"{name} is not available on macOS yet"
    return ""
