r'''Count a process's open handles by object type (Event, Thread, Section, File, ...), to see WHAT leaks.

    python scripts/handle_types.py PID            # one snapshot
    from handle_types import snapshot             # snapshot(pid) -> {type name: count}

Uses NtQuerySystemInformation(SystemExtendedHandleInformation) and DuplicateHandle into this process: read-only
diagnostics for processes of the same user. Never touches a handle of another process beyond duplicating it for naming.
'''
import ctypes
from ctypes import wintypes
import sys

ntdll, kernel32 = ctypes.windll.ntdll, ctypes.windll.kernel32
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.GetCurrentProcess.restype = wintypes.HANDLE
kernel32.DuplicateHandle.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.HANDLE),
                                     wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
ntdll.NtQueryObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p]


class Entry(ctypes.Structure):
    _fields_ = [("Object", ctypes.c_void_p), ("Pid", ctypes.c_size_t), ("Handle", ctypes.c_size_t),
                ("Access", ctypes.c_ulong), ("Creator", ctypes.c_ushort), ("TypeIndex", ctypes.c_ushort),
                ("Attributes", ctypes.c_ulong), ("Reserved", ctypes.c_ulong)]


class UnicodeString(ctypes.Structure):
    _fields_ = [("Length", ctypes.c_ushort), ("MaximumLength", ctypes.c_ushort), ("Buffer", ctypes.c_void_p)]


def entries(pid):
    size = 1 << 22
    while True:
        buffer = ctypes.create_string_buffer(size)
        needed = ctypes.c_ulong()
        status = ntdll.NtQuerySystemInformation(64, buffer, size, ctypes.byref(needed))
        if status == 0:
            break
        size = max(size * 2, needed.value + (1 << 20))
    count = ctypes.c_size_t.from_buffer(buffer).value
    base = ctypes.addressof(buffer) + 16
    for index in range(count):
        entry = Entry.from_address(base + index * ctypes.sizeof(Entry))
        if entry.Pid == pid:
            yield entry.Handle, entry.TypeIndex


def snapshot(pid):
    process = kernel32.OpenProcess(0x40, False, pid)  # PROCESS_DUP_HANDLE
    if not process:
        raise OSError(f"cannot open process {pid}")
    names, counts = {}, {}
    try:
        for handle, type_index in entries(pid):
            if type_index not in names:
                copy = wintypes.HANDLE()
                if kernel32.DuplicateHandle(process, handle, kernel32.GetCurrentProcess(), ctypes.byref(copy), 0, False, 2):
                    out = ctypes.create_string_buffer(1024)
                    if ntdll.NtQueryObject(copy, 2, out, 1024, None) == 0:
                        text = UnicodeString.from_buffer(out)
                        names[type_index] = ctypes.wstring_at(text.Buffer, text.Length // 2)
                    kernel32.CloseHandle(copy)
            name = names.get(type_index, f"type{type_index}")
            counts[name] = counts.get(name, 0) + 1
    finally:
        kernel32.CloseHandle(process)
    return counts


if __name__ == "__main__":
    for name, count in sorted(snapshot(int(sys.argv[1])).items(), key=lambda kv: -kv[1]):
        print(f"{count:6d}  {name}")
