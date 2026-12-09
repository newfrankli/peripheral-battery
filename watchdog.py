# -*- coding: utf-8 -*-
"""Lightweight watchdog: make sure the monitor is running, restart if not.

Registered as a scheduled task that fires every 5 minutes.  It never takes
screenshots and never touches the HID devices, so it is cheap and cannot
fight the app for hardware.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "app.pyw")
APP_EXE = os.path.join(HERE, "外设电量.exe")
LOG = os.path.join(HERE, "watchdog.log")
PAUSED = os.path.join(os.environ.get("LOCALAPPDATA", ""), "PeriphBattery",
                      "paused.flag")
MUTEX = "Local\\PeriphBattery.Singleton"

kernel32 = ctypes.windll.kernel32
kernel32.CreateMutexW.restype = ctypes.c_void_p


def app_running():
    """True when another process owns the app mutex."""
    h = kernel32.CreateMutexW(None, False, MUTEX)
    already = kernel32.GetLastError() == 183
    if h:
        kernel32.CloseHandle(ctypes.c_void_p(h))
    return already


def pythonw():
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return pyw if os.path.exists(pyw) else sys.executable


def log(msg):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write("%s  %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def main():
    if app_running():
        return 0
    if os.path.exists(PAUSED):
        return 0          # the user quit on purpose; leave it alone
    try:
        # Prefer the packaged exe when it exists: it needs no Python install.
        if os.path.exists(APP_EXE):
            cmd = [APP_EXE]
        else:
            cmd = [pythonw(), APP]
        subprocess.Popen(cmd, cwd=HERE,
                         creationflags=0x00000008 | 0x00000200)
        log("主程序未运行，已重新启动（%s）" % os.path.basename(cmd[0]))
    except Exception as e:
        log("重启失败: %s" % e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
