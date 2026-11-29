---
name: daily-briefing
description: Daily briefing: today's date, PC health, today's reminders and whether Claude Code needs approval.
triggers: \bbriefing\b, \bbrief me\b, \b(?:daily|morning|today'?s) (?:brief|summary|rundown|update)\b
tools: system_overview, gpu_metrics, list_reminders, claude_code_activity, jarvis_status
exclusive: yes
---
Give a short, scannable daily briefing in four sections, in this order. Call each tool once; never guess values.
1. Date: today's date and weekday from your instructions (India time).
2. PC health: call system_overview for CPU, RAM and disks, and gpu_metrics for GPU temperature. Give CPU load, RAM used/total, free space per disk, and GPU temperature (plus CPU temperature only if the tool reports it). Flag anything worrying: disk under 10% free, RAM over 90%, GPU over 80 °C. If a value is unavailable, say "not available".
3. Reminders: call list_reminders and list only the ones due today (compare with today's date), with their times; repeating reminders count when they fall today. If none, say "No reminders today."
4. Claude Code: call claude_code_activity; if any session is in needs_you, say which project is waiting for approval or an answer. Then call jarvis_status and report the permission mode, whether Jarvis is paused, and the active grants in plain words. If nothing waits, say "Claude Code doesn't need you right now."
Keep it under about 12 lines. This skill only reads status: do not change settings, approve anything or start tasks; if the user wants to act on something, tell them what to ask for next.
