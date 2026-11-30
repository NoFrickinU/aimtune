"""Check whether Razer Synapse is running (reads the normal process list only)."""
import ctypes
import ctypes.wintypes as wt

SYNAPSE_EXES = {"razerappengine.exe", "razer synapse 3.exe", "razer synapse.exe",
                "razer synapse service.exe", "razercentralservice.exe"}


class _PE32(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p), ("th32ModuleID", wt.DWORD),
                ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
                ("szExeFile", ctypes.c_wchar * 260)]


def process_names():
    """{pid: exe name} from a Toolhelp snapshot (no process handles opened)."""
    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
    k32.Process32FirstW.argtypes = k32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(_PE32)]
    k32.CloseHandle.argtypes = [wt.HANDLE]
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)
    out = {}
    if not snap or snap == wt.HANDLE(-1).value:
        return out
    e = _PE32()
    e.dwSize = ctypes.sizeof(_PE32)
    ok = k32.Process32FirstW(snap, ctypes.byref(e))
    while ok:
        out[e.th32ProcessID] = e.szExeFile
        ok = k32.Process32NextW(snap, ctypes.byref(e))
    k32.CloseHandle(snap)
    return out


def synapse_running():
    try:
        return any(n.lower() in SYNAPSE_EXES for n in process_names().values())
    except Exception:
        return False
