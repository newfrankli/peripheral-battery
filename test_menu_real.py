# -*- coding: utf-8 -*-
"""Send a real right-click at the widget and see whether a popup menu appears."""
import ctypes
import os
import sys
import threading
import time
from ctypes import wintypes as W, byref

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))

import config
import collectors
import shot
import widget as wui

u = wui.user32


class MI(ctypes.Structure):
    _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("mouseData", W.DWORD),
                ("dwFlags", W.DWORD), ("time", W.DWORD),
                ("dwExtraInfo", ctypes.c_void_p)]


class IN(ctypes.Structure):
    class U(ctypes.Union):
        _fields_ = [("mi", MI)]

    _anonymous_ = ("u",)
    _fields_ = [("type", W.DWORD), ("u", U)]


u.SendInput.argtypes = [W.UINT, ctypes.POINTER(IN), ctypes.c_int]
SW, SH = 2560, 1600


def rclick(x, y):
    def send(flags):
        mi = MI(int(x * 65535 / SW), int(y * 65535 / SH), 0, flags, 0, None)
        u.SendInput(1, byref(IN(0, IN.U(mi))), ctypes.sizeof(IN))
        time.sleep(0.12)
    send(0x0001 | 0x8000)      # move
    send(0x0008)               # right down
    send(0x0010)               # right up


def menus():
    found = []

    def cb(h, lp):
        b = ctypes.create_unicode_buffer(128)
        u.GetClassNameW(h, b, 128)
        if b.value in ("#32768", "PopupMenu"):
            r = W.RECT()
            u.GetWindowRect(h, byref(r))
            found.append((h, b.value, (r.left, r.top, r.right, r.bottom),
                          bool(u.IsWindowVisible(h))))
        return True

    u.EnumWindows(wui.WNDENUMPROC(cb), 0)
    return found


cfg = config.load()
cfg["widget"].update(enabled=True, locked=False, x=600, y=600, scale=1.4)
config.save(cfg)

# dismiss any leftover popup menus from earlier runs
u.keybd_event(0x1B, 0, 0, 0)
time.sleep(0.1)
u.keybd_event(0x1B, 0, 0x0002, 0)
time.sleep(0.5)

items = collectors.collect_all({k: True for k in ("mouse", "headset", "keyboard", "gamepad")})
ui = wui.MonitorUI(config.load(), items, callbacks={"save": lambda c: config.save(c)}, add_tray=False)
ui.start()
ui.ready.wait(5)
time.sleep(1.5)

x0, y0 = ui.dw.pos
wc = config.load().get("widget", {})
img = wui.render_desktop(ui._enabled_items(), wc.get("scale", 1.0),
                         wc.get("show_labels", True), wc.get("show_ring", True),
                         "row")
px = img.load()
target = None
for yy in range(0, img.size[1], 2):
    for xx in range(0, img.size[0], 2):
        if px[xx, yy][3] > 240:
            target = (x0 + xx, y0 + yy)
            break
    if target:
        break
print("widget at", ui.dw.pos, "size", ui.dw.size)
print("right-click at solid pixel", target)
print("click_through:", ui.dw._click_through, "draggable:", ui.dw.draggable)
print("alpha at target:", img.load()[target[0] - x0, target[1] - y0])
u.WindowFromPoint.argtypes = [W.POINT]
u.WindowFromPoint.restype = ctypes.c_void_p
hw = u.WindowFromPoint(W.POINT(*target))
b = ctypes.create_unicode_buffer(128)
u.GetClassNameW(hw, b, 128)
print("WindowFromPoint ->", hex(hw or 0), b.value, "== ours:", hw == ui.dw.hwnd)

clicked = {"at": None}


# The menu blocks, so fire the click from another thread and poll for the popup.
def do_click():
    rclick(*target)
    clicked["at"] = time.time()


t = threading.Thread(target=do_click, daemon=True)
t.start()
time.sleep(1.2)

found = menus()
print("menus:", found)
vis = [m for m in found if m[3]]
print("visible menus:", len(vis))
if vis:
    h, cls, rect, _ = vis[0]
    print("  menu class=%s rect=%s" % (cls, rect))
    shot.grab((max(0, rect[0] - 60), max(0, rect[1] - 60),
               min(2560, rect[2] + 260), min(1600, rect[3] + 60)))[0].save(
        "_debug/menu_real.png")
    print("  saved _debug/menu_real.png")
    u.PostMessageW(h, 0x0100, 0x1B, 0)
    time.sleep(0.2)
    u.PostMessageW(h, 0x0101, 0x1B, 0)
else:
    # maybe it appeared and vanished instantly; screenshot the area anyway
    shot.grab((max(0, target[0] - 100), max(0, target[1] - 100),
               min(2560, target[0] + 400), min(1600, target[1] + 400)))[0].save(
        "_debug/menu_real.png")
    print("  no menu; saved _debug/menu_real.png")

time.sleep(0.8)
ui.stop()
time.sleep(0.8)

c = config.load()
c["widget"].update(enabled=True, locked=True, x=None, y=None)
config.save(c)


# ---- second pass: actually click a menu item -------------------------------
print("\n[2] 真实点击菜单里的「锁定位置」")
cfg = config.load()
cfg["widget"].update(enabled=True, locked=False, x=600, y=600, scale=1.4)
config.save(cfg)
ui2 = wui.MonitorUI(config.load(), items, callbacks={"save": lambda c: config.save(c)}, add_tray=False)
ui2.start()
ui2.ready.wait(5)
time.sleep(1.5)

x0, y0 = ui2.dw.pos
img = wui.render_desktop(ui2._enabled_items(), 1.4, True, True, "row")
px = img.load()
target = None
for yy in range(0, img.size[1], 2):
    for xx in range(0, img.size[0], 2):
        if px[xx, yy][3] > 240:
            target = (x0 + xx, y0 + yy)
            break
    if target:
        break

threading.Thread(target=lambda: rclick(*target), daemon=True).start()
time.sleep(1.2)
found = [m for m in menus() if m[3]]
if found:
    h, cls, rect, _ = found[0]
    print("  menu at", rect)
    # "锁定位置" is the 3rd row: 设置… / separator / 锁定位置
    # item height ~ 46px at 200% DPI; click ~70px below the top edge
    item_y = rect[1] + 72
    item_x = rect[0] + 80
    print("  clicking item at", (item_x, item_y))
    u.PostMessageW(h, 0x0200, 0, (item_y << 16) | (item_x & 0xFFFF))
    time.sleep(0.15)
    u.PostMessageW(h, 0x0201, 1, (item_y << 16) | (item_x & 0xFFFF))
    time.sleep(0.1)
    u.PostMessageW(h, 0x0202, 0, (item_y << 16) | (item_x & 0xFFFF))
    time.sleep(1.0)
    print("  locked now:", config.load()["widget"]["locked"])
else:
    print("  menu did not appear")

time.sleep(0.5)
ui2.stop()
time.sleep(0.8)
c = config.load()
c["widget"].update(enabled=True, locked=True, x=None, y=None)
config.save(c)
