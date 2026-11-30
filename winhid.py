"""Minimal HID feature-report access using Windows' built-in hid.dll/setupapi.dll.

No third-party packages and nothing to compile. Same small API as the
'hidapi' package: enumerate(vid) and device().open_path / send_feature_report /
get_feature_report / close.
"""
import ctypes
import ctypes.wintypes as wt
import re

_hid = ctypes.WinDLL("hid", use_last_error=True)
_setup = ctypes.WinDLL("setupapi", use_last_error=True)
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD), ("Data4", ctypes.c_ubyte * 8)]


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("InterfaceClassGuid", GUID), ("Flags", wt.DWORD),
                ("Reserved", ctypes.c_void_p)]


class HIDD_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Size", wt.ULONG), ("VendorID", wt.USHORT), ("ProductID", wt.USHORT),
                ("VersionNumber", wt.USHORT)]


class HIDP_CAPS(ctypes.Structure):
    _fields_ = [("Usage", wt.USHORT), ("UsagePage", wt.USHORT), ("InputReportByteLength", wt.USHORT),
                ("OutputReportByteLength", wt.USHORT), ("FeatureReportByteLength", wt.USHORT),
                ("Reserved", wt.USHORT * 17), ("Counts", wt.USHORT * 10)]


INVALID = ctypes.c_void_p(-1).value
GENERIC_RW = 0x80000000 | 0x40000000
SHARE_RW = 0x1 | 0x2
OPEN_EXISTING = 3

_setup.SetupDiGetClassDevsW.restype = ctypes.c_void_p
_setup.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), wt.LPCWSTR, wt.HWND, wt.DWORD]
_setup.SetupDiEnumDeviceInterfaces.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(GUID),
                                               wt.DWORD, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)]
_setup.SetupDiGetDeviceInterfaceDetailW.argtypes = [ctypes.c_void_p, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA),
                                                    ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD),
                                                    ctypes.c_void_p]
_setup.SetupDiDestroyDeviceInfoList.argtypes = [ctypes.c_void_p]
_k32.CreateFileW.restype = ctypes.c_void_p
_k32.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD, ctypes.c_void_p]
_k32.CloseHandle.argtypes = [ctypes.c_void_p]
_hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(GUID)]
_hid.HidD_GetAttributes.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDD_ATTRIBUTES)]
_hid.HidD_GetPreparsedData.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
_hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
_hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
_hid.HidD_SetFeature.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.ULONG]
_hid.HidD_GetFeature.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.ULONG]


def _open(path):
    h = _k32.CreateFileW(path, GENERIC_RW, SHARE_RW, None, OPEN_EXISTING, 0, None)
    if h in (None, INVALID):  # mice are owned by Windows; feature reports still work with 0 access
        h = _k32.CreateFileW(path, 0, SHARE_RW, None, OPEN_EXISTING, 0, None)
    return None if h in (None, INVALID) else h


def _paths():
    guid = GUID()
    _hid.HidD_GetHidGuid(ctypes.byref(guid))
    info = _setup.SetupDiGetClassDevsW(ctypes.byref(guid), None, None, 0x12)  # PRESENT | DEVICEINTERFACE
    if info in (None, INVALID):
        return []
    out, i = [], 0
    try:
        while True:
            d = SP_DEVICE_INTERFACE_DATA()
            d.cbSize = ctypes.sizeof(d)
            if not _setup.SetupDiEnumDeviceInterfaces(info, None, ctypes.byref(guid), i, ctypes.byref(d)):
                break
            i += 1
            need = wt.DWORD()
            _setup.SetupDiGetDeviceInterfaceDetailW(info, ctypes.byref(d), None, 0, ctypes.byref(need), None)
            buf = ctypes.create_string_buffer(need.value + 4)
            ctypes.cast(buf, ctypes.POINTER(wt.DWORD))[0] = 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6
            if _setup.SetupDiGetDeviceInterfaceDetailW(info, ctypes.byref(d), buf, need, None, None):
                out.append(ctypes.wstring_at(ctypes.addressof(buf) + 4))
    finally:
        _setup.SetupDiDestroyDeviceInfoList(info)
    return out


def _caps(h):
    caps, pp = HIDP_CAPS(), ctypes.c_void_p()
    if _hid.HidD_GetPreparsedData(h, ctypes.byref(pp)):
        _hid.HidP_GetCaps(pp, ctypes.byref(caps))
        _hid.HidD_FreePreparsedData(pp)
    return caps


def enumerate(vid):  # noqa: A001 - mirrors hidapi's name
    found = []
    for path in _paths():
        if f"vid_{vid:04x}" not in path.lower():
            continue
        h = _open(path)
        if not h:
            continue
        try:
            a = HIDD_ATTRIBUTES()
            a.Size = ctypes.sizeof(a)
            if not _hid.HidD_GetAttributes(h, ctypes.byref(a)):
                continue
            caps = _caps(h)
            m = re.search(r"&mi_([0-9a-f]{2})", path.lower())
            found.append({"path": path, "vendor_id": a.VendorID, "product_id": a.ProductID,
                          "interface_number": int(m.group(1), 16) if m else 0,
                          "usage_page": caps.UsagePage, "usage": caps.Usage,
                          "feature_len": caps.FeatureReportByteLength})
        finally:
            _k32.CloseHandle(h)
    return found


class device:  # noqa: N801 - mirrors hidapi's name
    def __init__(self):
        self.h = None
        self.flen = 0

    def open_path(self, path):
        self.h = _open(path)
        if not self.h:
            raise OSError(f"can't open {path} (error {ctypes.get_last_error()})")
        self.flen = _caps(self.h).FeatureReportByteLength

    def send_feature_report(self, data):
        data = bytes(data)
        if self.flen:  # Windows wants exactly the collection's feature report size
            data = data[:self.flen].ljust(self.flen, b"\0")
        buf = ctypes.create_string_buffer(data, len(data))
        if not _hid.HidD_SetFeature(self.h, buf, len(data)):
            raise OSError(f"HidD_SetFeature failed (error {ctypes.get_last_error()})")
        return len(data)

    def get_feature_report(self, report_id, length):
        length = self.flen or length
        buf = ctypes.create_string_buffer(length)
        buf[0] = report_id
        if not _hid.HidD_GetFeature(self.h, buf, length):
            raise OSError(f"HidD_GetFeature failed (error {ctypes.get_last_error()})")
        return list(buf.raw)

    def close(self):
        if self.h:
            _k32.CloseHandle(self.h)
            self.h = None
