# -*- coding: utf-8 -*-
"""Stress test: many refreshes and config flips must not leak windows or memory."""
import ctypes
import ctypes.wintypes
import gc
import os
import sys
import time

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


def widget_windows():
    """Only this process's widget windows (the real app may be running too)."""
    me = os.getpid()
    found = []

    def cb(h, lp):
        b = ctypes.create_unicode_buffer(128)
        u.GetClassNameW(h, b, 128)
        if b.value in ("PeriphBatteryWidget", "PeriphBatteryTaskbar"):
            pid = ctypes.wintypes.DWORD()
            u.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if pid.value == me:
                found.append(h)
        return True

    u.EnumWindows(wui.WNDENUMPROC(cb), 0)
    return found


def gdi_objects():
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = ctypes.c_void_p
    u.GetGuiResources.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    u.GetGuiResources.restype = ctypes.c_uint
    return u.GetGuiResources(k.GetCurrentProcess(), 0)


def user_objects():
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = ctypes.c_void_p
    u.GetGuiResources.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    u.GetGuiResources.restype = ctypes.c_uint
    return u.GetGuiResources(k.GetCurrentProcess(), 1)


cfg = config.load()
cfg["devices"] = {k: {"enabled": True} for k in ("mouse", "headset", "keyboard", "gamepad")}
cfg["widget"].update(enabled=True, locked=True, x=None, y=None, scale=1.4)
cfg["taskbar"]["enabled"] = True
config.save(cfg)

items = collectors.collect_all({k: True for k in ("mouse", "headset", "keyboard", "gamepad")})
ui = wui.MonitorUI(config.load(), items, callbacks={"save": lambda c: None}, add_tray=False)
ui.start()
ui.ready.wait(5)
time.sleep(1.2)

print("[1] 基线")
base_wins = len(widget_windows())
base_gdi = gdi_objects()
base_usr = user_objects()
print("     窗口 %d  GDI %d  USER %d" % (base_wins, base_gdi, base_usr))
check("只创建 2 个窗口", base_wins == 2, str(base_wins))

print("\n[2] 连续刷新 120 次")
for i in range(120):
    ui._refresh()
    if i % 30 == 0:
        time.sleep(0.05)
time.sleep(1.0)
gc.collect()
after_refresh_gdi = gdi_objects()
after_refresh_usr = user_objects()
check("刷新后窗口数量不变", len(widget_windows()) == 2,
      str(len(widget_windows())))
check("GDI 对象未泄漏", after_refresh_gdi - base_gdi < 20,
      "%d -> %d" % (base_gdi, after_refresh_gdi))
check("USER 对象未泄漏", after_refresh_usr - base_usr < 20,
      "%d -> %d" % (base_usr, after_refresh_usr))

print("\n[3] 反复切换配置 60 次")
for i in range(60):
    c = config.load()
    c["widget"]["locked"] = bool(i % 2)
    c["widget"]["enabled"] = True
    c["taskbar"]["enabled"] = bool(i % 3)
    c["widget"]["show_labels"] = bool(i % 2 == 0)
    c["widget"]["scale"] = 1.0 + 0.4 * (i % 3) / 2.0
    config.save(c)
    ui.apply_config(c)
    if i % 20 == 0:
        time.sleep(0.1)
time.sleep(1.2)
gc.collect()
check("切换后窗口数量仍为 2", len(widget_windows()) == 2,
      str(len(widget_windows())))
g3 = gdi_objects()
u3 = user_objects()
check("GDI 仍稳定", g3 - base_gdi < 40, "%d -> %d" % (base_gdi, g3))
check("USER 仍稳定", u3 - base_usr < 40, "%d -> %d" % (base_usr, u3))

print("\n[4] 反复改设备开关 40 次")
for i in range(40):
    c = config.load()
    c["devices"]["keyboard"]["enabled"] = bool(i % 2)
    c["devices"]["gamepad"]["enabled"] = bool(i % 2 == 0)
    config.save(c)
    ui.apply_config(c)
time.sleep(1.0)
gc.collect()
check("设备开关切换后窗口仍为 2", len(widget_windows()) == 2,
      str(len(widget_windows())))

print("\n[5] 恢复")
c = config.load()
c["devices"] = {k: {"enabled": True, "label": collectors.NAMES[k]}
                for k in ("mouse", "headset", "keyboard", "gamepad")}
c["widget"].update(enabled=True, locked=True, show_labels=True,
                   show_ring=True, scale=1.4, x=None, y=None)
c["taskbar"]["enabled"] = False
config.save(c)
ui.apply_config(c)
time.sleep(0.6)

ui.stop()
time.sleep(1.0)
check("退出后窗口全部销毁", len(widget_windows()) == 0,
      str(len(widget_windows())))

print("\n结论:", "全部通过" if ok else "**有失败项**")
sys.exit(0 if ok else 1)
