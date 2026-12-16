"""Windows adapter: wraps today's code unchanged. Every import is lazy and every call resolves the wrapped function when it
runs, so behaviour (and test patches of the wrapped functions) stay exactly as before."""
from .base import Capture, Clipboard, Elements, Input, Platform, SystemControls


class WindowsCapture(Capture):
    def grab(self):
        from .. import tools_misc
        return tools_misc.grab_screen()

    def virtual_screen(self):
        from .. import remote_screen
        return remote_screen.virtual_screen()


class WindowsElements(Elements):
    def list_windows(self, filter=""):
        from .. import tools_desktop
        return tools_desktop.list_windows(filter)

    def elements(self, window="", contains=""):
        from .. import tools_desktop
        return tools_desktop.screen_elements(window, contains)


class WindowsInput(Input):
    def pointer(self, action, x=None, y=None, **options):
        from .. import remote_screen
        return remote_screen.do_input(action, x=x, y=y, **options)

    def type_text(self, window, text, submit=False):
        from .. import tools_desktop
        return tools_desktop.type_text(window, text, submit)

    def hotkey(self, window, keys):
        from .. import tools_desktop
        return tools_desktop.hotkey(window, keys)


class WindowsClipboard(Clipboard):
    def read(self):
        from .. import connect_clipboard
        return connect_clipboard.read_pc()

    def write(self, text):
        from .. import connect_clipboard
        return connect_clipboard.write_pc(text)


class WindowsSystem(SystemControls):
    def press_media(self, key, times=1):
        from .. import tools_system
        return tools_system.press_media(key, times)

    def lock(self):
        from .. import tools_system
        return tools_system.lock_computer()

    def power(self, action, delay_seconds=60):
        from .. import tools_system
        return tools_system.power(action, delay_seconds)

    def cancel_power(self):
        from .. import tools_system
        return tools_system.cancel_shutdown()


def build():
    platform = Platform(WindowsCapture(), WindowsElements(), WindowsInput(), WindowsClipboard(), WindowsSystem())
    platform.name = "windows"
    return platform
