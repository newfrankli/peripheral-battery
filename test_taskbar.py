# -*- coding: utf-8 -*-
"""Verify the optional taskbar strip: placement, non-overlap, rendering."""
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
import shot
import widget as wui

u = wui.user32
ok = True


def check(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("  " + extra if extra else ""))
    if not cond:
        ok = False


def rect_of(hwnd):
    r = W.RECT()
    u.GetWindowRect(hwnd, byref(r))
    return (r.left, r.top, r.right, r.bottom)


def wait_taskbar_stable(timeout=3.0):
    """Wait until the auto-hiding taskbar stops mid-slide.

    An auto-hide bar spends ~300ms sliding; sampling it during the slide
    makes the "visible iff on screen" assertion flaky.
    """
    deadline = time.time() + timeout
    last = None
    steady = 0
    while time.time() < deadline:
        r = wui.taskbar_rect()
        state = None if not r else wui._is_autohidden(r, *wui.screen_size())
        if state == last:
            steady += 1
            if steady >= 2:
                return state
        else:
            steady = 0
            last = state
        time.sleep(0.12)
    return last


cfg = config.load()
cfg["widget"].update(enabled=True, locked=True, x=None, y=None)
cfg["taskbar"].update(enabled=True, scale=1.0, x=None, y=None)
config.save(cfg)

items = collectors.collect_all({k: True for k in ("mouse", "headset", "keyboard", "gamepad")})
ui = wui.MonitorUI(config.load(), items, callbacks={}, add_tray=False)
ui.start()
ui.ready.wait(5)
time.sleep(1.2)

print("[1] 任务栏条")
tb = ui.tb
check("窗口已创建", bool(tb and tb.hwnd))
# let the bar finish whatever slide it was in before we compare states
wait_taskbar_stable()
raw_tr = wui.taskbar_rect()
on_screen = bool(raw_tr) and not wui._is_autohidden(raw_tr, *wui.screen_size())
# the strip follows the bar on a 60ms timer, so give it a beat to catch up
for _ in range(12):
    if bool(u.IsWindowVisible(tb.hwnd)) == on_screen:
        break
    time.sleep(0.12)
check("跟随任务栏：栏在屏上则条可见，栏隐藏则条隐藏",
      bool(u.IsWindowVisible(tb.hwnd)) == on_screen,
      "taskbar on-screen=%s strip visible=%s"
      % (on_screen, bool(u.IsWindowVisible(tb.hwnd))))
check("鼠标穿透（不抢点击）", tb._click_through)
tr = wui.taskbar_shown_rect()
check("拿到任务栏矩形", bool(tr), str(tr) if tr else "")
if raw_tr:
    print("     原始矩形: (%d,%d,%d,%d)"
          % (raw_tr.left, raw_tr.top, raw_tr.right, raw_tr.bottom))
x, y, w, h = tb.pos[0], tb.pos[1], tb.size[0], tb.size[1]
trb = (tr.left, tr.top, tr.right, tr.bottom) if tr else None
print("     任务栏:", trb, " 电量条: (%d,%d) %dx%d" % (x, y, w, h))

if trb and on_screen:
    inside = (x >= trb[0] and y >= trb[1] and x + w <= trb[2] and y + h <= trb[3])
    check("停靠在任务栏条带内", inside,
          "strip=(%d,%d,%d,%d) taskbar=%s" % (x, y, x + w, y + h, trb))
    # must not cover the notification area when it sits on the taskbar band
    if inside:
        tray = u.FindWindowExW(u.FindWindowW("Shell_TrayWnd", None), None,
                               "TrayNotifyWnd", None)
        if tray:
            tx0, ty0, tx1, ty1 = rect_of(tray)
            overlap = not (x + w <= tx0 or x >= tx1)
            check("不压住通知区域", not overlap, "tray x=%d..%d" % (tx0, tx1))

check("宽高合理", w > 60 and 10 < h < 60, "%dx%d" % (w, h))

# must not cover the desktop widget at the bottom-right
try:
    wc = config.load().get("widget", {})
    wimg = wui.render_desktop(items, wc.get("scale", 1.0),
                              wc.get("show_labels", True),
                              wc.get("show_ring", True), "row")
    ww, wh = wimg.size
    sw2, sh2 = wui.screen_size()
    wx = wc.get("x")
    wy = wc.get("y")
    if wx is None or wy is None:
        wx = sw2 - ww - int(40 * wc.get("scale", 1.0))
        wy = sh2 - wh - int(36 * wc.get("scale", 1.0))
    overlap = not (x + w <= wx or x >= wx + ww or y + h <= wy or y >= wy + wh)
    check("不遮挡桌面小组件", not overlap,
          "strip=(%d,%d,%d,%d) widget=(%d,%d,%d,%d)"
          % (x, y, w, h, wx, wy, ww, wh))
except Exception as e:
    check("不遮挡桌面小组件（检查失败）", False, str(e))

print("\n[2] 渲染内容")
img = wui.render_taskbar(items, 1.0)
check("有内容", img.size[0] > 40 and img.size[1] > 10, str(img.size))
alpha = img.split()[3]
check("背景半透明（不是纯实心块）", alpha.getextrema()[0] < 250,
      "alpha min=%d" % alpha.getextrema()[0])

print("\n[2b] 任务栏滑出时停靠在栏内（会短暂移动鼠标到屏幕边缘）")


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


_old = W.POINT()
u.GetCursorPos(byref(_old))
sw0, sh0 = wui.screen_size()
raw0 = wui.taskbar_rect()
edge_y = 0 if (raw0 and raw0.top <= 0) else sh0 - 1
for _ in range(3):
    for _y in (edge_y + 12, edge_y + 5, edge_y + 1, edge_y):
        u.SetCursorPos(sw0 // 2, _y)
        time.sleep(0.15)
    time.sleep(0.5)
    raw1 = wui.taskbar_rect()
    if raw1 and not wui._is_autohidden(raw1, *wui.screen_size()):
        break
u.SetCursorPos(_old.x, _old.y)
time.sleep(0.5)

raw1 = wui.taskbar_rect()
shown = bool(raw1) and not wui._is_autohidden(raw1, *wui.screen_size())
if shown:
    t1 = (raw1.left, raw1.top, raw1.right, raw1.bottom)
    sx, sy, sw_, sh_ = tb.pos[0], tb.pos[1], tb.size[0], tb.size[1]
    check("任务栏滑出后电量条可见", bool(u.IsWindowVisible(tb.hwnd)))
    check("电量条在任务栏条带内",
          sx >= t1[0] and sy >= t1[1] and sx + sw_ <= t1[2] and sy + sh_ <= t1[3],
          "strip=(%d,%d,%d,%d) taskbar=%s" % (sx, sy, sx + sw_, sy + sh_, t1))
    # it must sit in the empty stretch, not on top of app icons
    shot.grab((t1[0], t1[1], t1[2], t1[3]))[0].save("_debug/taskbar_band.png")
    print("     _debug/taskbar_band.png")
else:
    print("     任务栏没能滑出（可能被其它程序占用边缘），跳过此项")

print("\n[3] 截图")
shot.grab((max(0, x - 320), max(0, y - 70), min(2560, x + w + 30),
           min(1600, y + h + 60)))[0].save("_debug/taskbar_strip.png")
print("     _debug/taskbar_strip.png")

print("\n[3b] 全屏游戏时让位（不浮在游戏上）")
sw3, sh3 = wui.screen_size()
bar3 = wui.W.RECT(0, sh3 - 48, sw3, sh3)      # a taskbar that stays on screen
try:
    import unittest.mock as _mock
    with _mock.patch.object(wui, "taskbar_rect", return_value=bar3), \
            _mock.patch.object(wui, "fullscreen_covers_taskbar", return_value=True):
        for _ in range(20):
            ui._follow_taskbar()
            if not u.IsWindowVisible(tb.hwnd):
                break
            time.sleep(0.05)
        check("全屏时电量条隐藏", not u.IsWindowVisible(tb.hwnd))
    for _ in range(20):
        want3 = (not wui._is_autohidden(wui.taskbar_rect() or bar3,
                                        *wui.screen_size())
                 and not wui.fullscreen_covers_taskbar(
                     u.FindWindowW("Shell_TrayWnd", None)))
        ui._follow_taskbar()
        if bool(u.IsWindowVisible(tb.hwnd)) == want3:
            break
        time.sleep(0.05)
    check("退出全屏后恢复与任务栏一致",
          bool(u.IsWindowVisible(tb.hwnd)) == want3, "want=%s" % want3)
except Exception as e:
    check("全屏让位（检查失败）", False, str(e))

print("\n[4] 关闭后隐藏")
c2 = config.load()
c2["taskbar"]["enabled"] = False
config.save(c2)
ui.apply_config(c2)
time.sleep(0.8)
check("关闭后不可见", not u.IsWindowVisible(tb.hwnd))

ui.stop()
time.sleep(0.8)

print("\n[5] 还原（默认关闭任务栏条）")
c3 = config.load()
c3["taskbar"]["enabled"] = False
c3["widget"].update(x=None, y=None, locked=True)
config.save(c3)

print("\n结论:", "全部通过" if ok else "**有失败项**")
sys.exit(0 if ok else 1)
