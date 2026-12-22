"""Minimal, dependency-free HID access for Windows (ctypes).

Only the pieces this project needs: enumerate HID collections, open/read/write
input, output and feature reports, and read the standard HID battery usage.
"""
from __future__ import annotations

import ctypes
from ctypes import (
    POINTER, Structure, byref, c_ubyte, c_ulong, c_void_p, c_wchar, c_wchar_p,
    sizeof, cast,
)
from ctypes import wintypes as W
from ctypes.wintypes import BOOL, DWORD, LONG, ULONG, USHORT, WORD

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
hid = ctypes.WinDLL("hid", use_last_error=True)
setupapi = ctypes.WinDLL("setupapi", use_last_error=True)


class GUID(Structure):
    _fields_ = [("Data1", DWORD), ("Data2", WORD), ("Data3", WORD),
                ("Data4", c_ubyte * 8)]


class SP_DEVICE_INTERFACE_DATA(Structure):
    _fields_ = [("cbSize", DWORD), ("InterfaceClassGuid", GUID),
                ("Flags", DWORD), ("Reserved", POINTER(ULONG))]


class SP_DEVICE_INTERFACE_DETAIL_DATA_W(Structure):
    _fields_ = [("cbSize", DWORD), ("DevicePath", c_wchar * 1024)]


class HIDD_ATTRIBUTES(Structure):
    _fields_ = [("Size", DWORD), ("VendorID", WORD), ("ProductID", WORD),
                ("VersionNumber", WORD)]


class HIDP_CAPS(Structure):
    _fields_ = [
        ("Usage", WORD), ("UsagePage", WORD),
        ("InputReportByteLength", WORD), ("OutputReportByteLength", WORD),
        ("FeatureReportByteLength", WORD), ("Reserved", WORD * 17),
        ("NumberLinkCollectionNodes", WORD),
        ("NumberInputButtonCaps", WORD), ("NumberInputValueCaps", WORD),
        ("NumberInputDataIndices", WORD),
        ("NumberOutputButtonCaps", WORD), ("NumberOutputValueCaps", WORD),
        ("NumberOutputDataIndices", WORD),
        ("NumberFeatureButtonCaps", WORD), ("NumberFeatureValueCaps", WORD),
        ("NumberFeatureDataIndices", WORD),
    ]


class HIDP_LINK_COLLECTION_NODE(Structure):
    _fields_ = [("LinkCollection", USHORT), ("Parent", USHORT),
                ("NumberOfChildren", USHORT), ("NextSibling", USHORT),
                ("FirstChild", USHORT), ("CollectionType", c_ubyte),
                ("_pad", c_ubyte * 3), ("UserContext", POINTER(ULONG))]


class HIDP_VALUE_CAPS(Structure):
    _fields_ = [
        ("UsagePage", USHORT), ("ReportID", c_ubyte), ("IsAlias", c_ubyte),
        ("BitField", USHORT), ("LinkCollection", USHORT),
        ("LinkUsage", USHORT), ("LinkUsagePage", USHORT),
        ("IsRange", c_ubyte), ("IsStringRange", c_ubyte),
        ("IsDesignatorRange", c_ubyte), ("IsAbsolute", c_ubyte),
        ("HasNull", c_ubyte), ("Reserved", c_ubyte),
        ("BitSize", USHORT), ("ReportCount", USHORT),
        ("Reserved2", USHORT * 5),
        ("UnitsExp", ULONG), ("Units", ULONG),
        ("LogicalMin", LONG), ("LogicalMax", LONG),
        ("PhysicalMin", LONG), ("PhysicalMax", LONG),
        ("_u", ULONG * 16),
    ]


def _decl():
    setupapi.SetupDiGetClassDevsW.argtypes = [POINTER(GUID), c_wchar_p, c_void_p, DWORD]
    setupapi.SetupDiGetClassDevsW.restype = c_void_p
    setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
        c_void_p, c_void_p, POINTER(GUID), DWORD, POINTER(SP_DEVICE_INTERFACE_DATA)]
    setupapi.SetupDiEnumDeviceInterfaces.restype = BOOL
    setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
        c_void_p, POINTER(SP_DEVICE_INTERFACE_DATA),
        POINTER(SP_DEVICE_INTERFACE_DETAIL_DATA_W), DWORD, POINTER(DWORD), c_void_p]
    setupapi.SetupDiGetDeviceInterfaceDetailW.restype = BOOL
    setupapi.SetupDiDestroyDeviceInfoList.argtypes = [c_void_p]

    hid.HidD_GetHidGuid.argtypes = [POINTER(GUID)]
    hid.HidD_GetAttributes.argtypes = [c_void_p, POINTER(HIDD_ATTRIBUTES)]
    hid.HidD_GetAttributes.restype = BOOL
    hid.HidD_GetPreparsedData.argtypes = [c_void_p, POINTER(c_void_p)]
    hid.HidD_GetPreparsedData.restype = BOOL
    hid.HidD_FreePreparsedData.argtypes = [c_void_p]
    hid.HidP_GetCaps.argtypes = [c_void_p, POINTER(HIDP_CAPS)]
    hid.HidP_GetCaps.restype = LONG
    hid.HidD_GetFeature.argtypes = [c_void_p, c_void_p, ULONG]
    hid.HidD_GetFeature.restype = BOOL
    hid.HidD_SetFeature.argtypes = [c_void_p, c_void_p, ULONG]
    hid.HidD_SetFeature.restype = BOOL
    hid.HidD_GetInputReport.argtypes = [c_void_p, c_void_p, ULONG]
    hid.HidD_GetInputReport.restype = BOOL
    for fn in ("HidD_GetProductString", "HidD_GetManufacturerString",
               "HidD_GetSerialNumberString"):
        getattr(hid, fn).argtypes = [c_void_p, c_void_p, ULONG]
        getattr(hid, fn).restype = BOOL

    k32.CreateFileW.argtypes = [c_wchar_p, DWORD, DWORD, c_void_p, DWORD, DWORD, c_void_p]
    k32.CreateFileW.restype = c_void_p
    k32.CloseHandle.argtypes = [c_void_p]
    k32.CloseHandle.restype = BOOL
    k32.ReadFile.argtypes = [c_void_p, c_void_p, DWORD, POINTER(DWORD), c_void_p]
    k32.ReadFile.restype = BOOL
    k32.WriteFile.argtypes = [c_void_p, c_void_p, DWORD, POINTER(DWORD), c_void_p]
    k32.WriteFile.restype = BOOL
    k32.CreateEventW.argtypes = [c_void_p, BOOL, BOOL, c_wchar_p]
    k32.CreateEventW.restype = c_void_p
    k32.ResetEvent.argtypes = [c_void_p]
    k32.WaitForSingleObject.argtypes = [c_void_p, DWORD]
    k32.GetOverlappedResult.argtypes = [c_void_p, c_void_p, POINTER(DWORD), BOOL]
    k32.GetOverlappedResult.restype = BOOL
    k32.CancelIoEx.argtypes = [c_void_p, c_void_p]
    k32.CancelIoEx.restype = BOOL


_decl()

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_FLAG_OVERLAPPED = 0x40000000
INVALID_HANDLE = 0xFFFFFFFFFFFFFFFF
ERROR_IO_PENDING = 997
ERROR_NOT_FOUND = 1168        # CancelIoEx: the request has already finished
DIGCF_PRESENT = 0x02
DIGCF_DEVICEINTERFACE = 0x10


class OVERLAPPED(Structure):
    _fields_ = [("Internal", c_void_p), ("InternalHigh", c_void_p),
                ("Offset", DWORD), ("OffsetHigh", DWORD), ("hEvent", c_void_p)]


def _wstr(h, fn):
    b = (c_wchar * 256)()
    if getattr(hid, fn)(h, b, sizeof(b)) and b.value:
        return b.value
    return ""


def _open(path, access, flags=0):
    h = k32.CreateFileW(path, access, 3, None, 3, flags, None)
    if not h or h == INVALID_HANDLE:
        return None
    return h


def enumerate_hid():
    """Return a list of dicts for every present HID interface."""
    g = GUID()
    hid.HidD_GetHidGuid(byref(g))
    hdev = setupapi.SetupDiGetClassDevsW(byref(g), None, None,
                                         DIGCF_PRESENT | DIGCF_DEVICEINTERFACE)
    if not hdev or hdev == INVALID_HANDLE:
        return []
    out = []
    i = 0
    try:
        while True:
            did = SP_DEVICE_INTERFACE_DATA()
            did.cbSize = sizeof(did)
            if not setupapi.SetupDiEnumDeviceInterfaces(hdev, None, byref(g), i, byref(did)):
                break
            need = DWORD(0)
            setupapi.SetupDiGetDeviceInterfaceDetailW(hdev, byref(did), None, 0, byref(need), None)
            if not need.value:
                i += 1
                continue
            det = SP_DEVICE_INTERFACE_DETAIL_DATA_W()
            det.cbSize = 8 if sizeof(c_void_p) == 8 else 6
            ok = setupapi.SetupDiGetDeviceInterfaceDetailW(
                hdev, byref(did), byref(det), need.value, byref(need), None)
            if not ok:
                i += 1
                continue
            path = det.DevicePath
            rec = {"path": path, "vid": 0, "pid": 0, "version": 0,
                   "product": "", "manufacturer": "", "serial": "",
                   "input_len": 0, "output_len": 0, "feature_len": 0,
                   "usage_page": 0, "usage": 0, "value_caps": []}
            h = _open(path, 0)
            if h:
                a = HIDD_ATTRIBUTES()
                a.Size = sizeof(a)
                if hid.HidD_GetAttributes(h, byref(a)):
                    rec.update(vid=a.VendorID, pid=a.ProductID, version=a.VersionNumber)
                rec["product"] = _wstr(h, "HidD_GetProductString")
                rec["manufacturer"] = _wstr(h, "HidD_GetManufacturerString")
                rec["serial"] = _wstr(h, "HidD_GetSerialNumberString")
                pp = c_void_p()
                if hid.HidD_GetPreparsedData(h, byref(pp)) and pp:
                    caps = HIDP_CAPS()
                    if hid.HidP_GetCaps(pp, byref(caps)) == 0x110000:
                        rec.update(usage_page=caps.UsagePage, usage=caps.Usage,
                                   input_len=caps.InputReportByteLength,
                                   output_len=caps.OutputReportByteLength,
                                   feature_len=caps.FeatureReportByteLength)
                    hid.HidD_FreePreparsedData(pp)
                k32.CloseHandle(h)
            out.append(rec)
            i += 1
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(hdev)
    return out


class HidDevice:
    """A HID collection opened with one synchronous handle and one overlapped read handle."""

    # How long to wait for the kernel to confirm a timed-out read really is
    # finished before we give up on the handle.
    CANCEL_TIMEOUT_MS = 2000

    def __init__(self, path, write=True):
        self.path = path
        self.hw = _open(path, GENERIC_READ | GENERIC_WRITE) if write else None
        if not self.hw:
            self.hw = _open(path, GENERIC_READ)
        self.hr = _open(path, GENERIC_READ, FILE_FLAG_OVERLAPPED)
        self._event = None
        # Buffers whose I/O could not be confirmed as finished.  They must
        # stay alive: the driver may still write into them.
        self._stuck = []
        self._read_broken = False
        # Win32 error from the last write_output(); 0 means success.  Callers
        # use it to tell "this collection cannot be written" (1/87) from
        # "the device is not ready right now" (31/1167, e.g. after resume).
        self.last_error = 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def close(self):
        # A still-pending read must not have its OVERLAPPED (and its event)
        # freed underneath the driver, so give those requests one last chance
        # to come back before the handles go away.
        for _ov, _buf, ev in self._stuck:
            try:
                k32.WaitForSingleObject(ev, 1000)
            except Exception:
                pass
        if self._event:
            k32.CloseHandle(self._event)
            self._event = None
        for attr in ("hw", "hr"):
            h = getattr(self, attr, None)
            if h:
                k32.CloseHandle(h)
                setattr(self, attr, None)

    # -- reports -------------------------------------------------------
    def write_output(self, data):
        if not self.hw:
            self.last_error = 6          # ERROR_INVALID_HANDLE
            return False
        buf = (c_ubyte * len(data))(*data)
        got = DWORD(0)
        ctypes.set_last_error(0)
        ok = k32.WriteFile(self.hw, buf, len(data), byref(got), None)
        if not ok:
            self.last_error = ctypes.get_last_error()
            return False
        self.last_error = 0
        return got.value == len(data)

    def read_input(self, size, timeout_ms=300):
        if not self.hr or self._read_broken:
            return None
        if not self._event:
            self._event = k32.CreateEventW(None, True, False, None)
            if not self._event:
                return None
        ev = self._event
        ov = OVERLAPPED()
        ov.hEvent = ev
        buf = (c_ubyte * size)()
        got = DWORD(0)
        k32.ResetEvent(ev)
        ok = k32.ReadFile(self.hr, buf, size, byref(got), byref(ov))
        if ok:
            # Completed synchronously; the event is not used.
            return bytes(buf[:got.value]) if got.value else None
        if ctypes.get_last_error() != ERROR_IO_PENDING:
            return None
        if k32.WaitForSingleObject(ev, timeout_ms) == 0:
            if not k32.GetOverlappedResult(self.hr, byref(ov), byref(got), False):
                return None
            return bytes(buf[:got.value]) if got.value else None
        # Timed out.  CancelIoEx only *asks* the driver to stop: the request
        # still owns `ov` and `buf`, and the shared event is still attached to
        # it.  Wait until the kernel confirms completion before those locals
        # go out of scope or the next read resets the event.
        if not k32.CancelIoEx(self.hr, byref(ov)):
            err = ctypes.get_last_error()
            if err != ERROR_NOT_FOUND:
                # No cancellation and no completion signal: the handle is not
                # safe to reuse.  Park the buffers and stop reading from it.
                self._stuck.append((ov, buf, ev))
                self._read_broken = True
                return None
            # ERROR_NOT_FOUND: it finished between the timeout and the cancel,
            # so the event is already (or about to be) signalled.
        if k32.WaitForSingleObject(ev, self.CANCEL_TIMEOUT_MS) != 0:
            # Still not back.  Keep the request alive instead of freeing it,
            # and do not reuse this handle for further reads.
            self._stuck.append((ov, buf, ev))
            self._read_broken = True
            return None
        # Cancelled -- or it completed in the race with the cancel request, in
        # which case the report is still worth returning.
        if k32.GetOverlappedResult(self.hr, byref(ov), byref(got), False) \
                and got.value:
            return bytes(buf[:got.value])
        return None

    def get_feature(self, report_id, size):
        h = self.hw or self.hr
        if not h:
            return None
        buf = (c_ubyte * size)()
        buf[0] = report_id
        if not hid.HidD_GetFeature(h, buf, size):
            return None
        return bytes(buf)

    def set_feature(self, data):
        h = self.hw or self.hr
        if not h:
            return False
        buf = (c_ubyte * len(data))(*data)
        return bool(hid.HidD_SetFeature(h, buf, len(data)))

    # -- standard HID battery -----------------------------------------
    def read_standard_battery(self, usage_caps):
        """usage_caps: list of (usage_page, usage, report_id, link_collection, lmin, lmax, bit_size)"""
        best = None
        for (up, usage, rid, lc, lmin, lmax, bits) in usage_caps:
            if up not in (0x0006, 0x000D, 0x0085):
                continue
            if usage not in (0x20, 0x2C, 0x65, 0x6A, 0x83, 0x8A):
                continue
            size = self._feature_len
            if not size:
                continue
            buf = self.get_feature(rid, size)
            if not buf:
                continue
            value = int.from_bytes(buf[1:3], "little") if len(buf) > 2 else buf[1]
            # simple 8-bit report: use byte 1
            value = buf[1]
            if lmax and lmax > 100:
                pct = round(value * 100.0 / (lmax if lmax != 255 else 255))
            else:
                pct = value
            if 0 <= pct <= 100:
                best = pct
                break
        return best
