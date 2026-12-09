# -*- coding: utf-8 -*-
"""Screen capture that includes layered windows (BitBlt + CAPTUREBLT)."""
import ctypes
import os
from ctypes import wintypes as W, byref
from PIL import Image

try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass

u = ctypes.WinDLL("user32", use_last_error=True)
g = ctypes.WinDLL("gdi32", use_last_error=True)

u.GetDC.argtypes = [W.HWND]
u.GetDC.restype = W.HDC
u.ReleaseDC.argtypes = [W.HWND, W.HDC]
u.GetSystemMetrics.argtypes = [ctypes.c_int]
u.GetSystemMetrics.restype = ctypes.c_int
g.CreateCompatibleDC.argtypes = [W.HDC]
g.CreateCompatibleDC.restype = W.HDC
g.CreateCompatibleBitmap.argtypes = [W.HDC, ctypes.c_int, ctypes.c_int]
g.CreateCompatibleBitmap.restype = W.HBITMAP
g.SelectObject.argtypes = [W.HDC, W.HGDIOBJ]
g.SelectObject.restype = W.HGDIOBJ
g.BitBlt.argtypes = [W.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                     W.HDC, ctypes.c_int, ctypes.c_int, W.DWORD]
g.BitBlt.restype = W.BOOL
g.GetDIBits.argtypes = [W.HDC, W.HBITMAP, W.UINT, W.UINT, ctypes.c_void_p,
                        ctypes.c_void_p, W.UINT]
g.DeleteObject.argtypes = [W.HGDIOBJ]
g.DeleteDC.argtypes = [W.HDC]

SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000

# Tests drop their screenshots into _debug/.  The directory is not in git, so
# a fresh clone would make every one of them die on save(); create it as soon
# as this module is imported.
DEBUG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_debug")
try:
    os.makedirs(DEBUG_DIR, exist_ok=True)
except Exception:
    pass


class _BIH(ctypes.Structure):
    _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG),
                ("biPlanes", W.WORD), ("biBitCount", W.WORD),
                ("biCompression", W.DWORD), ("biSizeImage", W.DWORD),
                ("biXPelsPerMeter", W.LONG), ("biYPelsPerMeter", W.LONG),
                ("biClrUsed", W.DWORD), ("biClrImportant", W.DWORD)]


def screen_size():
    return (u.GetSystemMetrics(0), u.GetSystemMetrics(1))


def grab(box=None, all_screens=True):
    sw, sh = screen_size()
    if box is None:
        x, y, w, h = 0, 0, sw, sh
    else:
        x, y, x2, y2 = box
        x, y = max(0, int(x)), max(0, int(y))
        w, h = int(x2) - x, int(y2) - y
        w = min(w, sw - x)
        h = min(h, sh - y)
        if w <= 0 or h <= 0:
            raise ValueError("empty capture box")
    screen = u.GetDC(None)
    mem = g.CreateCompatibleDC(screen)
    bmp = g.CreateCompatibleBitmap(screen, w, h)
    old = g.SelectObject(mem, bmp)
    ok = g.BitBlt(mem, 0, 0, w, h, screen, x, y, SRCCOPY | CAPTUREBLT)
    bih = _BIH()
    bih.biSize = ctypes.sizeof(_BIH)
    bih.biWidth = w
    bih.biHeight = -h
    bih.biPlanes = 1
    bih.biBitCount = 32
    bih.biSizeImage = w * h * 4
    buf = ctypes.create_string_buffer(w * h * 4)
    g.GetDIBits(mem, bmp, 0, h, buf, byref(bih), 0)
    g.SelectObject(mem, old)
    g.DeleteObject(bmp)
    g.DeleteDC(mem)
    u.ReleaseDC(None, screen)
    img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1)
    return img.convert("RGB"), ok


if __name__ == "__main__":
    img, ok = grab()
    print("bitblt", ok, img.size)
    img.save("shot_full.png")

