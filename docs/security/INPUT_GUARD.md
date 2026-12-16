# Input guard and instant screen commands

Windows PC only. Code: `jarvis_core/input_watch.py`, `jarvis_core/router.py`, `jarvis_core/tools_desktop.py`.

## Input guard

A listen-only low-level keyboard and mouse hook inside the Iris server. It never blocks or changes input.

| You do | While | What happens |
|---|---|---|
| Press Esc twice within 1 s | a request is running | that request stops (approvals declined, running commands killed); Iris keeps listening |
| Press a key (not just Ctrl/Shift/Alt/Win), click, or turn the wheel | Iris is typing or clicking | the request stops |
| Move the mouse (3 movement events within 0.25 s) | Iris is typing or clicking | the request stops |

Input that Windows marks as injected is ignored (flags `LLKHF_INJECTED` and `LLMHF_INJECTED`): Iris's own typing,
and the phone's remote control, never stop a request. A side effect: input from another injecting program
(a remote-desktop client, AutoHotkey) also does not count. Pressing Esc twice is a stop, not the emergency stop:
use Ctrl+Alt+Shift+J, the tray item or "stop everything" to pause Iris completely.

Turn off with the setting `input_guard: false`. If the hooks cannot be installed the server still starts and says so
on its error output. The decision logic (`Arbiter`) is separate from the Windows code and unit-tested.

## Instant commands

Whole, simple requests skip the model (see the router's rules). With a window in front:
"scroll down", "scroll up 5", "scroll down a bit", "page down", "next tab", "previous tab", "zoom in", "zoom out",
"press ctrl+t" (any shortcut `press_shortcut` allows), and "again", "once more" or "a little more" within 15 seconds of
a scroll made this way. Anything longer than a simple request, or with a second clause, goes to the model.
Shells, consoles and password prompts are still refused by the tools themselves.

## Password boxes and changed controls

`screen_elements` skips password boxes (UI Automation `IsPassword`), `read_window` does not read their text, and
`screen_act` refuses them. Before it clicks a numbered control it reads the control again: if its type or name is not
what `screen_elements` listed, it stops and asks for a new listing. Not covered: `type_text` types into whatever field
has focus, which could be a password box that is already focused.
