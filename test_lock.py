# -*- coding: utf-8 -*-
"""Verify lock/unlock behaviour: z-order, click-through, drag, persistence."""
import ctypes
import json
import os
import sys
import time
from ctypes import wintypes as W, byref

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))

import config
import collectors
import widget as wui

u = wui.user32
ok = True


def check(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("  " + extra if extra else ""))
    if not cond:
        ok = False


def z_index(hwnd):
    order = []

    def cb(h, lp):
        if u.IsWindowVisible(h):
            order.append(h)
        return True

    u.EnumWindows(wui.WNDENUMPROC(cb), 0)
    if hwnd not in order:
        return None, len(order)
    return order.index(hwnd) + 1, len(order)


def hit(hwnd, x, y):
    """WindowFromPoint on a solid pixel should return our widget or its child."""
    u.WindowFromPoint.argtypes = [W.POINT]
    u.WindowFromPoint.restype = ctypes.c_void_p
    h = u.WindowFromPoint(W.POINT(x, y))
    cur = h
    for _ in range(6):
        if not cur:
            break
        if cur == hwnd:
            return True
        cur = u.GetParent(cur)
    return False


def opaque_point(img, ox, oy):
    """Find a screen point on a strongly opaque pixel."""
    w, h = img.size
    px = img.load()
    for y in range(0, h, 3):
        for x in range(0, w, 3):
            if px[x, y][3] > 240:
                return ox + x, oy + y
    return None


def current_image(ui):
    wc = config.load().get("widget", {})
    return wui.render_desktop(ui._enabled_items(), wc.get("scale", 1.0),
                              wc.get("show_labels", True),
                              wc.get("show_ring", True),
                              wc.get("orientation", "row"))


cfg = config.load()
cfg["devices"]["keyboard"]["enabled"] = True
cfg["devices"]["gamepad"]["enabled"] = True
cfg["widget"].update(enabled=True, locked=True, x=700, y=700, scale=1.4)
cfg["taskbar"]["enabled"] = False
config.save(cfg)

items = collectors.collect_all({k: True for k in ("mouse", "headset", "keyboard", "gamepad")})
ui = wui.MonitorUI(config.load(), items,
                   callbacks={"save": lambda c: config.save(c)}, add_tray=False)
ui.start()
ui.ready.wait(5)
time.sleep(1.2)

print("[1] 锁定状态")
zw, total = z_index(ui.dw.hwnd)
check("z 序贴近底层", zw is not None and zw > total - 6, "%d/%d" % (zw or -1, total))
check("鼠标穿透已开启", ui.dw._click_through)
ex = u.GetWindowLongW(ui.dw.hwnd, -20) & 0xFFFFFFFF
check("WS_EX_TRANSPARENT 已设置", bool(ex & 0x20), hex(ex))
check("WS_EX_TOOLWINDOW 已设置", bool(ex & 0x80), hex(ex))
check("WS_EX_NOACTIVATE 已设置", bool(ex & 0x08000000), hex(ex))
check("WS_EX_LAYERED 已设置", bool(ex & 0x80000), hex(ex))

img = current_image(ui)
pt = opaque_point(img, *ui.dw.pos)
if pt:
    check("锁定时不拦截鼠标（点击穿透到桌面）", not hit(ui.dw.hwnd, *pt), str(pt))

pos_before = ui.dw.pos
# try to drag: should do nothing while locked
u.SendMessageW(ui.dw.hwnd, 0x0201, 1, (pos_before[1] << 16) | (pos_before[0] & 0xFFFF))
u.SendMessageW(ui.dw.hwnd, 0x0200, 1, ((pos_before[1] + 60) << 16) | ((pos_before[0] + 60) & 0xFFFF))
u.SendMessageW(ui.dw.hwnd, 0x0202, 0, ((pos_before[1] + 60) << 16) | ((pos_before[0] + 60) & 0xFFFF))
time.sleep(0.6)
check("锁定状态拖动无效", ui.dw.pos == pos_before, "%s -> %s" % (pos_before, ui.dw.pos))

print("\n[2] 解锁")
c2 = config.load()
c2["widget"]["locked"] = False
config.save(c2)
ui.apply_config(c2)
time.sleep(1.0)
zw2, total2 = z_index(ui.dw.hwnd)
check("解锁后不再贴底", zw2 is not None and zw2 < zw, "%d -> %d" % (zw, zw2))
check("穿透已关闭", not ui.dw._click_through)
ex2 = u.GetWindowLongW(ui.dw.hwnd, -20) & 0xFFFFFFFF
check("WS_EX_TRANSPARENT 已清除", not (ex2 & 0x20), hex(ex2))
img2 = current_image(ui)
pt2 = opaque_point(img2, *ui.dw.pos)
if pt2:
    check("解锁后实心像素可命中组件", hit(ui.dw.hwnd, *pt2), str(pt2))

print("\n[3] 解锁后拖动")
start = ui.dw.pos
x0, y0 = start
drag_from = pt2 or (x0 + 40, y0 + 40)
orig_cursor = W.POINT()
u.GetCursorPos(byref(orig_cursor))
u.SetCursorPos(*drag_from)
time.sleep(0.25)
u.SendMessageW(ui.dw.hwnd, 0x0201, 1, 0)   # WM_LBUTTONDOWN reads GetCursorPos
time.sleep(0.2)
u.SetCursorPos(drag_from[0] + 120, drag_from[1] + 90)
time.sleep(0.15)
u.SendMessageW(ui.dw.hwnd, 0x0200, 1, 0)   # WM_MOUSEMOVE reads GetCursorPos
time.sleep(0.3)
u.SendMessageW(ui.dw.hwnd, 0x0202, 0, 0)   # WM_LBUTTONUP
time.sleep(0.8)
u.SetCursorPos(orig_cursor.x, orig_cursor.y)
moved = ui.dw.pos != start
check("拖动后位置改变", moved, "%s -> %s" % (start, ui.dw.pos))
if moved:
    disk = json.load(open(config.CONFIG_PATH, encoding="utf-8"))
    check("新位置已写入配置",
          disk["widget"]["x"] == ui.dw.pos[0] and disk["widget"]["y"] == ui.dw.pos[1],
          "disk=%s,%s" % (disk["widget"]["x"], disk["widget"]["y"]))
import shot
wx, wy = ui.dw.pos
ww, wh = ui.dw.size
shot.grab((wx - 30, wy - 30, wx + ww + 30, wy + wh + 30))[0].save("_debug/unlocked.png")

print("\n[4] 重新锁定")
c3 = config.load()
c3["widget"]["locked"] = True
config.save(c3)
ui.apply_config(c3)
time.sleep(1.0)
zw3, total3 = z_index(ui.dw.hwnd)
check("重新贴底", zw3 is not None and zw3 > total3 - 6, "%d/%d" % (zw3 or -1, total3))
check("穿透恢复", ui.dw._click_through)

print("\n[5] 右键菜单的「锁定位置」也能切换层级")
ui._command(wui.CMD_LOCK)          # -> unlocked
time.sleep(1.0)
zw4, _ = z_index(ui.dw.hwnd)
check("菜单解锁后升到普通层", zw4 is not None and zw4 < 10, "%d" % (zw4 or -1))
check("菜单解锁后不穿透", not ui.dw._click_through)
ui._command(wui.CMD_LOCK)          # -> locked again
time.sleep(1.0)
zw5, total5 = z_index(ui.dw.hwnd)
check("菜单再锁定回到贴底", zw5 is not None and zw5 > total5 - 6,
      "%d/%d" % (zw5 or -1, total5))
check("菜单再锁定恢复穿透", ui.dw._click_through)
disk2 = json.load(open(config.CONFIG_PATH, encoding="utf-8"))
check("菜单切换已写盘", disk2["widget"]["locked"] is True)

ui.stop()
time.sleep(0.8)

print("\n[5] 还原")
c4 = config.load()
c4["widget"].update(x=None, y=None, locked=True)
config.save(c4)

print("\n结论:", "全部通过" if ok else "**有失败项**")
sys.exit(0 if ok else 1)
