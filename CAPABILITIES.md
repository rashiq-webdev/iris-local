# Capabilities

Risk: **R** read · **Rt** routine · **C** consequential (approval) · **A** advanced mode + approval ·
**C/Rt** depends on arguments. Status: **PASS** verified on this PC · **UNIT** covered by unit tests only ·
**BLOCKED** needs hardware/setup not present · **NOT TESTED**.

| Capability | Tools | Risk | Status | Evidence / limits |
|---|---|---|---|---|
| Claude status | `claude_status_check` | R | PASS | Live endpoint check, e2e cases 1–2 |
| Claude monitoring + recovery alerts | monitor task, `add_watch claude_recovers` | – | UNIT | Task Scheduler blocked in the build session; start with `monitor.ps1 Start` |
| System metrics | `system_overview`, `gpu_metrics`, `disk_space`, `top_processes`, `network_status` | R | PASS | psutil + nvidia-smi measured values; e2e 6–7 |
| Volume/media, settings pages, lock | `media_key`, `open_windows_settings`, `lock_computer` | Rt | NOT TESTED | Uses Windows media keys / ms-settings URIs |
| Shutdown/restart | `schedule_power_action`, `cancel_shutdown` | C / Rt | UNIT | Delayed, cancellable |
| Open any installed app | `open_app`, `list_installed_apps` | Rt (shells A) | PASS | Start-menu AppIDs; new window verified; e2e 5 |
| Window management | `list_windows`, `active_window`, `window_action`, `minimize_all_windows` | R/Rt | PASS | minimize/restore/focus verified |
| Read/type/click/shortcut/scroll in apps | `read_window`, `type_text`, `click_element`, `press_shortcut`, `scroll_window` | R/Rt/C | PASS | Notepad: typed, read back, saved; protected windows refused |
| Open folders/documents | `open_path` | Rt | PASS | Executables/scripts refused |
| File search/read/documents | `search_files`, `read_document` (txt, PDF, DOCX, XLSX, PPTX) | R | PASS | e2e 8 |
| File create/copy/move/rename/zip | `write_file`, `copy_or_move`, `rename_path`, `create_folder`, `zip_*` | Rt / C | PASS (overwrite) | Approved overwrite ran via agent with backup; others unit-tested; Jarvis's own files and executable renames refused |
| Delete | `move_to_recycle_bin` | C | PASS | Denied without approval (e2e 15); approved run moved the file to the Recycle Bin |
| Organize, duplicates, disk usage | `organize_folder`, `find_duplicates`, `folder_usage` | R / C | UNIT | Preview first |
| Create Word/Excel/PowerPoint | `create_document` | Rt | NOT TESTED | python-docx/openpyxl/python-pptx |
| Dev commands | `run_dev_command`, `start_dev_process`, `dev_process_output`, `stop_dev_process`, `check_local_url` | R/Rt/C | UNIT | Inspection is read; tests/builds/scripts need approval or the `dev_execute` grant; secrets redacted. Not yet run against a real project |
| Arbitrary shell | `run_shell` | A | UNIT | Advanced mode only; never by voice |
| Web search / read pages / open site | `web_search`, `read_webpage`, `open_website` | R / Rt | PASS | DuckDuckGo, no key; SSRF + injection scan; e2e 9, 13 |
| Browser control (own Chrome) | `browser_open`, `browser_read`, `browser_click`, `browser_type`, `browser_press`, `browser_navigate`, `browser_tabs`, `browser_screenshot` | Rt / C | PASS | Playwright over a localhost CDP port; never types into password/card fields; Buy/Pay/Send/Submit need approval; always local brain |
| Coding help | `find_project`, `project_overview`, `code_search`, `read_code` | R | PASS | Live: overview of local-jarvis; local brain only |
| Prompt library | `save_prompt`, `list_prompts`, `get_prompt`, `delete_prompt` | R / Rt | PASS | Live: prompt-engineer skill wrote a Claude Code prompt (cloud, 13 s) |
| Research reports / email drafts | `save_report`, `draft_email` | Rt | UNIT / PASS | Live: sourced Python-release summary (17–21 s); drafts never send |
| Skills | `list_skills`, `learn_skill` | R / C | PASS / UNIT | Live: listed 5 skills; learning runs a Claude Code task after approval |
| Android discovery/info/apps/keys/settings | `android_*` | R/Rt | BLOCKED | Phone not connected during this session (e2e 3 reported correctly) |
| Android taps/swipes/text/screenshot/APK | `android_tap`, `android_swipe`, `android_type_text`, `android_screenshot`, `android_install_apk` | C | UNIT | Quoting tests |
| SMS / WhatsApp drafts | `android_sms_draft`, `android_whatsapp_draft` | Rt | UNIT | Opens drafts; never sends |
| Phone calls | `android_prepare_call`, `android_call`, `make_call.py` | R / C | PASS (dry run) | Dry runs pass; samples blocked; real call needs approval |
| Internet calls | `whatsapp_phone_call`, `whatsapp_pc_call`, `join_meeting`, `teams_call` | C | UNIT | Denied without approval (live); WhatsApp Desktop not installed |
| Live PC status, activity feed, controls, screen view, tap-to-approve on the call page | `/live`, `/control`, `/screen`, `/approve`, `/text` | phone | PASS | Tested through the tailnet address: overwrite approved by tap, PNG snapshot, volume keys |
| Holographic HUD (PC window + phone) | `dashboard.py` (pywebview/WebView2), `voice_call.html`, three.js 0.170.0 vendored | – | PASS | Desktop smoke test; rendered and inspected at 1440 px and 520 px. Classic Tk dashboard kept as Settings |
| Jarvis calls you (push) | `jarvis_push.py`, `static/sw.js`, `/push/*` | – | UNIT | Encryption verified offline (payload unreadable); triggers/dedupe/watcher unit-tested. Real delivery needs you to tap Enable calls on the phone |
| Live screen view, keep awake, lock indicator on the call page | `/screen?live=1`, `keep_awake_on/off`, `is_locked` | phone | PASS | 10/6/5 fps (fast/balanced/sharp) via the tailnet address from this PC; execution-state flags 0x3 on, 0x0 off. Unlocking a locked PC is not possible by design |
| Send instructions to Claude Code | `claude_code_send` + Stop-hook inbox / `claude --bg --resume` | C (tap) | PASS (live-session path) | Model picked the tool from "Ask Claude to continue the work"; card showed target and message; approved message reached the session inbox; hook delivery verified by pipe test. Idle-session background continuation unit-tested only (not run live, it would start a real agent) |
| Claude Code activity on the call | `claude_code_activity`, hooks → `claude_code_hook.py` | R | PASS | Hooks live in this session; needs-you alert tested with a synthetic session |
| Talk to Jarvis by phone | `voice_call_server.py` via Tailscale | voice | PASS (local) | Live turn 6.4 s; pythonw Start/Stop verified; Tailscale not installed, so the tailnet path is NOT TESTED |
| Voice on PC | `--voice`, wake word, Tamil | voice | PASS (synthetic) | voice.ps1 SelfTest, WakeSelfTest and mic Probe pass; live spoken accuracy NOT TESTED |
| Screen understanding | `describe_screen` | C (grantable) | PASS | Approved via agent; described the visible Chrome tab correctly; image not saved |
| Memory | `remember_preference`, `list_memories`, `forget_memory` | Rt/R | PASS | e2e 11–12; export/disable in dashboard |
| Reminders and watches | `add_reminder`, `list_reminders`, `delete_reminder`, `add_watch`, `delete_watch` | Rt | PASS | Repeating reminders; e2e 10; toast verified |
| Models | `local_models`, `unload_model`, `model.ps1` | R/Rt | PASS | Benchmarked |
| Emergency stop | dashboard, tray, hotkey, CLI, voice, call | – | PASS | e2e "Stop everything"; call `/stop` |
