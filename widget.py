"""Layered, click-through desktop widget + taskbar strip for the battery monitor."""
from __future__ import annotations

import ctypes
import copy
import math
import os
import sys
import threading
import time
from ctypes import POINTER, Structure, byref, c_int, c_ubyte, c_uint, c_void_p
from ctypes import wintypes as W

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)

# ---------------------------------------------------------------------------
# Win32 declarations
# ---------------------------------------------------------------------------
LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
WNDENUMPROC = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
HICON = c_void_p

user32.DefWindowProcW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.RegisterClassW.argtypes = [c_void_p]
user32.RegisterClassW.restype = W.ATOM
user32.CreateWindowExW.argtypes = [
    W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, c_int, c_int, c_int, c_int,
    W.HWND, W.HMENU, W.HINSTANCE, c_void_p]
user32.CreateWindowExW.restype = W.HWND
user32.DestroyWindow.argtypes = [W.HWND]
user32.PostMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
user32.DefWindowProcW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
user32.SetWindowPos.argtypes = [W.HWND, W.HWND, c_int, c_int, c_int, c_int, W.UINT]
user32.SetParent.argtypes = [W.HWND, W.HWND]
user32.SetParent.restype = W.HWND
user32.GetParent.argtypes = [W.HWND]
user32.GetParent.restype = W.HWND
user32.FindWindowW.argtypes = [W.LPCWSTR, W.LPCWSTR]
user32.FindWindowW.restype = W.HWND
user32.FindWindowExW.argtypes = [W.HWND, W.HWND, W.LPCWSTR, W.LPCWSTR]
user32.FindWindowExW.restype = W.HWND
user32.SendMessageTimeoutW.argtypes = [
    W.HWND, W.UINT, W.WPARAM, W.LPARAM, W.UINT, W.UINT, POINTER(ctypes.c_size_t)]
user32.SendMessageTimeoutW.restype = LRESULT
user32.EnumWindows.argtypes = [ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM), W.LPARAM]
user32.GetClassNameW.argtypes = [W.HWND, W.LPWSTR, c_int]
user32.GetWindowRect.argtypes = [W.HWND, POINTER(W.RECT)]
user32.GetCursorPos.argtypes = [POINTER(W.POINT)]
user32.SetCursorPos.argtypes = [c_int, c_int]
user32.GetDC.argtypes = [W.HWND]
user32.GetDC.restype = W.HDC
user32.ReleaseDC.argtypes = [W.HWND, W.HDC]
user32.UpdateLayeredWindow.argtypes = [
    W.HWND, W.HDC, POINTER(W.POINT), POINTER(W.SIZE), W.HDC,
    POINTER(W.POINT), W.DWORD, c_void_p, W.DWORD]
user32.UpdateLayeredWindow.restype = W.BOOL
user32.GetWindowLongW.argtypes = [W.HWND, c_int]
user32.GetWindowLongW.restype = c_int
user32.SetWindowLongW.argtypes = [W.HWND, c_int, c_int]
user32.SetWindowLongW.restype = c_int
user32.SetWindowLongPtrW = user32.SetWindowLongPtrW
user32.SetWindowLongPtrW.argtypes = [W.HWND, c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetTimer.argtypes = [W.HWND, ctypes.c_size_t, W.UINT, c_void_p]
user32.KillTimer.argtypes = [W.HWND, ctypes.c_size_t]
user32.SendMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
user32.SendMessageW.restype = ctypes.c_ssize_t
gdi32.GetPixel.argtypes = [W.HDC, c_int, c_int]
gdi32.GetPixel.restype = W.DWORD
user32.LoadCursorW.argtypes = [W.HINSTANCE, ctypes.c_void_p]
user32.LoadCursorW.restype = c_void_p
user32.PostQuitMessage.argtypes = [c_int]
kernel32.GetModuleHandleW.argtypes = [W.LPCWSTR]
kernel32.GetModuleHandleW.restype = W.HMODULE
user32.GetSystemMetrics.restype = c_int
user32.LoadIconW.argtypes = [W.HINSTANCE, W.LPCWSTR]
user32.LoadIconW.restype = c_void_p
user32.LoadImageW.argtypes = [W.HINSTANCE, W.LPCWSTR, W.UINT, c_int, c_int,
                              W.UINT]
user32.LoadImageW.restype = c_void_p
user32.DestroyIcon.argtypes = [c_void_p]
shell32.Shell_NotifyIconW.argtypes = [W.DWORD, c_void_p]
shell32.Shell_NotifyIconW.restype = W.BOOL
user32.GetMessageW.argtypes = [POINTER(W.MSG), W.HWND, W.UINT, W.UINT]
user32.TranslateMessage.argtypes = [POINTER(W.MSG)]
user32.DispatchMessageW.argtypes = [POINTER(W.MSG)]
user32.DispatchMessageW.restype = LRESULT
user32.IsWindowVisible.argtypes = [W.HWND]
user32.ShowWindow.argtypes = [W.HWND, c_int]
user32.CreatePopupMenu.restype = W.HMENU
user32.AppendMenuW.argtypes = [W.HMENU, W.UINT, W.WPARAM, W.LPCWSTR]
user32.CheckMenuItem.argtypes = [W.HMENU, W.UINT, W.UINT]
user32.TrackPopupMenu.argtypes = [W.HMENU, W.UINT, c_int, c_int, c_int, W.HWND, c_void_p]
user32.TrackPopupMenu.restype = c_int
user32.DestroyMenu.argtypes = [W.HMENU]
user32.SetForegroundWindow.argtypes = [W.HWND]
user32.GetForegroundWindow.restype = W.HWND
user32.GetWindowThreadProcessId.argtypes = [W.HWND, c_void_p]
user32.GetWindowThreadProcessId.restype = W.DWORD
user32.AttachThreadInput.argtypes = [W.DWORD, W.DWORD, W.BOOL]
user32.AttachThreadInput.restype = W.BOOL
kernel32.GetCurrentThreadId.restype = W.DWORD
user32.SetProcessDpiAwarenessContext.argtypes = [c_void_p]
user32.SetProcessDpiAwarenessContext.restype = W.BOOL
user32.GetSystemMetrics.argtypes = [c_int]
user32.SystemParametersInfoW.argtypes = [W.UINT, W.UINT, c_void_p, W.UINT]
user32.MonitorFromWindow.argtypes = [W.HWND, W.DWORD]
user32.MonitorFromWindow.restype = W.HMONITOR
user32.GetMonitorInfoW.argtypes = [W.HMONITOR, c_void_p]
user32.GetMonitorInfoW.restype = W.BOOL
shell32.SHQueryUserNotificationState.argtypes = [POINTER(c_int)]
shell32.SHQueryUserNotificationState.restype = ctypes.c_long

gdi32.CreateCompatibleDC.argtypes = [W.HDC]
gdi32.CreateCompatibleDC.restype = W.HDC
gdi32.CreateDIBSection.argtypes = [W.HDC, c_void_p, W.UINT, POINTER(c_void_p), W.HANDLE, W.DWORD]
gdi32.CreateDIBSection.restype = W.HBITMAP
gdi32.SelectObject.argtypes = [W.HDC, W.HGDIOBJ]
gdi32.SelectObject.restype = W.HGDIOBJ
gdi32.DeleteObject.argtypes = [W.HGDIOBJ]
gdi32.DeleteDC.argtypes = [W.HDC]


class BITMAPINFOHEADER(Structure):
    _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG),
                ("biPlanes", W.WORD), ("biBitCount", W.WORD),
                ("biCompression", W.DWORD), ("biSizeImage", W.DWORD),
                ("biXPelsPerMeter", W.LONG), ("biYPelsPerMeter", W.LONG),
                ("biClrUsed", W.DWORD), ("biClrImportant", W.DWORD)]


class BLENDFUNCTION(Structure):
    _fields_ = [("BlendOp", c_ubyte), ("BlendFlags", c_ubyte),
                ("SourceConstantAlpha", c_ubyte), ("AlphaFormat", c_ubyte)]


class MONITORINFO(Structure):
    _fields_ = [("cbSize", W.DWORD), ("rcMonitor", W.RECT),
                ("rcWork", W.RECT), ("dwFlags", W.DWORD)]


class WNDCLASSW(Structure):
    _fields_ = [("style", W.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", c_int), ("cbWndExtra", c_int),
                ("hInstance", W.HINSTANCE), ("hIcon", HICON),
                ("hCursor", W.HANDLE), ("hbrBackground", W.HBRUSH),
                ("lpszMenuName", W.LPCWSTR), ("lpszClassName", W.LPCWSTR)]


class NOTIFYICONDATAW(Structure):
    _fields_ = [("cbSize", W.DWORD), ("hWnd", W.HWND), ("uID", W.UINT),
                ("uFlags", W.UINT), ("uCallbackMessage", W.UINT),
                ("hIcon", c_void_p), ("szTip", W.WCHAR * 128),
                ("dwState", W.DWORD), ("dwStateMask", W.DWORD),
                ("szInfo", W.WCHAR * 256), ("uVersion", W.UINT),
                ("szInfoTitle", W.WCHAR * 64), ("dwInfoFlags", W.DWORD),
                ("guidItem", c_ubyte * 16), ("hBalloonIcon", c_void_p)]


WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOPMOST = 0x00000008
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
HWND_BOTTOM = 1
HWND_TOP = 0
GWL_EXSTYLE = -20
GWL_STYLE = -16
WS_MAXIMIZE = 0x01000000
ULW_ALPHA = 0x00000002
AC_SRC_ALPHA = 0x01
WM_DESTROY = 0x0002
WM_TIMER = 0x0113
WM_COMMAND = 0x0111
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_MOUSEMOVE = 0x0200
WM_RBUTTONUP = 0x0205
WM_NCHITTEST = 0x0084
HTTRANSPARENT = -1
WM_APP = 0x8000
WM_APP_DATA = WM_APP + 1
WM_APP_CFG = WM_APP + 2
WM_APP_QUIT = WM_APP + 3
WM_APP_TRAY = WM_APP + 10
NIM_ADD = 0
NIM_MODIFY = 1
NIM_DELETE = 2
NIF_MESSAGE = 1
NIF_ICON = 2
NIF_TIP = 4
NIF_INFO = 0x10
NIIF_INFO = 0x00000001
NIIF_WARNING = 0x00000002
TPM_RETURNCMD = 0x0100
TPM_RIGHTBUTTON = 0x0002
WM_CONTEXTMENU = 0x007B
WM_NULL = 0x0000
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
SM_CXSMICON = 49
SM_CYSMICON = 50
MF_STRING = 0x0000
MF_SEPARATOR = 0x0800
MF_CHECKED = 0x0008
MF_UNCHECKED = 0x0000

# menu ids
CMD_SETTINGS = 100
CMD_LOCK = 101
CMD_WIDGET = 102
CMD_TASKBAR = 103
CMD_REFRESH = 104
CMD_QUIT = 105

FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")


def app_icon_paths():
    """Where app.ico might live: next to the exe, then the PyInstaller bundle."""
    here = os.path.dirname(os.path.abspath(__file__))
    out = [os.path.join(here, "app.ico")]
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        out.insert(0, os.path.join(exe_dir, "app.ico"))
        mei = getattr(sys, "_MEIPASS", None)
        if mei:
            out.insert(1, os.path.join(mei, "app.ico"))
    return out


def load_app_icon():
    """The program icon, at tray size.

    Loading the .ico by file lets Windows pick the small bitmap out of the
    multi-size file, which is what keeps a 16px tray icon sharp; asking the
    exe resource would hand back a 32px icon and let the shell shrink it.
    """
    cx = user32.GetSystemMetrics(SM_CXSMICON) or 16
    cy = user32.GetSystemMetrics(SM_CYSMICON) or 16
    for p in app_icon_paths():
        if os.path.exists(p):
            h = user32.LoadImageW(None, p, IMAGE_ICON, cx, cy, LR_LOADFROMFILE)
            if h:
                return h, True
    # PyInstaller stores the exe icon as resource id 1
    h = user32.LoadIconW(kernel32.GetModuleHandleW(None),
                         ctypes.cast(1, W.LPCWSTR))
    if h:
        return h, False
    return user32.LoadIconW(None, ctypes.cast(32512, W.LPCWSTR)), False


def _font(names, size):
    for n in names:
        p = os.path.join(FONT_DIR, n)
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _is_stale(item):
    return item.get("status") in ("offline", "missing", "asleep", "stale",
                                  "error", "dead", "noplug", "starting")


def _ring_color(item):
    if item.get("status") in ("charging", "wired"):
        return (110, 226, 176, 245)
    pct = item.get("pct")
    if pct is None:
        return (200, 200, 205, 150)
    if _is_stale(item):
        return (170, 176, 186, 150)
    if pct < 20:
        return (255, 105, 97, 245)
    if pct < 40:
        return (255, 170, 90, 245)
    if pct < 60:
        return (255, 214, 120, 240)
    return (255, 255, 255, 235)


def _status_suffix(item):
    st = item.get("status")
    return {"charging": "充电", "wired": "有线", "asleep": "休眠",
            "offline": "离线", "missing": "未连接", "stale": "缓存",
            "error": "错误", "dead": "接收器异常",
            "noplug": "无接收器", "starting": "初始化中"}.get(st, "")


def _fit_text(draw, text, font, max_w):
    if draw.textlength(text, font=font) <= max_w:
        return text
    ell = "…"
    while text and draw.textlength(text + ell, font=font) > max_w:
        text = text[:-1]
    return (text + ell) if text else ell


def _render_desktop_at(items, s, show_labels=True, show_ring=True,
                       orientation="row"):
    """Draw the widget at pixel scale ``s``.

    ``s`` already includes the supersampling factor, so every dimension here is
    in the (larger) working canvas.  Callers downscale the result, which is what
    gives the ring its clean edges -- ImageDraw's arc/ellipse are aliased."""
    ring_d = int(74 * s)
    ring_w = max(3, int(6 * s))
    label_h = int(20 * s) if show_labels else 0
    pad = int(5 * s)
    gap = int(6 * s)

    f_num = _font(["seguisb.ttf", "segoeuib.ttf", "msyhbd.ttc", "arialbd.ttf"], int(26 * s))
    f_pct = _font(["segoeui.ttf", "msyh.ttc", "arial.ttf"], int(11 * s))
    f_name = _font(["msyh.ttc", "segoeui.ttf", "arial.ttf"], int(10.5 * s))

    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    max_name_w = int(140 * s)
    names = []
    for it in items:
        base = it.get("label") or it.get("name") or ""
        suf = _status_suffix(it)
        full = base + (" · " + suf if suf else "")
        names.append(_fit_text(probe, full, f_name, max_name_w))
    card_ws = [max(ring_d + int(12 * s),
                   int(probe.textlength(n, font=f_name)) + int(14 * s))
               for n in names]
    n = max(1, len(items))
    if orientation == "column":
        W = max(card_ws) if card_ws else int(100 * s)
        step = ring_d + label_h + int(9 * s)
        H = pad * 2 + n * step - int(9 * s)
        positions = [(W / 2, pad + i * step) for i in range(n)]
    else:
        W = sum(card_ws) if card_ws else int(100 * s)
        H = pad * 2 + ring_d + label_h
        positions = []
        x = 0
        for cw in card_ws:
            positions.append((x + cw / 2, pad))
            x += cw

    img = Image.new("RGBA", (int(W), int(H)), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (int(W), int(H)), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    d = ImageDraw.Draw(img)

    for idx, it in enumerate(items):
        cx, top = positions[idx]
        cy = top + ring_d / 2
        box = (cx - ring_d / 2, cy - ring_d / 2, cx + ring_d / 2, cy + ring_d / 2)
        if show_ring:
            d.arc(box, 0, 360, fill=(255, 255, 255, 50), width=ring_w)
            pct = it.get("pct")
            if pct is not None:
                pctv = max(0.0, min(100.0, float(pct)))
                color = _ring_color(it)
                if pctv > 0:
                    end = -90 + 360.0 * pctv / 100.0
                    d.arc(box, -90, end, fill=color, width=ring_w)
                    # Round both caps. The stroke's centre line sits half a
                    # ring-width inside the bounding box, so the caps belong
                    # there too -- putting them on the outer edge (ring_d/2)
                    # leaves a bump sticking out of the ring.
                    rr = ring_d / 2 - ring_w / 2
                    cap = ring_w / 2
                    for deg in (-90, end):
                        a = math.radians(deg)
                        ex = cx + rr * math.cos(a)
                        ey = cy + rr * math.sin(a)
                        d.ellipse((ex - cap, ey - cap, ex + cap, ey + cap),
                                  fill=color)
        pct = it.get("pct")
        txt = "%d" % pct if pct is not None else "—"
        tb = d.textbbox((0, 0), txt, font=f_num)
        tw = tb[2] - tb[0]
        th = tb[3] - tb[1]
        ty = cy - th / 2 - tb[1]
        tx = cx - tw / 2
        for ox, oy in ((1, 1), (0, 1), (1, 0)):
            sd.text((tx + ox, ty + oy), txt, font=f_num, fill=(0, 0, 0, 105))
        num_fill = (198, 202, 210, 200) if _is_stale(it) else (255, 255, 255, 242)
        d.text((tx, ty), txt, font=f_num, fill=num_fill)
        if pct is not None:
            pb = d.textbbox((0, 0), "%", font=f_pct)
            ph = pb[3] - pb[1]
            px = tx + tw + int(1 * s)
            py = ty + th - ph - int(1 * s)
            sd.text((px + 1, py + 1), "%", font=f_pct, fill=(0, 0, 0, 90))
            pct_fill = (198, 202, 210, 165) if _is_stale(it) else (255, 255, 255, 190)
            d.text((px, py), "%", font=f_pct, fill=pct_fill)
        if show_labels:
            name = names[idx]
            nw = d.textlength(name, font=f_name)
            ny = top + ring_d + int(3 * s)
            for ox, oy in ((1, 1), (0, 1), (1, 0)):
                sd.text((cx - nw / 2 + ox, ny + oy), name, font=f_name,
                        fill=(0, 0, 0, 120))
            name_fill = (210, 214, 220, 210) if _is_stale(it) else (255, 255, 255, 236)
            d.text((cx - nw / 2, ny), name, font=f_name, fill=name_fill)

    if show_labels:
        shadow = shadow.filter(ImageFilter.GaussianBlur(max(1, int(1.2 * s))))
        img = Image.alpha_composite(shadow, img)
    return img


def render_desktop(items, scale=1.0, show_labels=True, show_ring=True,
                   orientation="row"):
    """Return an RGBA image with the transparent desktop widget.

    Rendered at 3x and downscaled with LANCZOS: Pillow's arc/ellipse drawing is
    aliased, which showed up as jagged stair-steps on the rings at 200% DPI."""
    s = max(0.7, min(2.0, float(scale)))
    ss = 3
    img = _render_desktop_at(items, s * ss, show_labels, show_ring, orientation)
    w, h = img.size
    return img.resize((max(1, w // ss), max(1, h // ss)), Image.LANCZOS)


def _icon_aspect(dev_id):
    """Width / height of a device glyph.

    A keyboard is a long slab, a mouse is tall and narrow, a gamepad is wider
    than it is tall.  Squeezing all four into the same square box is what made
    the keyboard look like a ruler and the gamepad look like a lump.
    """
    return {"mouse": 1.00, "headset": 1.00,
            "keyboard": 1.90, "gamepad": 1.32}.get(dev_id, 1.00)


def render_taskbar(items, scale=1.0, light_taskbar=False):
    """Taskbar strip: a small icon per device plus its percentage.

    ``light_taskbar`` picks a dark ink for a light taskbar and white ink for a
    dark one, so the strip stays legible either way."""
    s = max(0.75, min(2.0, float(scale)))
    ss = 3                      # supersample, same trick as the desktop rings
    ink = (58, 60, 66, 255) if light_taskbar else (255, 255, 255, 252)
    dim = (120, 124, 132, 235) if light_taskbar else (214, 217, 224, 240)

    f = _font(["seguisb.ttf", "segoeuib.ttf", "msyhbd.ttc", "arialbd.ttf"],
              int(12 * s * ss))
    icon_h = int(19 * s * ss)
    gap_ic = int(5 * s * ss)
    gap = int(17 * s * ss)
    pad = int(2 * s * ss)

    def icon_w(dev_id):
        return int(round(icon_h * _icon_aspect(dev_id)))

    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    segs = []
    for it in items:
        pct = it.get("pct")
        txt = ("%d%%" % pct) if pct is not None else "--"
        segs.append((txt, it))
    widths = []
    for txt, it in segs:
        bb = probe.textbbox((0, 0), txt, font=f)
        widths.append(icon_w(it.get("id", "")) + gap_ic + (bb[2] - bb[0]))

    h = int(24 * s * ss)
    w = pad * 2 + sum(widths) + gap * max(0, len(segs) - 1)
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    x = pad
    for i, (txt, it) in enumerate(segs):
        cy = h / 2
        stale = _is_stale(it)
        col = dim if stale else ink
        iw = icon_w(it.get("id", ""))
        _draw_device_icon(img, it.get("id", ""), (x, cy - icon_h / 2,
                                                  x + iw, cy + icon_h / 2), col)
        bb = d.textbbox((0, 0), txt, font=f)
        d.text((x + iw + gap_ic,
                cy - (bb[3] - bb[1]) / 2 - bb[1]), txt, font=f, fill=col)
        x += widths[i] + gap

    out = img.resize((max(1, w // ss), max(1, h // ss)), Image.LANCZOS)
    return out


def _superellipse_pts(cx, cy, bw, bh, n, steps=180):
    """Points of a superellipse -- a rounded box that is not quite an ellipse.

    A real mouse shell is not an ellipse (that reads as an egg); it has almost
    straight flanks with tight corners.  n=2 is an ellipse, larger n is boxier.
    """
    pts = []
    for i in range(steps):
        t = 2.0 * math.pi * i / steps
        ct, st = math.cos(t), math.sin(t)
        px = cx + (bw / 2.0) * math.copysign(abs(ct) ** (2.0 / n), ct)
        py = cy + (bh / 2.0) * math.copysign(abs(st) ** (2.0 / n), st)
        pts.append((px, py))
    return pts


def _poly_mask(w, h, pts, round_px):
    """Rasterise a polygon and round its corners.

    Blurring then thresholding is a cheap way to turn a hand-placed outline
    into a smooth, organically rounded shape -- much easier to control than
    stacking dozens of arcs, which is what made the previous gamepad look like
    a rectangle with two eggs glued on.
    """
    pad = max(3, int(round(round_px)) * 3)
    W, H = w + pad * 2, h + pad * 2
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).polygon([(px + pad, py + pad) for px, py in pts],
                              fill=255)
    m = m.filter(ImageFilter.GaussianBlur(round_px))
    m = m.point(lambda v: 255 if v >= 128 else 0)
    return m.crop((pad, pad, pad + w, pad + h))


def _draw_device_icon(img, dev_id, box, color):
    """Small monochrome device glyph, drawn inside ``box``.

    Everything is a **solid silhouette with the details punched out**, not a
    line drawing.  At the ~22px this ends up on the taskbar, thin strokes blur
    into mush and the shapes stop being recognisable; a filled shape with a
    few holes still reads clearly.  It also matches the icon style the user
    pointed at (filled body, hollow details).
    """
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    w = x1 - x0
    h = y1 - y0
    if w <= 3 or h <= 3:
        return

    mask = Image.new("L", (w, h), 0)
    md = ImageDraw.Draw(mask)
    # Punch-out width.  Below ~2px the downscale turns the holes into grey
    # smudges, so keep it proportional but never thinner than that.
    cut = max(2, int(round(min(w, h) * 0.075)))

    def L(fx, fy):
        return (fx * w, fy * h)

    def box_l(fx0, fy0, fx1, fy1):
        return (*L(fx0, fy0), *L(fx1, fy1))

    if dev_id == "mouse":
        # GPW-ish: a narrow, tall shell (roughly 1:1.5).  A square-ish
        # superellipse reads as a mushroom at 20px, not a mouse.
        bw, bh = w * 0.66, h * 0.99
        cx, cy = w / 2.0, h / 2.0
        md.polygon(_superellipse_pts(cx, cy, bw, bh, 2.4), fill=255)
        # Only the button break is punched out.  A scroll wheel on top of it
        # merges into one grey blob once the glyph is 22px tall, so the seam
        # alone carries the "this is a mouse" reading.
        dy = (0.40 * h - cy) / (bh / 2.0)
        half = (bw / 2.0) * max(0.0, 1 - abs(dy) ** 2.4) ** (1 / 2.4)
        md.line((cx - half, 0.40 * h, cx + half, 0.40 * h), fill=0, width=cut)
        md.line((*L(0.5, 0.015), *L(0.5, 0.40)), fill=0, width=cut)
    elif dev_id == "headset":
        # filled headband + two ear cups, cups hollowed out
        md.arc(box_l(0.04, 0.00, 0.96, 1.00), 180, 360, fill=255,
               width=max(3, int(h * 0.16)))
        md.rounded_rectangle(box_l(0.00, 0.40, 0.26, 0.92),
                             radius=int(w * 0.11), fill=255)
        md.rounded_rectangle(box_l(0.74, 0.40, 1.00, 0.92),
                             radius=int(w * 0.11), fill=255)
        md.rounded_rectangle(box_l(0.065, 0.50, 0.195, 0.82),
                             radius=int(w * 0.06), fill=0)
        md.rounded_rectangle(box_l(0.805, 0.50, 0.935, 0.82),
                             radius=int(w * 0.06), fill=0)
    elif dev_id == "keyboard":
        # The reference layout, degraded to what 22px can actually carry: a
        # rounded slab, two rows of four keys, then a bottom row of small key
        # + space bar + small key.  The row gaps are deliberately wide -- with
        # narrow ones the keys merge into horizontal bars, which is the
        # "looks like a ruler" complaint.
        md.rounded_rectangle(box_l(0.00, 0.04, 1.00, 0.96),
                             radius=int(h * 0.22), fill=255)
        cols, rows = 4, 2
        gap = w * 0.045
        kx0, kx1 = 0.050 * w, 0.950 * w
        kw = (kx1 - kx0 - gap * (cols - 1)) / cols
        kh = 0.135
        step = kh + 0.115

        def key(ax, ay, bx, by2):
            md.rounded_rectangle((int(round(ax)), int(round(ay)),
                                  int(round(bx)), int(round(by2))),
                                 radius=max(1, int(h * 0.035)), fill=0)

        for r in range(rows):
            ky = (0.18 + r * step) * h
            for c in range(cols):
                kx = kx0 + c * (kw + gap)
                key(kx, ky, kx + kw, ky + kh * h)
        kby = (0.18 + rows * step) * h
        key(kx0, kby, kx0 + kw, kby + kh * h)                   # left key
        key(kx0 + kw + gap * 0.8, kby, kx1 - kw - gap * 0.8,
            kby + kh * h)                                       # space bar
        key(kx1 - kw, kby, kx1, kby + kh * h)                   # right key
    elif dev_id == "gamepad":
        # XSX silhouette with a pi-shaped notch: the inner walls of the grips
        # are vertical and the gap between them is closed by a flat horizontal
        # bar, not an inverted-U arch.  The grips flare outwards, so the pad
        # is widest at the bottom ends.
        inner_x, notch_y = 0.720, 0.620
        right = [
            (0.500, 0.075), (0.640, 0.058), (0.762, 0.100),
            (0.852, 0.208), (0.906, 0.395), (0.946, 0.595),
            (0.976, 0.772), (0.988, 0.902), (0.958, 0.984),
            (0.880, 1.000), (0.806, 0.958), (0.772, 0.876),
            (inner_x, 0.760), (inner_x, notch_y + 0.028),
            (inner_x - 0.030, notch_y), (0.600, notch_y - 0.004),
            (0.550, notch_y - 0.006), (0.500, notch_y - 0.006),
        ]
        pts = right + [(1 - px, py) for px, py in reversed(right[:-1])]
        mask = _poly_mask(w, h, [(px * w, py * h) for px, py in pts],
                          max(1.2, min(w, h) * 0.045))
        md = ImageDraw.Draw(mask)

        # Two controls only, the way the reference icon does it: a D-pad on
        # the left and a stick ring on the right.
        px, py = w * 0.265, h * 0.335
        arm = w * 0.088          # half-length of each D-pad arm
        thick = w * 0.036        # half-width of each D-pad arm
        rr = max(1, int(thick * 0.60))
        md.rounded_rectangle((int(px - arm), int(py - thick),
                              int(px + arm), int(py + thick)),
                             radius=rr, fill=0)
        md.rounded_rectangle((int(px - thick), int(py - arm),
                              int(px + thick), int(py + arm)),
                             radius=rr, fill=0)
        sx, sy = w * 0.735, h * 0.335
        orad = w * 0.092
        irad = max(2, int(round(orad * 0.46)))
        md.ellipse((int(sx - orad), int(sy - orad),
                    int(sx + orad), int(sy + orad)), fill=0)
        md.ellipse((int(sx - irad), int(sy - irad),
                    int(sx + irad), int(sy + irad)), fill=255)
    elif dev_id == "gamepad":
        # XSX silhouette, no cable: a wide shoulder bar with two fat grips
        # hanging off the bottom corners and a clear V notch between them.
        # The grips are what make it read as a gamepad -- without them the
        # shape is just a rounded box.
        md.rounded_rectangle(box_l(0.13, 0.10, 0.87, 0.60),
                             radius=int(w * 0.16), fill=255)
        md.ellipse(box_l(0.00, 0.20, 0.40, 1.00), fill=255)
        md.ellipse(box_l(0.60, 0.20, 1.00, 1.00), fill=255)
        # Two controls only, the way the reference icon does it: a D-pad on
        # the left, a stick ring on the right.  Both are chunky on purpose --
        # a 1px cross or ring disappears once the glyph is 22px tall.
        px, py = w * 0.225, h * 0.395
        arm = w * 0.130          # half-length of each D-pad arm
        thick = w * 0.055        # half-width of each D-pad arm
        rr = max(1, int(thick * 0.55))
        md.rounded_rectangle((int(px - arm), int(py - thick),
                              int(px + arm), int(py + thick)),
                             radius=rr, fill=0)
        md.rounded_rectangle((int(px - thick), int(py - arm),
                              int(px + thick), int(py + arm)),
                             radius=rr, fill=0)
        sx, sy = w * 0.775, h * 0.395
        orad = w * 0.140
        irad = max(2, int(round(orad * 0.42)))
        md.ellipse((int(sx - orad), int(sy - orad),
                    int(sx + orad), int(sy + orad)), fill=0)
        md.ellipse((int(sx - irad), int(sy - irad),
                    int(sx + irad), int(sy + irad)), fill=255)
    else:
        r = max(2, int(min(w, h) * 0.16))
        md.rounded_rectangle((r, r, w - r, h - r), radius=r, fill=255)

    img.paste(Image.new("RGBA", (w, h), color), (x0, y0), mask)


# ---------------------------------------------------------------------------
# layered window
# ---------------------------------------------------------------------------
class LayeredWindow:
    def __init__(self, cls_name, title="", topmost=False):
        self.cls_name = cls_name
        self.title = title
        self.hwnd = None
        self.hdc_screen = None
        self.mem_dc = None
        self.dib = None
        self.bits = None
        self.old_obj = None
        self.size = (1, 1)
        self.pos = (0, 0)
        self.topmost = topmost
        self._proc = WNDPROC(self._wndproc)
        self.on_menu = None
        self.on_drag_end = None
        self.draggable = False
        self._dragging = False
        self._drag_off = (0, 0)
        self._click_through = False
        # True -> park at HWND_BOTTOM so it sits on the desktop background
        self._desktop_layer = False

    # -- window management ------------------------------------------------
    def create(self, x, y, w, h, parent=None):
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW()
        wc.style = 0
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.hCursor = user32.LoadCursorW(None, 32512)
        wc.lpszClassName = self.cls_name
        atom = user32.RegisterClassW(byref(wc))
        ex = WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        if self.topmost:
            ex |= WS_EX_TOPMOST
        self.hwnd = user32.CreateWindowExW(
            ex, self.cls_name, self.title, WS_POPUP,
            int(x), int(y), int(w), int(h), None, None, hinst, None)
        if not self.hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        if parent:
            user32.SetParent(self.hwnd, parent)
        self.pos = (int(x), int(y))
        self.hdc_screen = user32.GetDC(None)
        self._make_dib(w, h)
        user32.ShowWindow(self.hwnd, 8)  # SW_SHOWNA
        return self.hwnd

    def _make_dib(self, w, h):
        if self.mem_dc:
            gdi32.SelectObject(self.mem_dc, self.old_obj)
            gdi32.DeleteObject(self.dib)
            gdi32.DeleteDC(self.mem_dc)
        self.mem_dc = gdi32.CreateCompatibleDC(self.hdc_screen)
        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = w
        bmi.biHeight = -h  # top-down
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0
        bmi.biSizeImage = w * h * 4
        self.bits = c_void_p()
        self.dib = gdi32.CreateDIBSection(self.hdc_screen, byref(bmi), 0,
                                          byref(self.bits), None, 0)
        self.old_obj = gdi32.SelectObject(self.mem_dc, self.dib)
        self.size = (w, h)

    def set_image(self, img, pos=None):
        w, h = img.size
        if (w, h) != self.size:
            self._make_dib(w, h)
        r, g, b, a = img.split()
        rgb = Image.merge("RGB", (r, g, b))
        pre = Image.new("RGB", img.size, (0, 0, 0))
        pre.paste(rgb, (0, 0), a)
        pr, pg, pb = pre.split()
        out = Image.merge("RGBA", (pb, pg, pr, a))  # BGRA order in memory
        data = out.tobytes("raw", "RGBA")
        ctypes.memmove(self.bits, data, len(data))
        blend = BLENDFUNCTION()
        blend.BlendOp = 0
        blend.BlendFlags = 0
        blend.SourceConstantAlpha = 255
        blend.AlphaFormat = AC_SRC_ALPHA
        size = W.SIZE(w, h)
        # NOTE: on this system UpdateLayeredWindow silently produces an empty
        # surface when pptDst / pptSrc are NULL, so always pass explicit points.
        r = W.RECT()
        if pos is not None:
            r.left, r.top = int(pos[0]), int(pos[1])
        elif not user32.GetWindowRect(self.hwnd, byref(r)):
            r.left, r.top = self.pos
        pt_dst = W.POINT(int(r.left), int(r.top))
        pt_src = W.POINT(0, 0)
        user32.UpdateLayeredWindow(self.hwnd, self.hdc_screen, byref(pt_dst),
                                   byref(size), self.mem_dc, byref(pt_src), 0,
                                   byref(blend), ULW_ALPHA)
        self.pos = (int(r.left), int(r.top))
        self.size = (w, h)

    def move(self, x, y, w=None, h=None, z=None):
        cw, ch = self.size
        if z is None:
            if self.topmost:
                z = HWND_TOPMOST
            elif self._desktop_layer:
                z = HWND_BOTTOM
            else:
                z = HWND_TOP
        flags = SWP_NOACTIVATE | SWP_SHOWWINDOW
        user32.SetWindowPos(self.hwnd, z,
                            int(x), int(y), int(w if w is not None else cw),
                            int(h if h is not None else ch), flags)
        if z == HWND_TOP:
            # On this machine SetWindowPos(HWND_TOP) is silently a no-op for a
            # window that was parked with HWND_BOTTOM.  Bouncing through
            # TOPMOST and back lands it at the top of the normal band, which is
            # what an unlocked (draggable) widget needs.
            user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                                flags | SWP_NOMOVE | SWP_NOSIZE)
            user32.SetWindowPos(self.hwnd, HWND_NOTOPMOST, 0, 0, 0, 0,
                                flags | SWP_NOMOVE | SWP_NOSIZE)
        self.pos = (int(x), int(y))
        if w is not None and h is not None:
            self.size = (int(w), int(h))

    def set_click_through(self, on):
        self._click_through = bool(on)
        ex = user32.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        if on:
            ex |= WS_EX_TRANSPARENT
        else:
            ex &= ~WS_EX_TRANSPARENT
        user32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, ex)

    def set_desktop_layer(self, on):
        """Park the window under everything (locked) or above (draggable)."""
        self._desktop_layer = bool(on)
        if self.hwnd:
            self.move(self.pos[0], self.pos[1])

    def show(self, on):
        user32.ShowWindow(self.hwnd, 8 if on else 0)

    def destroy(self):
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None

    # -- messages --------------------------------------------------------
    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_NCHITTEST and self._click_through:
            return HTTRANSPARENT
        if msg == WM_LBUTTONDOWN and self.draggable:
            pt = W.POINT()
            user32.GetCursorPos(byref(pt))
            r = W.RECT()
            user32.GetWindowRect(hwnd, byref(r))
            self._drag_off = (pt.x - r.left, pt.y - r.top)
            self._dragging = True
            return 0
        if msg == WM_MOUSEMOVE and self._dragging:
            pt = W.POINT()
            user32.GetCursorPos(byref(pt))
            self.move(pt.x - self._drag_off[0], pt.y - self._drag_off[1])
            return 0
        if msg == WM_LBUTTONUP and self._dragging:
            self._dragging = False
            r = W.RECT()
            user32.GetWindowRect(hwnd, byref(r))
            if self.on_drag_end:
                self.on_drag_end(r.left, r.top)
            return 0
        if msg == WM_RBUTTONUP and self.on_menu:
            self.on_menu()
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def find_workerw():
    """Return the wallpaper-host WorkerW under Progman (full screen)."""
    progman = user32.FindWindowW("Progman", None)
    if not progman:
        return None
    try:
        res = ctypes.c_size_t()
        user32.SendMessageTimeoutW(progman, 0x052C, 0, 0, 0, 1000, byref(res))
    except Exception:
        pass
    w = user32.FindWindowExW(progman, None, "WorkerW", None)
    return w or progman


def screen_size():
    w = user32.GetSystemMetrics(0)
    h = user32.GetSystemMetrics(1)
    return w, h


def taskbar_rect():
    hwnd = user32.FindWindowW("Shell_TrayWnd", None)
    if not hwnd:
        return None
    r = W.RECT()
    if not user32.GetWindowRect(hwnd, byref(r)):
        return None
    if r.right - r.left <= 0 or r.bottom - r.top <= 0:
        return None
    return r


def taskbar_shown_rect():
    """Taskbar rect normalised to the position it occupies when slid out.

    An auto-hidden taskbar parks itself mostly off-screen (e.g. top taskbar
    reports (0,-78,2560,2)), so the raw rect is useless for laying things out
    next to it.  Shift it back on-screen using the off-screen amount.
    """
    r = taskbar_rect()
    if not r:
        return None
    sw, sh = screen_size()
    r = W.RECT(r.left, r.top, r.right, r.bottom)
    if r.top < 0 and r.bottom > 0:                  # hidden above the screen
        shift = -r.top
        r.top += shift
        r.bottom += shift
    elif r.bottom > sh and r.top < sh:              # hidden below the screen
        shift = r.bottom - sh
        r.top -= shift
        r.bottom -= shift
    elif r.left < 0 and r.right > 0:                # hidden left
        shift = -r.left
        r.left += shift
        r.right += shift
    elif r.right > sw and r.left < sw:              # hidden right
        shift = r.right - sw
        r.left -= shift
        r.right -= shift
    return r


def _is_autohidden(raw, sw, sh):
    """True when the taskbar rect is mostly parked off-screen."""
    r = W.RECT(raw.left, raw.top, raw.right, raw.bottom)
    vis_w = max(0, min(r.right, sw) - max(r.left, 0))
    vis_h = max(0, min(r.bottom, sh) - max(r.top, 0))
    full_w = max(1, r.right - r.left)
    full_h = max(1, r.bottom - r.top)
    # less than half of the bar is on screen -> it is slid away
    return vis_w * vis_h < 0.5 * full_w * full_h


def _monitor_of(hwnd):
    """Return (hmonitor, monitor rect) for the display ``hwnd`` sits on."""
    mon = user32.MonitorFromWindow(hwnd, 2)      # MONITOR_DEFAULTTONEAREST
    if not mon:
        return None, None
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if not user32.GetMonitorInfoW(mon, byref(mi)):
        return None, None
    return mon, mi.rcMonitor


# Shell windows that are "fullscreen" by nature (the desktop always covers
# the screen).  Our own strip counts too, should it ever hold the foreground.
_NON_APP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd",
                    "Shell_SecondaryTrayWnd", "PeriphBatteryWidget",
                    "PeriphBatteryTaskbar"}


# Notification state the shell reports while an exclusive-mode D3D app owns
# the screen.  Geometry alone misses the rare title whose window rect comes
# back empty in exclusive mode.
_QUNS_D3D_FULLSCREEN = 3


def _quns_exclusive_fullscreen():
    try:
        state = c_int(0)
        if shell32.SHQueryUserNotificationState(byref(state)) != 0:
            return False
        return state.value == _QUNS_D3D_FULLSCREEN
    except Exception:
        return False


def fullscreen_covers_taskbar(taskbar_hwnd=None):
    """True while a full-screen window hides the taskbar.

    A game going full screen does not move Shell_TrayWnd: the rectangle stays
    on screen and merely ends up under the game, so ``_is_autohidden`` never
    fires.  The strip is topmost, which is exactly why it kept floating over
    the game.  Only the monitor the taskbar lives on matters, so a game on a
    second screen leaves the main bar alone.  Borderless ("windowed
    fullscreen") games are covered too: the foreground window reaching every
    edge of its monitor is the one signal both modes share.
    """
    fg = user32.GetForegroundWindow()
    if not fg:
        return False
    name = ctypes.create_unicode_buffer(64)
    if not user32.GetClassNameW(fg, name, 64):
        return False
    if name.value in _NON_APP_CLASSES:
        return False
    mon, m = _monitor_of(fg)
    if not m:
        return False
    if taskbar_hwnd:
        bar_mon, _bar_rect = _monitor_of(taskbar_hwnd)
        if bar_mon and mon and bar_mon != mon:
            return False
    if _quns_exclusive_fullscreen():
        return True
    # A maximised window also reaches every screen edge (and its frame even
    # overhangs them), but the taskbar is still on screen, so it must not
    # count as fullscreen.  Games in "windowed fullscreen" never carry
    # WS_MAXIMIZE.
    if user32.GetWindowLongW(fg, GWL_STYLE) & WS_MAXIMIZE:
        return False
    r = W.RECT()
    if not user32.GetWindowRect(fg, byref(r)):
        return False
    return not (r.left > m.left + 1 or r.top > m.top + 1
                or r.right < m.right - 1 or r.bottom < m.bottom - 1)


def _toolbar_is_empty(h):
    """True for a ToolbarWindow32 that holds no buttons.

    Windows 11 (with centred icons) keeps a full-width empty toolbar control
    for the pinned-apps area, so its rect spans hundreds of pixels of nothing.
    Counting buttons is the only way to tell that apart from real icons.
    """
    b = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(h, b, 64)
    if b.value != "ToolbarWindow32":
        return False
    try:
        n = user32.SendMessageW(h, 0x0418, 0, 0)      # TB_BUTTONCOUNT
        return int(n) == 0
    except Exception:
        return False


_INK_CACHE = {"value": True}


def _taskbar_ink_white():
    """True when the taskbar reads as dark, so white ink is the right choice.

    The taskbar is translucent, so the theme setting is not a reliable guide --
    a light theme over a dark wallpaper still shows dark pixels.  Sample the
    composited screen instead.  Results are cached because sampling a hidden
    (off-screen) taskbar would read the wallpaper instead.
    """
    r = taskbar_rect()
    if not r:
        return _INK_CACHE["value"]
    sw, sh = screen_size()
    if _is_autohidden(r, sw, sh):
        return _INK_CACHE["value"]
    try:
        hdc = user32.GetDC(None)
        tot = 0
        n = 0
        for fx in (0.15, 0.35, 0.55, 0.75):
            x = int(r.left + (r.right - r.left) * fx)
            y = int(r.top + (r.bottom - r.top) * 0.5)
            c = gdi32.GetPixel(hdc, x, y)
            if c not in (-1, 0xFFFFFFFF):
                b = c & 0xFF
                g = (c >> 8) & 0xFF
                rr = (c >> 16) & 0xFF
                tot += (b * 299 + g * 587 + rr * 114) // 1000
                n += 1
        user32.ReleaseDC(None, hdc)
        if n:
            _INK_CACHE["value"] = (tot / n) < 150
    except Exception:
        pass
    return _INK_CACHE["value"]


def _taskbar_free_span(shell, tr, need=0):
    """Leftmost horizontal gap in the taskbar wide enough for ``need`` pixels.

    Windows 11 lays the taskbar out with a fixed app list plus a tray, so the
    usable space is whatever the other children leave over -- typically the
    stretch between the Start button / app icons and the running-task list.
    Container windows (ReBarWindow32 and friends) span all their children, so
    they are dropped: only leaf windows describe actually occupied pixels.

    The leftmost fitting gap wins over the widest one, because that is the
    stretch that stays empty as Windows centres and grows the icon group.
    """
    if not shell:
        return None
    wins = []

    def cb(h, lp):
        if not user32.IsWindowVisible(h):
            return True
        r = W.RECT()
        if not user32.GetWindowRect(h, byref(r)):
            return True
        if r.right - r.left <= 2:
            return True
        if _toolbar_is_empty(h):
            return True
        wins.append((h, r.left, r.right))
        return True

    try:
        user32.EnumChildWindows(shell, WNDENUMPROC(cb), 0)
    except Exception:
        return None
    if not wins:
        return None

    ancestors = set()
    for h, _a, _b in wins:
        p = user32.GetParent(h)
        guard = 0
        while p and guard < 32:
            ancestors.add(p)
            p = user32.GetParent(p)
            guard += 1

    spans = []
    for h, a, b in wins:
        if h in ancestors:
            continue
        a = max(a, tr.left)
        b = min(b, tr.right)
        if b > a:
            spans.append((a, b))
    if not spans:
        return None

    spans.sort()
    merged = [list(spans[0])]
    for a, b in spans[1:]:
        if a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])

    best = None
    gaps = []
    prev = tr.left
    for a, b in merged:
        if a > prev:
            gaps.append((prev, a))
        prev = max(prev, b)
    if tr.right > prev:
        gaps.append((prev, tr.right))

    for a, b in gaps:
        if b - a >= need:
            return (a, b)
    return max(gaps, key=lambda g: g[1] - g[0]) if gaps else None




def _click_through_for(locked):
    return bool(locked)


class MonitorUI(threading.Thread):
    """Owns the two layered windows and their message loop."""

    def __init__(self, cfg, items, callbacks, add_tray=True):
        super().__init__(daemon=True)
        self.cfg = cfg
        self.items = list(items)
        self.cb = callbacks
        self.add_tray = bool(add_tray)
        self.dw = None
        self.tb = None
        self.workerw = None
        self.ready = threading.Event()
        self._mtx = threading.Lock()
        self._pending_cfg = None
        self._quit = False
        self._tray_added = False
        self._nid = None

    # API ---------------------------------------------------------------
    def update(self, items):
        with self._mtx:
            self.items = list(items)
        if self.dw and self.dw.hwnd:
            user32.PostMessageW(self.dw.hwnd, WM_APP_DATA, 0, 0)

    def apply_config(self, cfg):
        # Take a private copy: the caller (main thread) keeps editing its own
        # dict, and this thread must never see those writes half-applied.
        cfg = copy.deepcopy(cfg)
        with self._mtx:
            self.cfg = cfg
            self._pending_cfg = cfg
        if self.dw and self.dw.hwnd:
            user32.PostMessageW(self.dw.hwnd, WM_APP_CFG, 0, 0)

    def stop(self):
        self._quit = True
        if self.dw and self.dw.hwnd:
            user32.PostMessageW(self.dw.hwnd, WM_APP_QUIT, 0, 0)

    # thread ------------------------------------------------------------
    def run(self):
        try:
            self._create()
            self.ready.set()
            self._loop()
        except Exception:
            import traceback
            try:
                import config
                log_dir = config.BASE_DIR
            except Exception:
                log_dir = os.path.dirname(os.path.abspath(__file__))
            os.makedirs(log_dir, exist_ok=True)
            with open(os.path.join(log_dir, "ui_error.log"), "a",
                      encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S\n"))
                f.write(traceback.format_exc() + "\n")
            self.ready.set()

    def _enabled_items(self):
        dev = self.cfg.get("devices", {})
        out = []
        for it in self.items:
            if dev.get(it["id"], {}).get("enabled", True):
                out.append(it)
        return out

    def _default_pos(self, w, h):
        wc = self.cfg.get("widget", {})
        sw, sh = screen_size()
        tr = taskbar_shown_rect()
        bottom = sh
        if tr:
            if tr.top > 100:            # taskbar at the bottom
                bottom = tr.top
            elif tr.bottom < sh - 100:  # taskbar at the top
                bottom = sh
        scale = wc.get("scale", 1.0)
        x = sw - w - int(40 * scale)
        y = bottom - h - int(36 * scale)
        return max(0, x), max(0, y)

    def _create(self):
        wc = self.cfg.get("widget", {})
        items = self._enabled_items()
        img = render_desktop(items, wc.get("scale", 1.0),
                             wc.get("show_labels", True), wc.get("show_ring", True),
                             wc.get("orientation", "row"))
        w, h = img.size
        x = wc.get("x")
        y = wc.get("y")
        if x is None or y is None:
            x, y = self._default_pos(w, h)
        parent = None
        if wc.get("embed", False):
            self.workerw = find_workerw()
            parent = self.workerw
        self.dw = DesktopWidgetWin("PeriphBatteryWidget", self)
        self.dw.draggable = not wc.get("locked", True)
        self.dw.on_menu = self._show_menu
        self.dw.on_drag_end = self._on_drag
        self._pos = (int(x), int(y))
        self.dw.create(x, y, w, h, parent=parent)
        self.dw.set_image(img)
        locked = wc.get("locked", True)
        self.dw._desktop_layer = bool(locked) and not parent
        self.dw.move(x, y)          # HWND_BOTTOM when locked -> desktop layer
        self.dw.set_click_through(_click_through_for(locked))
        if not wc.get("enabled", True):
            self.dw.show(False)

        tc = self.cfg.get("taskbar", {})
        timg = render_taskbar(items, tc.get("scale", 1.0), not _taskbar_ink_white())
        tw, th = timg.size
        self.tb = TaskbarWin("PeriphBatteryTaskbar", self)
        self.tb.create(0, 0, tw, th)
        self.tb.set_image(timg)
        self.tb.set_click_through(True)
        self._place_taskbar()
        if not tc.get("enabled", False):
            self.tb.show(False)
        user32.SetTimer(self.dw.hwnd, 1, 30000, None)
        # Fast timer that keeps the strip glued to an auto-hiding taskbar.
        user32.SetTimer(self.dw.hwnd, 2, 60, None)
        if self.add_tray:
            self._add_tray()
            # seed the tooltip right away; otherwise it says "外设电量" with no
            # readings until the first refresh lands
            self._update_tray_tip(items)

    def _add_tray(self):
        if getattr(self, "_tray_added", False):
            return
        try:
            nid = NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
            nid.hWnd = self.dw.hwnd
            nid.uID = 1
            nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
            nid.uCallbackMessage = WM_APP_TRAY
            icon, owned = load_app_icon()
            self._tray_icon = icon if owned else None
            nid.hIcon = icon
            nid.szTip = "外设电量"
            if shell32.Shell_NotifyIconW(NIM_ADD, byref(nid)):
                self._tray_added = True
                self._nid = nid
        except Exception:
            self._tray_added = False

    def _update_tray_tip(self, items):
        if not self._tray_added or not self._nid:
            return
        parts = []
        for it in items:
            pct = it.get("pct")
            if pct is not None:
                parts.append("%s %d%%" % (it.get("name", ""), pct))
        tip = "外设电量：" + (" · ".join(parts) if parts else "无数据")
        try:
            self._nid.uFlags = NIF_TIP
            self._nid.szTip = tip[:127]
            shell32.Shell_NotifyIconW(NIM_MODIFY, byref(self._nid))
        except Exception:
            pass

    def notify(self, text, title="外设电量", warning=False):
        """Tray balloon for errors the user should see even with the
        settings window closed (e.g. a config file that cannot be saved)."""
        if not self._tray_added or not self._nid:
            return
        try:
            self._nid.uFlags = NIF_INFO
            self._nid.szInfo = str(text)[:255]
            self._nid.szInfoTitle = str(title)[:63]
            self._nid.dwInfoFlags = NIIF_WARNING if warning else NIIF_INFO
            self._nid.uVersion = 6000       # shared slot: balloon timeout
            shell32.Shell_NotifyIconW(NIM_MODIFY, byref(self._nid))
        except Exception:
            pass

    def _remove_tray(self):
        if self._tray_added and self._nid:
            try:
                shell32.Shell_NotifyIconW(NIM_DELETE, byref(self._nid))
            except Exception:
                pass
            self._tray_added = False
        # only destroy the icon we loaded from app.ico; the exe resource and
        # the shared system icon are not ours to free
        if getattr(self, "_tray_icon", None):
            try:
                user32.DestroyIcon(self._tray_icon)
            except Exception:
                pass
            self._tray_icon = None

    def _tray_click(self, button="left"):
        """Left click opens the settings window, right click shows a menu."""
        if button == "right":
            self._show_tray_menu()
            return
        if self.cb.get("settings"):
            self.cb["settings"]()

    def _show_tray_menu(self):
        if not self.dw:
            return
        menu = user32.CreatePopupMenu()
        wc = self.cfg.get("widget", {})
        tc = self.cfg.get("taskbar", {})
        user32.AppendMenuW(menu, MF_STRING, CMD_SETTINGS, "打开设置…")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(
            menu, MF_STRING | (MF_CHECKED if wc.get("enabled", True) else 0),
            CMD_WIDGET, "桌面小组件")
        user32.AppendMenuW(
            menu, MF_STRING | (MF_CHECKED if tc.get("enabled", False) else 0),
            CMD_TASKBAR, "任务栏显示")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, CMD_REFRESH, "立即刷新")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, CMD_QUIT, "退出程序")
        cmd = self._run_popup(self.dw.hwnd, menu)
        self._command(cmd)

    def _run_popup(self, hwnd, menu):
        """Show ``menu`` at the cursor and return the chosen id.

        TrackPopupMenu only works when the owner is the foreground window,
        but a WS_EX_NOACTIVATE window can never become foreground.  Drop the
        flag and borrow the foreground thread just long enough to show it.
        """
        pt = W.POINT()
        user32.GetCursorPos(byref(pt))
        ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex & ~WS_EX_NOACTIVATE)
        fg = user32.GetForegroundWindow()
        tid_fg = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        tid_me = kernel32.GetCurrentThreadId()
        attached = False
        if tid_fg and tid_fg != tid_me:
            attached = bool(user32.AttachThreadInput(tid_me, tid_fg, True))
        user32.SetForegroundWindow(hwnd)
        cmd = user32.TrackPopupMenu(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON,
                                    pt.x, pt.y, 0, hwnd, None)
        # dismiss the menu cleanly; without this it can linger on screen
        user32.PostMessageW(hwnd, WM_NULL, 0, 0)
        if attached:
            user32.AttachThreadInput(tid_me, tid_fg, False)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex)
        user32.DestroyMenu(menu)
        return cmd

    def _place_taskbar(self):
        """Dock the strip inside the taskbar, following its auto-hide slide."""
        if not self.tb or not self.tb.hwnd:
            return
        tc = self.cfg.get("taskbar", {})
        enabled = bool(tc.get("enabled", False))
        # A full-screen game leaves the taskbar rect where it was (it just
        # covers it), so without this the topmost strip kept floating on top
        # of the game.  Hide it until the game gives the screen back.
        shell = user32.FindWindowW("Shell_TrayWnd", None)
        if shell and fullscreen_covers_taskbar(shell):
            self.tb.show(False)
            return
        raw = taskbar_rect()
        if not raw:
            self.tb.show(False)
            return
        sw, sh = screen_size()
        # An auto-hidden taskbar spends most of its life parked off-screen.
        # Hide with it instead of pinning the strip to a fixed screen edge,
        # which is what made it look like it "did nothing" before.
        if _is_autohidden(raw, sw, sh):
            self.tb.show(False)
            return
        if tc.get("x") is not None and tc.get("y") is not None:
            self.tb.move(int(tc["x"]), int(tc["y"]))
            self.tb.show(enabled)
            return

        tr = raw
        w, h = self.tb.size
        bar_w = tr.right - tr.left
        bar_h = tr.bottom - tr.top

        if bar_w >= bar_h:                      # horizontal taskbar
            free = _taskbar_free_span(shell, tr, w + 6)
            if free and free[1] - free[0] >= w + 6:
                # Anchor near the left end of the gap: Windows 11 grows the
                # centred icon group outwards as apps are opened, so a
                # right-anchored strip would be covered first.
                x = free[0] + min(int(24 * tc.get("scale", 1.0)),
                                  max(0, free[1] - free[0] - w))
                y = tr.top + (bar_h - h) // 2
            else:
                # No gap wide enough: sit just left of the notification area.
                limit = tr.right
                tray = user32.FindWindowExW(shell, None, "TrayNotifyWnd", None)
                if tray:
                    rr = W.RECT()
                    if user32.GetWindowRect(tray, byref(rr)) and rr.left > tr.left:
                        limit = rr.left
                x = max(tr.left + 4, limit - w - 8)
                y = tr.top + (bar_h - h) // 2
        else:                                   # vertical taskbar
            x = tr.left + (bar_w - w) // 2
            y = tr.top + 8
        self.tb.move(x, y)
        self.tb.show(enabled)

    def _follow_taskbar(self):
        """Called on a short timer so the strip slides with the taskbar.

        Repositioning is skipped unless the taskbar actually moved, so a parked
        taskbar costs one GetWindowRect per tick and nothing else.  The
        full-screen state is part of the key: entering or leaving a game does
        not move the taskbar, but it does change whether the strip belongs on
        screen.
        """
        if not self.tb or not self.tb.hwnd:
            return
        tc = self.cfg.get("taskbar", {})
        if not tc.get("enabled", False):
            return
        raw = taskbar_rect()
        shell = user32.FindWindowW("Shell_TrayWnd", None)
        fs = bool(shell and fullscreen_covers_taskbar(shell))
        key = (raw.left, raw.top, raw.right, raw.bottom, fs) if raw else (None, fs)
        if key == getattr(self, "_tb_key", ("init",)):
            return
        self._tb_key = key
        self._place_taskbar()

    def _refresh(self):
        with self._mtx:
            cfg = self.cfg
        wc = cfg.get("widget", {})
        items = self._enabled_items()
        img = render_desktop(items, wc.get("scale", 1.0),
                             wc.get("show_labels", True), wc.get("show_ring", True),
                             wc.get("orientation", "row"))
        if self.dw and self.dw.hwnd:
            if img.size != self.dw.size:
                # A device going from "—" to a real % changes the card width.
                # The default position is right-aligned, so it has to be
                # recomputed for the new size, and ULW must be told the new
                # spot in the same call or the wider image is painted at the
                # old x and the first ring ends up clipped.
                if wc.get("x") is None or wc.get("y") is None:
                    self._pos = self._default_pos(*img.size)
                self.dw.set_image(img, self._pos)
            else:
                self.dw.set_image(img)
            if not wc.get("enabled", True):
                self.dw.show(False)
            else:
                self.dw.show(True)
                self.dw.move(self._dw_x, self._dw_y)
        tc = cfg.get("taskbar", {})
        timg = render_taskbar(items, tc.get("scale", 1.0), not _taskbar_ink_white())
        if self.tb and self.tb.hwnd:
            self.tb.set_image(timg)
            self._place_taskbar()
            if not tc.get("enabled", False):
                self.tb.show(False)
        self._update_tray_tip(items)

    @property
    def _dw_x(self):
        return self._pos[0]

    @property
    def _dw_y(self):
        return self._pos[1]

    _pos = (0, 0)

    def _on_drag(self, x, y):
        """The user finished dragging: hand the new position to the main
        thread, which owns the config.  This thread only keeps its own copy
        in sync for the next paint."""
        x, y = int(x), int(y)
        self._pos = (x, y)
        with self._mtx:
            wc = self.cfg.setdefault("widget", {})
            if wc.get("x") == x and wc.get("y") == y:
                return
            wc["x"], wc["y"] = x, y
            snap = copy.deepcopy(self.cfg)
        cb = self.cb.get("move") or self.cb.get("save")
        if cb:
            # Only the moved coordinates: the main thread merges them into
            # the live config, so a concurrent settings save cannot undo it.
            cb({"widget": {"x": x, "y": y}})

    def _applied_cfg(self):
        with self._mtx:
            cfg = self.cfg
        wc = cfg.get("widget", {})
        x, y = wc.get("x"), wc.get("y")
        if x is None or y is None:
            if self.dw:
                x, y = self._default_pos(*self.dw.size)
            else:
                x, y = 0, 0
        self._pos = (int(x), int(y))
        if self.dw:
            locked = bool(wc.get("locked", True))
            self.dw.draggable = not locked
            self.dw.set_click_through(_click_through_for(locked))
            self.dw.set_desktop_layer(locked)
            self.dw.show(bool(wc.get("enabled", True)))
        self._refresh()

    def _show_menu(self):
        if not self.dw:
            return
        hwnd = self.dw.hwnd
        menu = user32.CreatePopupMenu()
        wc = self.cfg.get("widget", {})
        tc = self.cfg.get("taskbar", {})
        user32.AppendMenuW(menu, MF_STRING, CMD_SETTINGS, "设置…")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING | (MF_CHECKED if wc.get("locked", True) else 0),
                           CMD_LOCK, "锁定位置")
        user32.AppendMenuW(menu, MF_STRING | (MF_CHECKED if wc.get("enabled", True) else 0),
                           CMD_WIDGET, "桌面小组件")
        user32.AppendMenuW(menu, MF_STRING | (MF_CHECKED if tc.get("enabled", False) else 0),
                           CMD_TASKBAR, "任务栏显示")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, CMD_REFRESH, "立即刷新")
        user32.AppendMenuW(menu, MF_STRING, CMD_QUIT, "退出")
        cmd = self._run_popup(hwnd, menu)
        self._command(cmd)

    def _command(self, cmd):
        """Handle one menu choice.

        Only a real configuration change is saved; opening the settings,
        refreshing and quitting must not touch the disk."""
        if not cmd:
            return
        if cmd == CMD_SETTINGS:
            cb = self.cb.get("settings")
            if cb:
                cb()
            return
        if cmd == CMD_REFRESH:
            cb = self.cb.get("refresh")
            if cb:
                cb()
            return
        if cmd == CMD_QUIT:
            cb = self.cb.get("quit")
            if cb:
                cb()
            self.stop()
            return
        new = {}
        with self._mtx:
            wc = self.cfg.setdefault("widget", {})
            tc = self.cfg.setdefault("taskbar", {})
            if cmd == CMD_LOCK:
                wc["locked"] = bool(not wc.get("locked", True))
                new["locked"] = wc["locked"]
                patch = {"widget": {"locked": wc["locked"]}}
            elif cmd == CMD_WIDGET:
                wc["enabled"] = bool(not wc.get("enabled", True))
                new["enabled"] = wc["enabled"]
                patch = {"widget": {"enabled": wc["enabled"]}}
            elif cmd == CMD_TASKBAR:
                tc["enabled"] = bool(not tc.get("enabled", False))
                new["taskbar"] = tc["enabled"]
                patch = {"taskbar": {"enabled": tc["enabled"]}}
            else:
                return
        # Local feedback first, so the change is visible immediately even
        # though the config round-trip happens on the main thread.
        if self.dw:
            if "locked" in new:
                self.dw.draggable = not new["locked"]
                self.dw.set_click_through(_click_through_for(new["locked"]))
                self.dw.set_desktop_layer(new["locked"])
            if "enabled" in new:
                self.dw.show(new["enabled"])
        if "taskbar" in new:
            self._place_taskbar()
        if self.cb.get("save"):
            self.cb["save"](patch)
        self._refresh()

    def _loop(self):
        msg = W.MSG()
        while user32.GetMessageW(byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(byref(msg))
            user32.DispatchMessageW(byref(msg))


class DesktopWidgetWin(LayeredWindow):
    def __init__(self, cls, ui):
        super().__init__(cls, "PeriphBatteryWidget")
        self.ui = ui

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TIMER:
            if int(wparam) == 2:
                # fast timer: follow the taskbar's auto-hide slide
                try:
                    self.ui._follow_taskbar()
                except Exception:
                    pass
            else:
                try:
                    self.ui._refresh()
                except Exception:
                    pass
            return 0
        if msg == WM_APP_DATA:
            try:
                self.ui._refresh()
            except Exception:
                pass
            return 0
        if msg == WM_APP_CFG:
            try:
                self.ui._applied_cfg()
            except Exception:
                pass
            return 0
        if msg == WM_APP_TRAY:
            ev = int(lparam) & 0xFFFF
            if ev == WM_LBUTTONUP:
                self.ui._tray_click("left")
            elif ev in (WM_RBUTTONUP, WM_CONTEXTMENU):
                self.ui._tray_click("right")
            return 0
        if msg == WM_APP_QUIT:
            self.ui._remove_tray()
            if self.ui.tb and self.ui.tb.hwnd:
                user32.DestroyWindow(self.ui.tb.hwnd)
                self.ui.tb.hwnd = None
            user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return super()._wndproc(hwnd, msg, wparam, lparam)


class TaskbarWin(LayeredWindow):
    def __init__(self, cls, ui):
        super().__init__(cls, "PeriphBatteryTaskbar", topmost=True)
        self.ui = ui

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg in (WM_APP_DATA, WM_TIMER):
            try:
                self.ui._refresh()
            except Exception:
                pass
            return 0
        if msg == WM_DESTROY:
            return 0
        return super()._wndproc(hwnd, msg, wparam, lparam)