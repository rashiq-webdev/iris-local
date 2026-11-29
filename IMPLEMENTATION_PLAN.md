# Implementation plan

Goal: the master prompt's local Jarvis, built on the existing local-jarvis integration with OpenJarvis 1.0.4,
keeping inference local and the dedicated Ollama (11436) and ADB (5038) listeners.

## Done in this pass

1. Permission broker on OpenJarvis's `before_tool_call` hook, with modes, channels, grants and audit.
2. Structured tools: system, desktop (UI Automation), files/documents, dev/terminal, Android, internet calls,
   web, memory, reminders/watches, models, screen vision.
3. Keyword tool routing for the 9B model, engine hardening (cold load, tool-parser fallback).
4. Dashboard with Tasks, Memory and Security tabs; global emergency hotkey; extended tray.
5. Background monitor extended to repeating reminders, watches and Windows toasts.
6. Talk-to-Jarvis voice calls from the phone over Tailscale (localhost server + `tailscale serve`).
7. Tests (unit, e2e natural language, smoke) and documentation.

## Next, in priority order

1. You: start the monitor (`monitor.ps1 Start`), install Tailscale and enable remote calls, connect the phone,
   run a live microphone session (English, Tamil, wake word).
2. Browser automation with a dedicated Playwright profile (tabs, forms with approval of the submitted values).
3. Download/folder watches and development build watches in the monitor.
4. Skill manager (list/validate/enable local skills; inspect-before-install for external ones).
5. Resumable multi-step task records and a Tasks history of agent runs.
6. openWakeWord and Piper evaluation for better wake-word and English voice quality.
7. Optional React dashboard if the Tk dashboard proves limiting.
