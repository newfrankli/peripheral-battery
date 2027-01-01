# -*- coding: utf-8 -*-
"""Verify the settings dialog save path end to end without clicking.

Creates the dialog in-process, flips every control, calls _save(), then checks
that config.json on disk really changed and that a MonitorUI picks it up.
"""
import ctypes
import json
import os
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))

import tkinter as tk
import config
import collectors
import widget as wui
from settings_ui import SettingsDialog

ok = True


def check(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("  " + extra if extra else ""))
    if not cond:
        ok = False


# ---- baseline -------------------------------------------------------------
base = config.load()
base["devices"]["keyboard"]["enabled"] = True
base["devices"]["gamepad"]["enabled"] = True
base["widget"].update(enabled=True, locked=True, show_labels=True,
                      show_ring=True, scale=1.4)
base["taskbar"].update(enabled=False, scale=1.0)
base["poll_seconds"] = 30
# Tests run against a throwaway config dir where autostart defaults to False.
# Seed it with True so the dialog's "turn it off" path has something to change
# (that is what makes the on_autostart callback fire).
base["autostart"] = True
config.save(base)

root = tk.Tk()
root.withdraw()
saved = {}
autostart_calls = []


def on_save(patch):
    # mimic App._save_config: merge the change set into the live config,
    # then persist the merged result
    merged = config.apply_patch(patch)
    saved["cfg"] = merged


dlg = SettingsDialog(
    root,
    on_save=on_save,
    on_autostart=lambda v: autostart_calls.append(v),
    on_refresh=lambda: saved.setdefault("refresh", True),
    on_quit=lambda: saved.setdefault("quit", True),
)
items = collectors.collect_all({k: True for k in ("mouse", "headset", "keyboard", "gamepad")})
dlg.show(config.load(), items)
root.update()
print("dialog built, items:", [(i["id"], i["pct"]) for i in items])

# ---- flip every control ---------------------------------------------------
print("\n[1] 关闭键盘与手柄，改动其它设置后保存")
dlg.vars["dev_keyboard"].set(False)
dlg.vars["dev_gamepad"].set(False)
dlg.vars["widget_locked"].set(False)
dlg.vars["show_labels"].set(False)
dlg.vars["scale"].set(1.8)
dlg.vars["taskbar_enabled"].set(True)
dlg.vars["taskbar_scale"].set(1.3)
dlg.vars["poll"].set(120)
dlg.vars["autostart"].set(False)
dlg._save()
root.update()

on_disk = json.load(open(config.CONFIG_PATH, encoding="utf-8"))
check("键盘开关写入", on_disk["devices"]["keyboard"]["enabled"] is False)
check("手柄开关写入", on_disk["devices"]["gamepad"]["enabled"] is False)
check("鼠标/耳机仍开启",
      on_disk["devices"]["mouse"]["enabled"] and on_disk["devices"]["headset"]["enabled"])
check("锁定关闭写入", on_disk["widget"]["locked"] is False)
check("设备名隐藏写入", on_disk["widget"]["show_labels"] is False)
check("缩放写入 1.8", abs(on_disk["widget"]["scale"] - 1.8) < 0.01,
      str(on_disk["widget"]["scale"]))
check("任务栏开启写入", on_disk["taskbar"]["enabled"] is True)
check("任务栏缩放 1.3", abs(on_disk["taskbar"]["scale"] - 1.3) < 0.01)
check("刷新间隔 120", on_disk["poll_seconds"] == 120)
check("自启回调被调用一次且为 False", autostart_calls == [False], str(autostart_calls))
check("on_save 回调触发", "cfg" in saved)
check("提示文字已更新", "已保存" in dlg.hint.cget("text"), dlg.hint.cget("text"))

# ---- the widget honours the new config ------------------------------------
print("\n[2] 用新配置启动组件，确认只渲染启用的两台设备")
cfg = config.load()
ui = wui.MonitorUI(cfg, items, callbacks={}, add_tray=False)
ui.start()
ui.ready.wait(5)
time.sleep(1.0)
shown = [it["id"] for it in ui._enabled_items()]
check("只渲染鼠标与耳机", shown == ["mouse", "headset"], str(shown))
wx, wy = ui.dw.pos
ww, wh = ui.dw.size
check("解锁后不穿透", not ui.dw._click_through,
      "click_through=%s" % ui.dw._click_through)
import shot
shot.grab((wx - 30, wy - 30, wx + ww + 30, wy + wh + 30))[0].save("_debug/cfg_switch.png")
ui.stop()
time.sleep(0.8)

# ---- reset position ------------------------------------------------------
print("\n[3] 重置位置")
cfg2 = config.load()
cfg2["widget"]["x"] = 500
cfg2["widget"]["y"] = 500
config.save(cfg2)
dlg.cfg = config.load()
dlg._reset_pos()
root.update()
after = json.load(open(config.CONFIG_PATH, encoding="utf-8"))
check("x/y 已清空", after["widget"]["x"] is None and after["widget"]["y"] is None)

# ---- restore -------------------------------------------------------------
print("\n[4] 还原默认配置")
cfg3 = config.load()
cfg3["devices"]["keyboard"]["enabled"] = True
cfg3["devices"]["gamepad"]["enabled"] = True
cfg3["widget"].update(enabled=True, locked=True, show_labels=True,
                      show_ring=True, scale=1.4, x=None, y=None)
cfg3["taskbar"]["enabled"] = False
cfg3["taskbar"]["scale"] = 1.0
cfg3["poll_seconds"] = 30
# Config file only: registering/removing the real scheduled task belongs to
# the app, not to a test run against a throwaway config directory.
cfg3["autostart"] = True
config.save(cfg3)
print("  restored:", json.dumps({k: cfg3[k] for k in ("poll_seconds", "autostart")},
                                ensure_ascii=False))

root.destroy()
print("\n结论:", "全部通过" if ok else "**有失败项**")
sys.exit(0 if ok else 1)
