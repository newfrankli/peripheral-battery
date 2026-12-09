# -*- coding: utf-8 -*-
"""Automated acceptance check. Appends one report block per run to verify_log.md.

Runs headless: checks the running app process, its windows, live battery data,
screenshots, and z-order / click-through invariants.
"""
from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
from ctypes import wintypes as W, byref

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    pass

import config
import collectors
import shot
import widget as wui

u = wui.user32
LOG = os.path.join(HERE, "verify_log.md")
SHOT_DIR = os.path.join(HERE, "verify_shots")


def cls(h):
    b = ctypes.create_unicode_buffer(128)
    u.GetClassNameW(h, b, 128)
    return b.value


def title(h):
    b = ctypes.create_unicode_buffer(256)
    u.GetWindowTextW(h, b, 256)
    return b.value


def find_app_windows():
    """Return {class_name: (hwnd, rect)} for our widget/taskbar windows."""
    found = {}

    def cb(h, lp):
        c = cls(h)
        if c in ("PeriphBatteryWidget", "PeriphBatteryTaskbar"):
            r = W.RECT()
            u.GetWindowRect(h, byref(r))
            found[c] = (h, (r.left, r.top, r.right - r.left, r.bottom - r.top),
                        bool(u.IsWindowVisible(h)),
                        u.GetWindowLongW(h, -20) & 0xFFFFFFFF)
        return True

    u.EnumWindows(wui.WNDENUMPROC(cb), 0)
    return found


def z_order():
    order = []

    def cb(h, lp):
        if u.IsWindowVisible(h):
            order.append(h)
        return True

    u.EnumWindows(wui.WNDENUMPROC(cb), 0)
    return order


def app_pids():
    """PIDs of the running app -- pythonw (source run) or the packaged exe."""
    out = []
    for name in ("pythonw", "外设电量"):
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Get-Process -Name '%s' -ErrorAction SilentlyContinue | "
                 "Select-Object -ExpandProperty Id" % name],
                capture_output=True, text=True, timeout=20,
                creationflags=0x08000000)
            out += [int(x) for x in r.stdout.split() if x.strip().isdigit()]
        except Exception:
            pass
    return out


def main():
    os.makedirs(SHOT_DIR, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    lines = ["", "## 验收 %s" % stamp, ""]
    ok_all = True

    # 1. process
    # Restarting is the watchdog's job (it runs every 5 minutes).  Doing it here
    # too could race it and spawn two instances, one of which would pop the
    # settings dialog via the single-instance path.
    pids = app_pids()
    if not pids:
        lines.append("- 主进程: **未运行**（看门狗会在 5 分钟内拉起）")
        ok_all = False
    else:
        lines.append("- 主进程: 运行中 PID %s" % ",".join(map(str, pids)))

    # 2. windows
    wins = find_app_windows()
    dw = wins.get("PeriphBatteryWidget")
    tb = wins.get("PeriphBatteryTaskbar")
    if dw:
        h, rect, vis, ex = dw
        layered = bool(ex & 0x80000)
        tool = bool(ex & 0x80)
        noact = bool(ex & 0x08000000)
        trans = bool(ex & 0x20)
        lines.append("- 桌面组件: hwnd=0x%X rect=%s 可见=%s 分层=%s 工具窗=%s 不激活=%s 穿透=%s"
                     % (h, rect, vis, layered, tool, noact, trans))
        if not (layered and tool and noact and vis):
            ok_all = False
        # z-order must be at/near the very bottom
        order = z_order()
        if h in order:
            idx = order.index(h)
            lines.append("- 组件 z 序: 第 %d / %d（数值越大越靠底层）" % (idx + 1, len(order)))
            if idx < len(order) - 6:
                ok_all = False
                lines.append("  - 警告：组件未贴近桌面底层")
    else:
        lines.append("- 桌面组件: **窗口不存在**")
        ok_all = False

    if tb:
        h, rect, vis, ex = tb
        cfg_tb = config.load().get("taskbar", {})
        raw_tb = wui.taskbar_rect()
        auto = bool(raw_tb) and wui._is_autohidden(raw_tb, *wui.screen_size())
        if not cfg_tb.get("enabled", False):
            state = "已关闭（设置里可开启）"
        elif auto:
            state = "已隐藏（任务栏自动隐藏，滑出时同步显示）"
        else:
            state = "显示中"
        lines.append("- 任务栏条: hwnd=0x%X rect=%s 可见=%s 顶层=%s 状态=%s"
                     % (h, rect, vis, bool(ex & 0x8), state))
    else:
        lines.append("- 任务栏条: 未创建")

    # 3. live battery data
    # Prefer the running app's own state file: opening the HID devices from a
    # second process while the app is polling can make both sides read garbage.
    cfg = config.load()
    enabled = {k: v.get("enabled", True) for k, v in cfg.get("devices", {}).items()}
    items = []
    live_path = os.path.join(config.BASE_DIR, "live.json")
    live = None
    live_age = None
    try:
        live_age = time.time() - os.path.getmtime(live_path)
        with open(live_path, "r", encoding="utf-8") as f:
            live = json.load(f)
    except Exception:
        pass
    poll = max(10, int(cfg.get("poll_seconds", 30)))
    if live and live_age is not None and live_age < poll * 4 + 30:
        items = [it for it in live.get("items", [])
                 if enabled.get(it.get("id"), True)]
        lines.append("- 采集: 主程序状态新鲜（%d 秒前），未直接打开 HID 设备"
                     % int(live_age))
    else:
        try:
            items = collectors.collect_all(enabled)
            lines.append("- 采集: 直接读取（主程序状态过旧或不存在）")
        except Exception as e:
            items = []
            lines.append("- 采集: **异常** %s" % e)
            ok_all = False
    lines.append("")
    lines.append("| 设备 | 电量 | 状态 | 说明 |")
    lines.append("|---|---|---|---|")
    for it in items:
        pct = it.get("pct")
        lines.append("| %s | %s | %s | %s |"
                     % (it.get("name", "?"),
                        ("%d%%" % pct) if pct is not None else "—",
                        it.get("status", ""), it.get("detail", "")))
    lines.append("")
    have = [it for it in items if it.get("pct") is not None]
    lines.append("- 有电量读数的设备: %d / %d" % (len(have), len(items)))
    if len(have) < 3:
        ok_all = False

    # 4. screenshots
    try:
        full, _ = shot.grab()
        full.save(os.path.join(SHOT_DIR, "full_%s.png" % time.strftime("%Y%m%d_%H%M%S")))
        if dw:
            x, y, w, h = dw[1]
            crop = shot.grab((max(0, x - 40), max(0, y - 40),
                              min(2560, x + w + 40), min(1600, y + h + 40)))[0]
            crop.save(os.path.join(SHOT_DIR, "widget_%s.png" % time.strftime("%Y%m%d_%H%M%S")))
        lines.append("- 截图: 已保存到 verify_shots/")
    except Exception as e:
        lines.append("- 截图: 失败 %s" % e)

    lines.append("")
    lines.append("- 结论: %s" % ("**通过**" if ok_all else "**有问题**"))
    with open(LOG, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
