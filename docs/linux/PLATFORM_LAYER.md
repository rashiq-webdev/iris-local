# Platform layer (desktop automation)

Package `jarvis_core/desktop_platform/`. One set of small interfaces (capture, elements, input, clipboard, system controls) so
Windows and Linux tools can share callers. `get_platform()` picks the adapter from `sys.platform`.

| Platform | Adapter | State |
|---|---|---|
| Windows | `windows.py` | Wraps `tools_misc.grab_screen`, `remote_screen`, `tools_desktop`, `connect_clipboard`, `tools_system` unchanged (lazy imports) |
| Linux | `linux.py` | Flags (default off, `state.DEFAULTS`): `linux_capture`, `linux_input`, `linux_a11y`. **X11 capture and pointer/keyboard input are real** (`x11.py` over ctypes `xlib.py`, see below). Elements use AT-SPI (`atspi.py`) when `linux_a11y` is on; clipboard and system controls are still fail-closed stubs. Wayland refuses honestly unless the experimental flag `linux_wayland` is on, which uses xdg-desktop-portal (`portal.py`, `wayland.py`, `WAYLAND_DESIGN.md`; not verified on a real compositor) |
| other | `unsupported.py` | Everything refuses |

Call site routed through the layer so far: `tools_misc.capture_png` (screen for the local vision model). On Windows it
still ends in `grab_screen()`. Next: X11 capture, AT-SPI elements, uinput/XTest input, Wayland portals; each replaces one
stub behind its flag. Tests: `tests/test_platform_layer.py`.

## Linux Elements (AT-SPI), flag `linux_a11y`

`atspi.AtspiElements` implements `elements`, `list_windows` and `act` over a small `Source`; `atspi_dbus.DbusSource` is the
real one (optional `jeepney`, MIT; absent => NotAvailableHere). Lists actionable elements of the active window (numbered,
role, name, bounds). Password fields (AT-SPI role 40 or a role name containing "password") are never listed, read or walked
into, and no Text call is ever made while listing. `act` re-reads the element and refuses unless role, name and geometry match,
then uses Action.DoAction (press-like names only) or Component.GrabFocus + EditableText.InsertText: no pointer, no keyboard.
Double/right click and "submit" (Enter) raise NotAvailableHere until the `linux_input` backend exists. Any D-Bus failure raises
NotAvailableHere. Tests: `tests/test_linux_atspi.py` (fake registry, scripted D-Bus). Evidence: unit tests on Windows and WSL;
against a real WSLg accessibility bus only connect + empty registry was seen (no GUI app was running).

## X11 backends (flags `linux_capture`, `linux_input`)
- Libraries via ctypes only: libX11, libXtst, libXrandr (no Python dependencies; Pillow is already a dependency). Connects lazily on first use, one shared connection.
- Capture: `grab(monitor=None)` returns an RGB PIL image of all monitors (bounding box of the RandR outputs; root window if RandR reports none) or one monitor (index or `"primary"`). Also `monitors()`, `primary_monitor()`, `virtual_screen()`.
- Input: coordinates are fractions 0..1 of the whole desktop, as in the Windows remote control. `pointer`: move, move_by, click, double, right, scroll, down, up (a held button is released after 10 s). `type_text`: Latin-1 and Unicode keysyms (unmapped characters use a scratch keycode); `hotkey`: chords like `ctrl+shift+t`, modifiers always released; `ctrl+alt+delete` refused. A `window` argument must match the focused window title (EWMH), else refused.
- Safety: `UserGuard` refuses (raises `UserActive`, a ValueError) while the user holds Shift/Ctrl/Alt/Super, a mouse button or any key, or moved the pointer since Iris last placed it (polling XQueryPointer/XQueryKeymap per action; XInput2 raw events not used). `state.paused()` stops everything except releasing a held button.
- Wayland and no-DISPLAY sessions refuse with `NotAvailableHere`.
- Tests: `tests/test_linux_x11.py` (fakes, runs everywhere), `tests/test_linux_x11_xvfb.py` (private Xvfb `:77`, skipped without Xvfb).
- Measured (WSL2, Xvfb 1920x1080x24, XGetImage + PIL, no GPU): about 6 ms per frame. No Rust crate needed for X11 capture; real GPU-backed servers are not measured.
