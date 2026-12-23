# -*- coding: utf-8 -*-
"""Frosted Check-Light popup for the Logitech K750.

Capture and blur the backdrop once on opening. The delayed lux reading can
then be painted over the same glass without capturing the popup itself.
"""
from __future__ import annotations

import ctypes
import math
import os
import threading
import time
from ctypes import byref, c_int
from ctypes import wintypes as W
from itertools import pairwise

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageGrab

from widget import (AC_SRC_ALPHA, BLENDFUNCTION, ULW_ALPHA, WM_DESTROY,
                    LayeredWindow, gdi32, kernel32, user32)

# ---------------------------------------------------------------------------
# layout, in logical pixels at 96 dpi
# ---------------------------------------------------------------------------
CARD_W, CARD_H = 272, 388
MARGIN = 20                    # room for the shadow and blur overscan
RADIUS = 24                    # corner radius
SS = 2                         # supersampling factor for smooth edges

# Logitech Solar App 1.20.28: (lux, needle frame) at each printed tick.
# The glass dial ends at the 500 mark; brighter readings display as 500+.
LUX_SCALE = ((0, 0), (25, 26), (50, 52), (100, 77), (250, 103), (500, 128))
LUX_MAX, LAST_FRAME = LUX_SCALE[-1]
FADE_AFTER = 5000              # ms of visibility before the fade starts
FADE_STEP = 45                 # ms per fade step
FADE_DELTA = 13                # alpha drop per step

FONT_YAHEI = r"C:\Windows\Fonts\msyh.ttc"
FONT_YAHEI_BD = r"C:\Windows\Fonts\msyhbd.ttc"
FONT_SEGOE_SB = r"C:\Windows\Fonts\seguisb.ttf"

# Light and dark glass use different inks for the same readings.
INK = ((20, 35, 56), (250, 252, 255))
MUTED = ((66, 83, 106), (211, 223, 240))
OK = ((0, 133, 99), (83, 238, 188))
WARN = ((177, 99, 0), (255, 202, 102))
BAD = ((205, 65, 53), (255, 143, 123))
DIM = ((213, 96, 12), (255, 164, 82))
FAIR = ((204, 156, 0), (255, 222, 86))
BRIGHT = ((32, 164, 62), (139, 255, 107))

_grain = Image.effect_noise((CARD_W * SS, CARD_H * SS), 2)
_fonts = {}
_popup = None


def _font(path, px):
    px = max(6, int(round(px)))
    key = (path, px)
    f = _fonts.get(key)
    if f is None:
        try:
            f = ImageFont.truetype(path, px)
        except Exception:
            f = ImageFont.load_default()
        _fonts[key] = f
    return f


def level_of(lux, dark=False):
    """Our five colour bands use Logitech's 100 lux daily recommendation."""
    if lux is None:
        return MUTED[dark], "尚未测量"
    if lux >= 250:
        return BRIGHT[dark], "光线极佳"
    if lux >= 100:
        return OK[dark], "光线充足"
    if lux >= 50:
        return FAIR[dark], "光线尚可"
    if lux >= 25:
        return DIM[dark], "光线偏暗"
    return BAD[dark], "光线不足"


def _lux_frame(lux):
    """Interpolate within each interval, rounding down like the original dial."""
    if lux <= 0:
        return 0
    for (low, start), (high, end) in pairwise(LUX_SCALE):
        if lux <= high:
            return start + (lux - low) * (end - start) // (high - low)
    return LAST_FRAME


def _blur(shot):
    """Blur at a fixed logical scale, then discard the shadow margin."""
    w, h = CARD_W + MARGIN * 2, CARD_H + MARGIN * 2
    small = shot.resize((w // 2, h // 2), Image.Resampling.BOX)
    pad = MARGIN // 2
    return small.filter(ImageFilter.GaussianBlur(7)).crop(
        (pad, pad, small.width - pad, small.height - pad))


def _glass(bg, size):
    if bg is None:
        bg = Image.new("RGB", (CARD_W, CARD_H), (172, 196, 225))
    light = bg.convert("L")
    dark = light.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0)) < 135
    # Tint contrasting patches more strongly, e.g. white windows on a dark desktop.
    contrast = light if dark else ImageChops.invert(light)
    opacity = contrast.point(lambda v: 126 + 86 * (v / 255) ** 2)
    tint = Image.new("RGB", (2, 2))
    if dark:
        tint.putdata([(62, 81, 121), (18, 26, 48), (13, 27, 48), (43, 67, 93)])
    else:
        tint.putdata([(255, 255, 255), (215, 231, 255), (224, 232, 255), (230, 255, 251)])
    reflection = tint.resize(bg.size, box=(0.5, 0.5, 1.5, 1.5))
    surface = Image.composite(reflection, bg.convert("RGB"), opacity).resize(size)
    # Use the same fine texture when the sensor replies, so it doesn't shimmer.
    grain = _grain.resize(size, Image.Resampling.NEAREST).convert("RGB")
    return ImageChops.add(surface, grain, offset=-128), dark


def render(snap, k, bg=None):
    """Paint over the blurred desktop at k = display scale * SS."""

    def x(v):
        return round(v * k)

    w, h = x(CARD_W), x(CARD_H)
    card, dark = _glass(bg, (w, h))
    d = ImageDraw.Draw(card, "RGBA")
    ink, muted = INK[dark], MUTED[dark]
    track = (*ink, 46 if dark else 29)
    edge = (255, 255, 255, 88 if dark else 200)
    thin = max(1, x(0.85))
    mid = CARD_W / 2

    def label(px, py, text, size, color, font=FONT_YAHEI, anchor="mm"):
        d.text((x(px), x(py)), text, font=_font(font, size * k), fill=color, anchor=anchor)

    def disc(cx, cy, r, color):
        d.ellipse((x(cx - r), x(cy - r), x(cx + r), x(cy + r)), fill=color)

    def text_color(accent):
        return tuple((3 * c + i) // 4 for c, i in zip(accent, ink))

    # ---- keyboard and dismiss glyph ------------------------------------
    d.rounded_rectangle((x(21), x(22), x(42), x(36)), x(3), outline=ink, width=x(1.4))
    for row in (26, 29):
        for col in range(25, 39, 3):
            disc(col + 0.5, row, 0.65, ink)
    d.line((x(27), x(32), x(36), x(32)), fill=ink, width=x(1.3))
    label(51, 28, "罗技 K750 太阳能键盘", 13.5, ink, FONT_YAHEI_BD, "lm")
    disc(243, 29, 12, (*ink, 20))
    for offset in (-4, 4):
        d.line((x(239), x(29 - offset), x(247), x(29 + offset)), fill=muted, width=x(1.4))

    # ---- lux dial -------------------------------------------------------
    pct = snap.get("pct")
    lux = snap.get("lux")
    colour, text = level_of(lux, dark)
    cy, r, ring = 154, 88, 8

    def polar(angle, radius):
        a = math.radians(angle)
        return mid + radius * math.cos(a), cy + radius * math.sin(a)

    def dial_angle(frame):
        return 135 + 270 * frame / LAST_FRAME

    def tick(frame, mark=None):
        angle = dial_angle(frame)
        major = mark is not None
        p, q = polar(angle, 76), polar(angle, 69 if major else 73)
        d.line(tuple(map(x, p + q)), fill=(*ink, 140 if major else 76),
               width=x(1.5) if major else thin)
        if major:
            label(*polar(angle, 111), str(mark), 10, muted, FONT_SEGOE_SB)

    outer = r + ring / 2
    box = (x(mid - outer), x(cy - outer), x(mid + outer), x(cy + outer))
    d.arc(box, 135, 405, fill=track, width=x(ring))
    # Only paint the outer half of each translucent cap to avoid double tinting.
    for angle, start in ((135, -45), (405, 45)):
        px, py = polar(angle, r)
        half = ring / 2
        d.pieslice((x(px - half), x(py - half), x(px + half), x(py + half)),
                   start, start + 180, fill=track)
    for mark, frame in LUX_SCALE:
        tick(frame, mark)
    for (_, start), (_, end) in pairwise(LUX_SCALE):
        for i in range(1, 8):
            tick(start + (end - start) * i / 8)
    if lux is None:
        value = "—"
    else:
        value = str(lux) if lux <= LUX_MAX else f"{LUX_MAX}+"
        end = dial_angle(_lux_frame(lux))
        d.arc(box, 135, end, fill=colour, width=x(ring))
        disc(*polar(135, r), ring / 2, colour)
        marker = polar(end, r)
        disc(*marker, 10, (*colour, 54))
        disc(*marker, 6.5, colour)
        disc(*marker, 3.5, (255, 255, 255))

    # Sun, reading and unit stay clear of the moving marker at any value.
    disc(mid, 112, 6.5, colour)
    for i in range(8):
        a = math.radians(45 * i)
        dx, dy = math.cos(a), math.sin(a)
        d.line((x(mid + 10 * dx), x(112 + 10 * dy), x(mid + 13 * dx), x(112 + 13 * dy)),
               fill=colour, width=x(2))
    label(mid, 151, value, 44, ink, FONT_SEGOE_SB)
    label(mid, 188, "光照度 · lux", 11, muted)
    badge = tuple((c + 4 * base) // 5 for c, base in zip(colour, INK[not dark]))
    d.rounded_rectangle((x(94), x(207), x(178), x(235)), x(14),
                        fill=(*badge, 205), outline=(*colour, 80), width=thin)
    label(mid, 220, text, 12, text_color(colour), FONT_YAHEI_BD)

    # ---- battery --------------------------------------------------------
    d.rounded_rectangle((x(16), x(252), x(256), x(347)), x(17),
                        fill=(255, 255, 255, 25 if dark else 101),
                        outline=edge, width=thin)
    if pct is None:
        bcol = muted
    elif pct >= 50:
        bcol = OK[dark]
    elif pct >= 20:
        bcol = WARN[dark]
    else:
        bcol = BAD[dark]

    charge = min(100, max(0, pct or 0)) / 100
    d.rounded_rectangle((x(32), x(272), x(51), x(283)), x(3), outline=bcol, width=x(1.4))
    d.rounded_rectangle((x(52.5), x(275), x(54), x(280)), x(1), fill=bcol)
    if charge:
        d.rounded_rectangle((x(35), x(275), x(35 + 13 * charge), x(280)), x(1), fill=bcol)
    label(61, 277, "键盘电量", 12, ink, FONT_YAHEI_BD, "lm")
    label(240, 275, "%d%%" % pct if pct is not None else "—", 22, ink, FONT_SEGOE_SB, "rm")
    d.rounded_rectangle((x(32), x(297), x(240), x(304)), x(3.5), fill=track)
    if charge:
        d.rounded_rectangle((x(32), x(297), x(32 + 208 * charge), x(304)), x(3.5), fill=bcol)

    # ---- status ---------------------------------------------------------
    state = (snap.get("state") or "").upper()
    if state == "LOW":
        status, scol = "电量偏低，请放在光下", BAD[dark]
    elif state:
        status, scol = "充电状态正常", OK[dark]
    else:
        status, scol = "等待键盘上报", muted
    label(32, 324, status, 11, text_color(scol), anchor="lm")
    ts = snap.get("ts") or 0
    when = time.strftime("%H:%M", time.localtime(ts)) if ts else "—"
    label(240, 324, "更新于 " + when, 10.5, muted, anchor="rm")
    label(mid, 366, "按 Check-Light 键刷新 · 轻点关闭", 10, muted)

    # Clip after compositing the translucent strokes, so only the shadow and
    # the rounded corners let unblurred desktop pixels through.
    bounds = (0, 0, w - 1, h - 1)
    d.rounded_rectangle(bounds, x(RADIUS), outline=edge, width=x(1))
    mask = Image.new("L", (w, h))
    ImageDraw.Draw(mask).rounded_rectangle(bounds, x(RADIUS), fill=255)
    pad = x(MARGIN)
    img = Image.new("RGBA", (w + 2 * pad, h + 2 * pad), (6, 17, 37, 0))
    shadow = Image.new("L", img.size)
    shadow.paste(82, (pad, pad + x(5), pad + w, pad + x(5) + h), mask)
    img.putalpha(shadow.filter(ImageFilter.GaussianBlur(x(8))))
    img.paste(card, (pad, pad), mask)
    return img.resize((round(img.width / SS), round(img.height / SS)), Image.LANCZOS)


# ---------------------------------------------------------------------------
# window plumbing
# ---------------------------------------------------------------------------
class _TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [("cbSize", W.DWORD), ("dwFlags", W.DWORD),
                ("hwndTrack", W.HWND), ("dwHoverTime", W.DWORD)]


user32.UnregisterClassW.argtypes = [W.LPCWSTR, W.HINSTANCE]
TME_LEAVE = 0x00000002
WM_MOUSELEAVE = 0x02A3
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_TIMER = 0x0113
WM_APP_REFRESH = 0x8000 + 21

_shcore = None


def _dpi():
    """Real DPI of the primary monitor (192 on a 200% display)."""
    global _shcore
    try:
        if _shcore is None:
            _shcore = ctypes.WinDLL("shcore", use_last_error=True)
        d = c_int(96)
        # 0 = MDT_EFFECTIVE_DPI; the primary monitor is (0, 0)
        if _shcore.GetDpiForMonitor(0, 0, byref(d), byref(c_int())) == 0:
            return max(96, int(d.value))
    except Exception:
        pass
    try:
        return max(96, int(user32.GetDpiForSystem()))
    except Exception:
        return 96


class _Card(LayeredWindow):
    _seq = 0

    def __init__(self, snapshot):
        # An earlier card may still be releasing its window class.
        _Card._seq += 1
        cls = "PeriphBatterySolarCard%d" % _Card._seq
        super().__init__(cls, cls, topmost=True)
        self.snapshot = snapshot
        self.ready = threading.Event()
        self.alpha = 255
        self.fading = False
        self.hover = False
        self.tracking = False
        self.deadline = 0.0
        self._closed = False

    # -- painting -------------------------------------------------------
    def paint(self):
        img = render(self.snapshot() or {}, self.scale * SS, self.bg)
        self.set_image(img, self.pos)

    def _apply_alpha(self):
        # Reuse the existing DIB for all fade frames.
        blend = BLENDFUNCTION(0, 0, self.alpha, AC_SRC_ALPHA)
        size = W.SIZE(*self.size)
        pt_dst = W.POINT(*self.pos)
        pt_src = W.POINT(0, 0)
        user32.UpdateLayeredWindow(self.hwnd, self.hdc_screen, byref(pt_dst),
                                   byref(size), self.mem_dc, byref(pt_src), 0,
                                   byref(blend), ULW_ALPHA)

    # -- lifecycle ------------------------------------------------------
    def start(self):
        self.scale = s = _dpi() / 96.0
        cw = int(round((CARD_W + 2 * MARGIN) * s))
        ch = int(round((CARD_H + 2 * MARGIN) * s))
        screen_w = user32.GetSystemMetrics(0)      # SM_CXSCREEN
        screen_h = user32.GetSystemMetrics(1)      # SM_CYSCREEN
        left = (screen_w - cw) // 2
        top = int(screen_h * 0.58) - ch // 2

        try:
            rect = (left, top, left + cw, top + ch)
            self.bg = _blur(ImageGrab.grab(rect, include_layered_windows=True))
        except (OSError, ValueError):
            self.bg = None
        self.create(left, top, cw, ch)
        self.paint()
        # Being WS_EX_TOPMOST at creation only puts us in the topmost band;
        # another topmost window (QQ, a player, ...) can still sit above us.
        # Ask for the front of that band explicitly.
        user32.SetWindowPos(self.hwnd, -1, left, top, cw, ch,
                            0x0010 | 0x0040)      # SWP_NOACTIVATE|SWP_SHOWWINDOW
        self.deadline = time.time() + FADE_AFTER / 1000.0
        user32.SetTimer(self.hwnd, 1, FADE_STEP, None)
        self.ready.set()

        msg = W.MSG()
        while user32.GetMessageW(byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(byref(msg))
            user32.DispatchMessageW(byref(msg))

    def run(self):
        try:
            self.start()
        except Exception:
            self.ready.set()
        finally:
            self._closed = True
            self.destroy()
            user32.UnregisterClassW(self.cls_name, kernel32.GetModuleHandleW(None))
            if self.mem_dc:
                gdi32.SelectObject(self.mem_dc, self.old_obj)
                gdi32.DeleteObject(self.dib)
                gdi32.DeleteDC(self.mem_dc)
            if self.hdc_screen:
                user32.ReleaseDC(None, self.hdc_screen)
            self.bg = None

    def shutdown(self):
        if self.hwnd:
            user32.PostMessageW(self.hwnd, 0x0010, 0, 0)   # WM_CLOSE

    def refresh(self):
        self.alpha = 255
        self.fading = False
        self.paint()
        self.deadline = time.time() + FADE_AFTER / 1000.0

    # -- messages -------------------------------------------------------
    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_DESTROY:
            self.hwnd = None
            user32.PostQuitMessage(0)
            return 0
        if msg == WM_MOUSEMOVE:
            if not self.tracking:
                self.tracking = True
                tme = _TRACKMOUSEEVENT()
                tme.cbSize = ctypes.sizeof(_TRACKMOUSEEVENT)
                tme.dwFlags = TME_LEAVE
                tme.hwndTrack = hwnd
                user32.TrackMouseEvent(byref(tme))
            self.hover = True
            if self.fading:
                self.fading = False
                self.alpha = 255
                self._apply_alpha()
            return 0
        if msg == WM_MOUSELEAVE:
            self.tracking = False
            self.hover = False
            self.deadline = time.time() + FADE_AFTER / 1000.0
            return 0
        if msg == WM_LBUTTONDOWN:
            self.shutdown()
            return 0
        if msg == WM_TIMER:
            self._tick()
            return 0
        if msg == WM_APP_REFRESH:
            self.refresh()
            return 0
        return LayeredWindow._wndproc(self, hwnd, msg, wparam, lparam)

    def _tick(self):
        if self.fading:
            self.alpha -= FADE_DELTA
            if self.alpha <= 4:
                self.shutdown()
                return
            self._apply_alpha()
            return
        if not self.hover and time.time() >= self.deadline:
            self.fading = True


# ---------------------------------------------------------------------------
# public API
# ---------------------------------------------------------------------------
def show(master, snapshot):
    """Pop the card up, or refresh it when it is already on screen."""
    global _popup
    try:
        if (_popup is not None and not _popup._closed and _popup.hwnd
                and user32.IsWindow(_popup.hwnd)):
            _popup.snapshot = snapshot
            user32.PostMessageW(_popup.hwnd, WM_APP_REFRESH, 0, 0)
            return _popup
    except Exception:
        pass
    card = _Card(snapshot)
    t = threading.Thread(target=card.run, daemon=True, name="solar-card")
    _popup = card
    t.start()
    return card


def refresh_if_open(snapshot):
    """Redraw only if the card is still on screen."""
    try:
        if (_popup is not None and not _popup._closed and _popup.hwnd
                and user32.IsWindow(_popup.hwnd)):
            _popup.snapshot = snapshot
            user32.PostMessageW(_popup.hwnd, WM_APP_REFRESH, 0, 0)
            return True
    except Exception:
        pass
    return False


def close():
    global _popup
    try:
        if _popup is not None:
            _popup.shutdown()
    except Exception:
        pass
    _popup = None


# ---------------------------------------------------------------------------
# preview: python solar_popup.py [lux] [pct]
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import sys
    lux = int(sys.argv[1]) if len(sys.argv) > 1 else 538
    pct = int(sys.argv[2]) if len(sys.argv) > 2 else 94
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    s = _dpi() / 96.0
    fake_bg = Image.new("RGB", (2, 3))
    fake_bg.putdata([(21, 54, 90), (16, 24, 53), (31, 119, 223),
                     (65, 44, 142), (14, 28, 70), (20, 127, 150)])
    snap = {"pct": pct, "lux": lux, "state": "LOW" if pct < 20 else "GOOD", "ts": time.time()}
    img = render(snap, s * SS, _blur(fake_bg))
    out = os.path.join(os.environ.get("TEMP", "."), "solar_card_preview.png")
    img.save(out)
    print("dpi=%d scale=%.2f size=%s -> %s" % (_dpi(), s, img.size, out))
