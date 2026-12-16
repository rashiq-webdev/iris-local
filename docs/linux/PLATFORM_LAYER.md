# Platform layer (desktop automation)

Package `jarvis_core/desktop_platform/`. One set of small interfaces (capture, elements, input, clipboard, system controls) so
Windows and Linux tools can share callers. `get_platform()` picks the adapter from `sys.platform`.

| Platform | Adapter | State |
|---|---|---|
| Windows | `windows.py` | Wraps `tools_misc.grab_screen`, `remote_screen`, `tools_desktop`, `connect_clipboard`, `tools_system` unchanged (lazy imports) |
| Linux | `linux.py` | Fail-closed stubs. Flags (default off, `state.DEFAULTS`): `linux_capture` (capture), `linux_a11y` (elements), `linux_input` (input, clipboard, system). Flag off or on, calls raise `NotAvailableHere` until a real backend exists |
| other | `unsupported.py` | Everything refuses |

Call site routed through the layer so far: `tools_misc.capture_png` (screen for the local vision model). On Windows it
still ends in `grab_screen()`. Next: X11 capture, AT-SPI elements, uinput/XTest input, Wayland portals; each replaces one
stub behind its flag. Tests: `tests/test_platform_layer.py`.
