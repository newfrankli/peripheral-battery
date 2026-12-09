# -*- coding: utf-8 -*-
"""Tray icon regression: our icon, left click = settings, right click = menu.

The menu is modal, so it is opened from the UI thread (via a posted tray
message) and inspected from this thread, then dismissed with ESC.
"""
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
shell32 = wui.shell32

FAILED = []


def check(name, cond, extra=""):
    print(("  [OK]   " if cond else "  [FAIL] ") + name + ("  " + extra if extra else ""))
    if not cond:
        FAILED.append(name)


class NOTIFYICONIDENTIFIER(ctypes.Structure):
    _fields_ = [("cbSize", W.DWORD), ("hWnd", W.HWND), ("uID", W.UINT),
                ("guidItem", ctypes.c_ubyte * 16)]


def tray_rect(hwnd, uid=1):
    try:
        shell32.Shell_NotifyIconGetRect.argtypes = [
            ctypes.POINTER(NOTIFYICONIDENTIFIER), ctypes.POINTER(W.RECT)]
        shell32.Shell_NotifyIconGetRect.restype = ctypes.c_long
        nii = NOTIFYICONIDENTIFIER()
        nii.cbSize = ctypes.sizeof(NOTIFYICONIDENTIFIER)
        nii.hWnd = hwnd
        nii.uID = uid
        r = W.RECT()
        hr = shell32.Shell_NotifyIconGetRect(byref(nii), byref(r))
        if hr == 0 and (r.right - r.left) > 0:
            return (r.left, r.top, r.right, r.bottom)
    except Exception as e:
        print("  (GetRect failed: %s)" % e)
    return None


def popup_menus():
    found = []

    def cb(h, lp):
        b = ctypes.create_unicode_buffer(128)
        u.GetClassNameW(h, b, 128)
        if b.value == "#32768" and u.IsWindowVisible(h):
            r = W.RECT()
            u.GetWindowRect(h, byref(r))
            found.append((h, (r.left, r.top, r.right, r.bottom)))
        return True

    u.EnumWindows(wui.WNDENUMPROC(cb), 0)
    return found


def menu_texts(hmenu):
    """Read every item label out of a popup menu handle."""
    out = []
    n = u.GetMenuItemCount(hmenu)
    for i in range(n):
        buf = ctypes.create_unicode_buffer(256)
        u.GetMenuStringW(hmenu, i, buf, 256, 0x00000400)  # MF_BYPOSITION
        out.append(buf.value)
    return out


def menu_of_window(hwnd):
    # the popup menu a #32768 window is showing
    return u.SendMessageW(hwnd, 0x01E1, 0, 0)   # MN_GETHMENU


# ---------------------------------------------------------------- setup
cfg = config.load()
cfg["widget"].update(enabled=True, locked=True, x=600, y=600, scale=1.4)
cfg["taskbar"]["enabled"] = True
config.save(cfg)

items = collectors.collect_all({k: True for k in ("mouse", "headset", "keyboard", "gamepad")})
seen = {"settings": 0, "save": 0, "refresh": 0, "quit": 0}


def on_settings():
    seen["settings"] += 1


ui = wui.MonitorUI(
    config.load(), items,
    callbacks={"settings": on_settings,
               "save": lambda c: seen.__setitem__("save", seen["save"] + 1),
               "refresh": lambda: seen.__setitem__("refresh", seen["refresh"] + 1),
               "quit": lambda: seen.__setitem__("quit", seen["quit"] + 1)},
    add_tray=True)
ui.start()
ui.ready.wait(5)
time.sleep(1.5)

try:
    # 1. the tray icon exists and came from app.ico
    print("[1] 托盘图标")
    check("托盘图标已注册", getattr(ui, "_tray_added", False) is True)
    check("图标来自 app.ico（自持句柄）", getattr(ui, "_tray_icon", None) is not None,
          str(getattr(ui, "_tray_icon", None)))
    paths = wui.app_icon_paths()
    check("能找到 app.ico", any(os.path.exists(p) for p in paths), str(paths))

    # 2. left click opens settings, does not open a menu
    print("[2] 左键 = 打开主界面")
    seen["settings"] = 0
    u.PostMessageW(ui.dw.hwnd, wui.WM_APP_TRAY, 1, wui.WM_LBUTTONUP)
    time.sleep(0.9)
    check("左键触发了 settings 回调", seen["settings"] == 1, "calls=%d" % seen["settings"])
    check("左键没有弹菜单", len(popup_menus()) == 0)

    # 3. right click opens the menu
    print("[3] 右键 = 菜单（含「退出程序」）")
    seen["settings"] = 0
    box = {}

    def fire():
        u.PostMessageW(ui.dw.hwnd, wui.WM_APP_TRAY, 1, wui.WM_RBUTTONUP)

    threading.Thread(target=fire, daemon=True).start()
    time.sleep(1.2)
    menus = popup_menus()
    check("右键弹出了菜单", len(menus) == 1, str(menus))
    if menus:
        h, rect = menus[0]
        box["rect"] = rect
        box["h"] = h
        hm = menu_of_window(h)
        labels = menu_texts(hm) if hm else []
        print("  菜单项:", [x for x in labels if x])
        check("菜单含「退出程序」", any("退出程序" in x for x in labels), str(labels))
        check("菜单含「打开设置」", any("设置" in x for x in labels), str(labels))
        check("菜单含「立即刷新」", any("刷新" in x for x in labels), str(labels))
        # snapshot for the report
        x0 = max(0, rect[0] - 40)
        y0 = max(0, rect[1] - 40)
        x1 = min(2560, rect[2] + 40)
        y1 = min(1600, rect[3] + 40)
        shot.grab((x0, y0, x1, y1))[0].save("_debug/tray_menu.png")
        print("  截图 _debug/tray_menu.png", (x0, y0, x1, y1))
        # dismiss
        u.PostMessageW(h, 0x0100, 0x1B, 0)
        time.sleep(0.2)
        u.PostMessageW(h, 0x0101, 0x1B, 0)
        time.sleep(0.6)
    check("菜单已关闭", len(popup_menus()) == 0)

    # 4. the tray icon really is in the notification area
    print("[4] 通知区位置")
    tr = tray_rect(ui.dw.hwnd)
    if tr:
        print("  托盘图标矩形:", tr)
        check("图标矩形在屏幕内", tr[0] >= 0 and tr[1] >= 0 and tr[2] <= 2560)
    else:
        print("  (Windows 把图标折叠进溢出区，拿不到矩形——不影响功能)")

    # 5. the tooltip carries the readings
    print("[5] 托盘提示文本")
    tip = ui._nid.szTip if getattr(ui, "_nid", None) else ""
    print("  tip:", tip)
    check("提示里有电量百分比", "%" in tip)

finally:
    ui.stop()
    time.sleep(1.0)
    c = config.load()
    c["widget"].update(enabled=True, locked=True, x=None, y=None)
    config.save(c)

print("")
print("RESULT: %s" % ("ALL OK" if not FAILED else "FAILED: " + ", ".join(FAILED)))
sys.exit(1 if FAILED else 0)
