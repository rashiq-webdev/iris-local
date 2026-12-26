"""Track one managed process tree for cancellation: a Windows job object, or on Linux/macOS the process group."""
import ctypes
import os
import signal
import sys

if sys.platform == "win32":
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)

    class ProcessTree:
        def __init__(self, process):
            self.process = process
            self.handle = kernel.CreateJobObjectW(None, None)
            if not self.handle:
                raise ctypes.WinError(ctypes.get_last_error())
            if not kernel.AssignProcessToJobObject(self.handle, int(process._handle)):
                error = ctypes.WinError(ctypes.get_last_error())
                self.close()
                raise error

        def cancel(self):
            if self.handle and not kernel.TerminateJobObject(self.handle, 1):
                raise ctypes.WinError(ctypes.get_last_error())

        def close(self):
            if self.handle:
                kernel.CloseHandle(self.handle)
                self.handle = None
else:
    class ProcessTree:
        """The child must have been started with start_new_session=True: it then leads its own process group."""

        def __init__(self, process):
            self.process = process
            self.handle = process.pid
            try:
                if os.getpgid(process.pid) != process.pid:
                    raise OSError("the command was not started in its own process group")
            except ProcessLookupError:
                pass  # already finished

        def cancel(self):
            if self.handle:
                try:
                    os.killpg(self.handle, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                except PermissionError:
                    if sys.platform != "darwin":  # a Mac says this, not "no such process", for a group that has just ended
                        raise

        def close(self):
            self.handle = None
