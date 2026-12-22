# -*- coding: utf-8 -*-
"""Win10-style popup for the Logitech K750.

Shown when the Check-Light key is pressed: a slim frosted card with a round
lux dial on top and a battery indicator below, fading out after a few seconds.

It is a layered window painted with PIL, not a tkinter window, because a
layered window can carry per-pixel alpha: that buys genuinely smooth rounded
corners, a soft drop shadow, and a frosted-glass card (the desktop behind it
is grabbed, blurred and veiled with white -- the same trick Windows 10's
acrylic uses, done by hand so it works on top of any layered window).
"""
from __future__ import annotations

import ctypes
import math
import os
import threading
import time
from ctypes import byref, c_int
from ctypes import wintypes as W

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageGrab

from widget import (AC_SRC_ALPHA, BLENDFUNCTION, ULW_ALPHA, LayeredWindow,
                    gdi32, kernel32, user32)

# ---------------------------------------------------------------------------
# layout, in logical pixels at 96 dpi
# ---------------------------------------------------------------------------
CARD_W, CARD_H = 250, 496
MARGIN = 16                    # room for the shadow
RADIUS = 13                    # corner radius
SS = 2                         # supersampling factor for smooth edges

LUX_MAX = 1200
FADE_AFTER = 5000              # ms of visibility before the fade starts
FADE_STEP = 45                 # ms per fade step
FADE_DELTA = 13                # alpha drop per step

FONT_YAHEI = r"C:\Windows\Fonts\msyh.ttc"
FONT_YAHEI_BD = r"C:\Windows\Fonts\msyhbd.ttc"
FONT_SEGOE = r"C:\Windows\Fonts\segoeui.ttf"
FONT_SEGOE_SB = r"C:\Windows\Fonts\seguisb.ttf"

INK = (26, 26, 26)
MUTED = (134, 134, 134)
SUBTLE = (118, 118, 118)
TRACK = (232, 232, 232)
TICK = (219, 219, 219)
HAIR = (232, 232, 232)
OK = (46, 158, 68)
WARN = (224, 161, 0)
BAD = (201, 75, 75)
INFO = (62, 154, 214)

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


def level_of(lux):
    """(colour, text) graded with the thresholds the Logitech app used."""
    if lux is None:
        return (185, 185, 185), "尚未测量"
    if lux >= 450:
        return OK, "光线充足"
    if lux >= 310:
        return INFO, "光线良好"
    if lux >= 190:
        return WARN, "光线偏暗"
    return BAD, "光线不足"


def _rounded_mask(size, box, radius, supersample=SS):
    """Antialiased rounded-rectangle mask via supersampling."""
    w, h = size
    big = Image.new("L", (w * supersample, h * supersample), 0)
    d = ImageDraw.Draw(big)
    d.rounded_rectangle([box[0] * supersample, box[1] * supersample,
                         box[2] * supersample, box[3] * supersample],
                        radius=radius * supersample, fill=255)
    return big.resize((w, h), Image.LANCZOS)


def render(snap, k, bg=None):
    """Paint the card.  `k` is render pixels per logical pixel; `bg` is the
    already-blurred desktop behind the card, sized for the card area."""
    cw = int(round((CARD_W + 2 * MARGIN) * k))
    ch = int(round((CARD_H + 2 * MARGIN) * k))

    def x(v):
        return v * k

    left, top = x(MARGIN), x(MARGIN)
    right, bottom = x(MARGIN + CARD_W), x(MARGIN + CARD_H)
    rad = x(RADIUS)

    img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))

    # ---- drop shadow ---------------------------------------------------
    sh = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle(
        [left, top + x(4), right, bottom + x(6)], radius=rad,
        fill=(0, 0, 0, 86))
    sh = sh.filter(ImageFilter.GaussianBlur(x(7)))
    img = Image.alpha_composite(img, sh)

    # ---- frosted glass card --------------------------------------------
    card = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    if bg is not None:
        # bg is exactly the card area, so it goes down at the card origin --
        # pasting it at (left, top) would shift the blurred backdrop inwards
        # and leave a white seam along the top and left edges.
        card.paste(bg, (int(round(left)), int(round(top))))
    else:
        ImageDraw.Draw(card).rectangle([left, top, right, bottom],
                                       fill=(255, 255, 255, 255))
    veil = Image.new("RGBA", (cw, ch), (255, 255, 255, 0))
    vd = ImageDraw.Draw(veil)
    vd.rectangle([left, top, right, bottom], fill=(255, 255, 255, 220))
    card = Image.alpha_composite(card, veil)

    mask = _rounded_mask((cw, ch), (left, top, right, bottom), rad)
    img.paste(card, (0, 0), mask)

    d = ImageDraw.Draw(img)

    # 1px light border, the way Win10 acrylic panels are edged
    d.rounded_rectangle([left, top, right, bottom], radius=rad,
                        outline=(255, 255, 255, 235), width=max(1, int(x(1))))

    mid = (left + right) / 2.0

    # ---- header --------------------------------------------------------
    d.text((mid, top + x(22)), "K750 太阳能键盘",
           font=_font(FONT_YAHEI_BD, 11.5 * k), fill=INK, anchor="mm")
    d.text((mid, top + x(45)), "Logitech Wireless Solar Keyboard",
           font=_font(FONT_SEGOE, 7.5 * k), fill=MUTED, anchor="mm")

    # ---- lux dial -------------------------------------------------------
    pct = snap.get("pct")
    lux = snap.get("lux")
    colour, text = level_of(lux)
    ratio = 0.0 if not lux else min(1.0, max(0.0, lux / float(LUX_MAX)))

    cx, cy = mid, top + x(173)
    r = x(74)
    ring = max(2, int(x(7)))
    box = [cx - r, cy - r, cx + r, cy + r]
    d.arc(box, 135, 405, fill=TRACK, width=ring)
    if ratio > 0.002:
        d.arc(box, 135, 135 + 270 * ratio, fill=colour, width=ring)

    for i in range(11):
        ang = math.radians(135 + 27 * i)
        rr = r - x(15)
        d.line([cx + rr * math.cos(ang), cy + rr * math.sin(ang),
                cx + (rr - x(5)) * math.cos(ang),
                cy + (rr - x(5)) * math.sin(ang)],
               fill=TICK, width=max(1, int(x(1))))

    ang = math.radians(135 + 270 * ratio)
    d.line([cx, cy,
            cx + (r - x(7)) * math.cos(ang),
            cy + (r - x(7)) * math.sin(ang)],
           fill=colour, width=max(2, int(x(2.5))))
    hr = x(4)
    d.ellipse([cx - hr, cy - hr, cx + hr, cy + hr], fill=colour)

    big = "%d" % lux if lux is not None else "—"
    d.text((cx, cy + x(38)), big, font=_font(FONT_SEGOE_SB, 25 * k),
           fill=INK, anchor="mm")
    d.text((cx, cy + x(60)), "lux（光强）", font=_font(FONT_YAHEI, 8.5 * k),
           fill=MUTED, anchor="mm")
    d.text((cx, cy + x(80)), text, font=_font(FONT_YAHEI_BD, 9.5 * k),
           fill=colour, anchor="mm")

    # ---- battery --------------------------------------------------------
    d.line([left + x(24), top + x(287), right - x(24), top + x(287)],
           fill=HAIR, width=max(1, int(x(1))))
    d.text((mid, top + x(306)), "电量", font=_font(FONT_YAHEI, 8.5 * k),
           fill=MUTED, anchor="mm")

    bw, bh = x(126), x(54)
    bx = mid - bw / 2.0
    by = top + x(322)
    if pct is None:
        bcol = (196, 196, 196)
    elif pct >= 50:
        bcol = OK
    elif pct >= 20:
        bcol = WARN
    else:
        bcol = BAD

    body = max(2, int(x(2.5)))
    d.rounded_rectangle([bx, by, bx + bw, by + bh], radius=x(4),
                        outline=bcol, width=body)
    d.rounded_rectangle([bx + bw + x(3), by + bh / 2 - x(8),
                         bx + bw + x(9), by + bh / 2 + x(8)],
                        radius=x(2), fill=bcol)
    fill_w = 0 if not pct else max(0.0, (bw - x(9)) * min(100, pct) / 100.0)
    if fill_w > x(4):
        d.rounded_rectangle([bx + x(4.5), by + x(4.5),
                             bx + x(4.5) + fill_w, by + bh - x(4.5)],
                            radius=x(2), fill=bcol)

    label = "%d%%" % pct if pct is not None else "—"
    d.text((bx + bw / 2, by + bh / 2), label,
           font=_font(FONT_SEGOE_SB, 19 * k),
           fill=(255, 255, 255) if fill_w > bw * 0.45 else INK, anchor="mm")

    # ---- status ---------------------------------------------------------
    state = (snap.get("state") or "").upper()
    if state == "LOW":
        status, scol = "电量偏低，请放在光下", BAD
    elif state:
        status, scol = "充电状态正常", OK
    else:
        status, scol = "等待键盘上报", MUTED
    d.text((mid, top + x(402)), status, font=_font(FONT_YAHEI, 8.5 * k),
           fill=scol, anchor="mm")

    ts = snap.get("ts") or 0
    when = time.strftime("%H:%M", time.localtime(ts)) if ts else "—"
    d.text((mid, top + x(424)), "更新于 " + when,
           font=_font(FONT_YAHEI, 7.5 * k), fill=SUBTLE, anchor="mm")

    d.text((mid, bottom - x(18)), "按 Check-Light 键查看 · 轻点关闭",
           font=_font(FONT_YAHEI, 7.5 * k), fill=SUBTLE, anchor="mm")

    return img.resize((int(round(cw / SS)), int(round(ch / SS))),
                      Image.LANCZOS)


# ---------------------------------------------------------------------------
# window plumbing
# ---------------------------------------------------------------------------
class _TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [("cbSize", W.DWORD), ("dwFlags", W.DWORD),
                ("hwndTrack", W.HWND), ("dwHoverTime", W.DWORD)]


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
    _alive = []          # keep WNDPROC objects alive for as long as the class

    def __init__(self, snapshot):
        # A window class can only be registered once per name.  Registering
        # the same name again silently fails and leaves the old WNDPROC bound
        # to it -- if that callback has been collected the window is created
        # but never painted.  A fresh name per card avoids the trap entirely.
        _Card._seq += 1
        cls = "PeriphBatterySolarCard%d" % _Card._seq
        super().__init__(cls, cls, topmost=True)
        _Card._alive.append(self)
        if len(_Card._alive) > 8:
            del _Card._alive[:-8]
        self.snapshot = snapshot
        self.ready = threading.Event()
        self.raw = None
        self.size = (0, 0)
        self.dib_size = None
        self.alpha = 255
        self.fading = False
        self.hover = False
        self.tracking = False
        self.deadline = 0.0
        self._closed = False

    # -- painting -------------------------------------------------------
    def paint(self, first=False):
        snap = self.snapshot() or {}
        s = _dpi() / 96.0
        k = s * SS
        cw = int(round((CARD_W + 2 * MARGIN) * s))
        ch = int(round((CARD_H + 2 * MARGIN) * s))
        x0 = (self.win_x + int(round(MARGIN * s)))
        y0 = (self.win_y + int(round(MARGIN * s)))
        bg = None
        if first:
            try:
                # The blurred backdrop must be exactly the card area: the
                # renderer puts it down at the card origin inside the shadow
                # margin, so anything larger would smear into the margin.
                gw = int(round(CARD_W * k))
                gh = int(round(CARD_H * k))
                sw_px = int(round(CARD_W * s))
                sh_px = int(round(CARD_H * s))
                shot = ImageGrab.grab((x0, y0, x0 + sw_px, y0 + sh_px))
                shot = shot.convert("RGBA").resize((gw, gh), Image.LANCZOS)
                bg = shot.filter(ImageFilter.GaussianBlur(max(4, gw * 0.035)))
                self.bg = bg
            except Exception:
                self.bg = None
        else:
            bg = getattr(self, "bg", None)

        img = render(snap, k, bg)
        self.size = img.size
        self.raw = _premultiplied(img)
        self.upload()
        self.blit(self.alpha, (self.win_x, self.win_y))

    def upload(self):
        """Copy the rendered pixels into the layered window's DIB."""
        if not self.hwnd or self.raw is None:
            return
        if self.size != self.dib_size:
            self._make_dib(self.size[0], self.size[1])
            self.dib_size = self.size
        ctypes.memmove(self.bits, self.raw, len(self.raw))

    def blit(self, alpha, pos):
        if not self.hwnd or self.raw is None:
            return
        blend = BLENDFUNCTION()
        blend.BlendOp = 0
        blend.BlendFlags = 0
        blend.SourceConstantAlpha = max(0, min(255, alpha))
        blend.AlphaFormat = AC_SRC_ALPHA
        size = W.SIZE(self.size[0], self.size[1])
        pt_dst = W.POINT(int(pos[0]), int(pos[1]))
        pt_src = W.POINT(0, 0)
        user32.UpdateLayeredWindow(self.hwnd, self.hdc_screen, byref(pt_dst),
                                   byref(size), self.mem_dc, byref(pt_src), 0,
                                   byref(blend), ULW_ALPHA)

    # -- lifecycle ------------------------------------------------------
    def start(self):
        s = _dpi() / 96.0
        cw = int(round((CARD_W + 2 * MARGIN) * s))
        ch = int(round((CARD_H + 2 * MARGIN) * s))
        screen_w = user32.GetSystemMetrics(0)      # SM_CXSCREEN
        screen_h = user32.GetSystemMetrics(1)      # SM_CYSCREEN
        self.win_x = (screen_w - cw) // 2
        self.win_y = int(screen_h * 0.58) - ch // 2

        self.create(self.win_x, self.win_y, cw, ch)
        self.paint(first=True)
        # Being WS_EX_TOPMOST at creation only puts us in the topmost band;
        # another topmost window (QQ, a player, ...) can still sit above us.
        # Ask for the front of that band explicitly.
        user32.SetWindowPos(self.hwnd, -1, self.win_x, self.win_y, cw, ch,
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
            try:
                self.destroy()
            except Exception:
                pass
            self._closed = True

    def shutdown(self):
        if self.hwnd:
            user32.PostMessageW(self.hwnd, 0x0010, 0, 0)   # WM_CLOSE

    def refresh(self):
        self.paint(first=False)
        self.alpha = 255
        self.fading = False
        self.hover = False
        self.deadline = time.time() + FADE_AFTER / 1000.0
        self.blit(255, (self.win_x, self.win_y))

    # -- messages -------------------------------------------------------
    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_MOUSEMOVE:
            if not self.tracking:
                self.tracking = True
                tme = _TRACKMOUSEEVENT()
                tme.cbSize = ctypes.sizeof(_TRACKMOUSEEVENT)
                tme.dwFlags = TME_LEAVE
                tme.hwndTrack = hwnd
                user32.TrackMouseEvent(byref(tme))
            self.hover = True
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
            self.blit(self.alpha, (self.win_x, self.win_y))
            return
        if not self.hover and time.time() >= self.deadline:
            self.fading = True


def _premultiplied(img):
    r, g, b, a = img.split()
    rgb = Image.merge("RGB", (r, g, b))
    pre = Image.new("RGB", img.size, (0, 0, 0))
    pre.paste(rgb, (0, 0), a)
    pr, pg, pb = pre.split()
    out = Image.merge("RGBA", (pb, pg, pr, a))      # BGRA in memory
    return out.tobytes("raw", "RGBA")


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
    s = _dpi() / 96.0
    fake_bg = Image.new("RGBA", (int(round(CARD_W * s * SS)),
                                 int(round(CARD_H * s * SS))), (44, 48, 56, 255))
    fb = ImageDraw.Draw(fake_bg)
    for i in range(0, int(CARD_W * s * SS), 40):
        fb.rectangle([i, 0, i + 12, int(CARD_H * s * SS)], fill=(38, 42, 50, 255))
    img = render({"pct": pct, "lux": lux, "state": "GOOD", "ts": time.time()},
                 s * SS, fake_bg)
    out = os.path.join(os.environ.get("TEMP", "."), "solar_card_preview.png")
    img.save(out)
    print("dpi=%d scale=%.2f size=%s -> %s" % (_dpi(), s, img.size, out))
