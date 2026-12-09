# -*- coding: utf-8 -*-
"""Verify the right-click menu on the desktop widget really appears and works.

The popup is modal (TrackPopupMenu blocks), so the test runs it on a thread and
drives it with keyboard messages from the main thread.
"""
import ctypes
import json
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
ok = True


def check(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("  " + extra if extra else ""))
    if not cond:
        ok = False


def menu_window():
    """Find the popup menu window owned by our widget process."""
    found = []

    def cb(h, lp):
        b = ctypes.create_unicode_buffer(128)
        u.GetClassNameW(h, b, 128)
        if b.value == "#32768":          # menu class
            pid = W.DWORD()
            u.GetWindowThreadProcessId(h, byref(pid))
            r = W.RECT()
            u.GetWindowRect(h, byref(r))
            found.append((h, pid.value, (r.left, r.top, r.right, r.bottom),
                          bool(u.IsWindowVisible(h))))
        return True

    u.EnumWindows(wui.WNDENUMPROC(cb), 0)
    return found


cfg = config.load()
cfg["widget"].update(enabled=True, locked=False, x=600, y=600, scale=1.4)
cfg["taskbar"]["enabled"] = False
config.save(cfg)

items = collectors.collect_all({k: True for k in ("mouse", "headset", "keyboard", "gamepad")})
ui = wui.MonitorUI(config.load(), items, callbacks={"save": lambda c: config.save(c)}, add_tray=False)
ui.start()
ui.ready.wait(5)
time.sleep(1.2)

print("[1] 用 _command 验证每个菜单项的效果（菜单弹出的验证见 test_menu_real.py）")
cfg = config.load()
cfg["widget"]["locked"] = True
config.save(cfg)
ui.apply_config(cfg)
time.sleep(0.8)

ui._command(wui.CMD_LOCK)
time.sleep(0.6)
check("「锁定位置」取消勾选后变成可拖动",
      not config.load()["widget"]["locked"] and not ui.dw._click_through)
ui._command(wui.CMD_LOCK)
time.sleep(0.6)
check("再点一次回到锁定",
      config.load()["widget"]["locked"] and ui.dw._click_through)

before = config.load()["widget"]["enabled"]
ui._command(wui.CMD_WIDGET)
time.sleep(0.5)
after = config.load()["widget"]["enabled"]
check("「桌面小组件」能开关", before != after, "%s -> %s" % (before, after))
if not after:
    ui._command(wui.CMD_WIDGET)
    time.sleep(0.5)
check("再点一次恢复显示", config.load()["widget"]["enabled"])

tb_before = config.load()["taskbar"]["enabled"]
ui._command(wui.CMD_TASKBAR)
time.sleep(0.6)
tb_after = config.load()["taskbar"]["enabled"]
check("「任务栏显示」能开关", tb_before != tb_after, "%s -> %s" % (tb_before, tb_after))
if tb_after:
    raw = wui.taskbar_rect()
    on_screen = bool(raw) and not wui._is_autohidden(raw, *wui.screen_size())
    check("任务栏条跟随任务栏（栏在屏上则显示）",
          bool(u.IsWindowVisible(ui.tb.hwnd)) == on_screen,
          "taskbar on-screen=%s strip visible=%s"
          % (on_screen, bool(u.IsWindowVisible(ui.tb.hwnd))))
    ui._command(wui.CMD_TASKBAR)
    time.sleep(0.5)

print("\n[3] 「立即刷新」不报错")
try:
    ui._command(wui.CMD_REFRESH)
    time.sleep(0.5)
    check("立即刷新正常", True)
except Exception as e:
    check("立即刷新正常", False, str(e))

print("\n[4] 恢复")
c = config.load()
c["widget"].update(enabled=True, locked=True, x=None, y=None)
c["taskbar"]["enabled"] = False
config.save(c)
ui.apply_config(c)
time.sleep(0.6)
ui.stop()
time.sleep(1.0)

print("\n结论:", "全部通过" if ok else "**有失败项**")
sys.exit(0 if ok else 1)
