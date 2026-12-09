"""Configuration storage for the battery widget."""
from __future__ import annotations

import copy
import json
import os

APP_ID = "PeriphBattery"
APP_NAME = "外设电量"

BASE_DIR = os.path.join(os.environ.get("LOCALAPPDATA", r"C:\Temp"), APP_ID)
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

DEFAULTS = {
    "devices": {
        "mouse": {"enabled": True, "label": "狼蛛 V3 SE"},
        "headset": {"enabled": True, "label": "iKF 影刺 Pro"},
        "keyboard": {"enabled": True, "label": "罗技 K750"},
        "gamepad": {"enabled": True, "label": "墨将 烈风"},
    },
    "widget": {
        "enabled": True,
        "locked": True,
        "x": None,          # None -> bottom-right default
        "y": None,
        "scale": 1.4,
        "opacity": 1.0,
        "orientation": "row",   # row | column
        "embed": False,         # keep as a normal desktop-level layered window
        "show_labels": True,
        "show_ring": True,
    },
    "taskbar": {
        "enabled": False,
        "locked": True,
        "x": None,
        "y": None,
        "scale": 1.0,
    },
    "poll_seconds": 30,
    "autostart": False,
}


def _deep_merge(base, upd):
    out = copy.deepcopy(base)
    for k, v in (upd or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def load():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return _deep_merge(DEFAULTS, data)
    except Exception:
        return copy.deepcopy(DEFAULTS)


def ensure_file():
    """Write a default config.json on first run so it can be edited by hand."""
    if os.path.exists(CONFIG_PATH):
        return
    try:
        save(load())
    except Exception:
        pass


def save(cfg):
    os.makedirs(BASE_DIR, exist_ok=True)
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)
    os.replace(tmp, CONFIG_PATH)


def _startup_folder():
    return os.path.join(os.environ.get("APPDATA", ""),
                        r"Microsoft\Windows\Start Menu\Programs\Startup")


def _startup_lnk():
    return os.path.join(_startup_folder(), APP_NAME + ".lnk")


TASK_NAME = "PeriphBatteryAutostart"


def is_frozen():
    """True when running from a PyInstaller build (no Python, no .pyw file)."""
    import sys
    return bool(getattr(sys, "frozen", False))


def _packaged_exe():
    """Path of the shipped exe next to the sources, if it has been built."""
    import sys
    if is_frozen():
        return sys.executable
    cand = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        APP_NAME + ".exe")
    return cand if os.path.exists(cand) else None


def app_entry():
    """The thing to launch: the exe when it exists, else app.pyw."""
    exe = _packaged_exe()
    if exe:
        return exe
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "app.pyw"))


def _pythonw():
    import sys
    if is_frozen():
        return sys.executable
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return pyw if os.path.exists(pyw) else sys.executable


def set_autostart(enable: bool):
    """Register a logon scheduled task.

    The Run key and the Startup folder both make Windows 11 raise a
    "new startup app" consent toast, so a logon task is used instead.
    """
    import subprocess
    app = app_entry()
    frozen_or_exe = is_frozen() or app.lower().endswith(".exe")
    pyw = app if frozen_or_exe else _pythonw()
    work = os.path.dirname(app)
    if enable:
        exe = pyw.replace("'", "''")
        wd = work.replace("'", "''")
        if frozen_or_exe:
            # the exe IS the task action; there is no script argument
            action = ("New-ScheduledTaskAction -Execute '%s' "
                      "-WorkingDirectory '%s'" % (exe, wd))
        else:
            action = ("New-ScheduledTaskAction -Execute '%s' -Argument '\"%s\"' "
                      "-WorkingDirectory '%s'"
                      % (exe, app.replace("'", "''"), wd))
        ps = (
            "$a=%s;"
            "$t=New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME;"
            "$s=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries "
            "-DontStopIfGoingOnBatteries -StartWhenAvailable "
            "-ExecutionTimeLimit ([TimeSpan]::Zero);"
            "Register-ScheduledTask -TaskName '%s' -Action $a -Trigger $t "
            "-Settings $s -Description '外设电量监控' -Force | Out-Null"
            % (action, TASK_NAME))
    else:
        ps = "Unregister-ScheduledTask -TaskName '%s' -Confirm:$false " \
             "-ErrorAction SilentlyContinue" % TASK_NAME
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                    "-Command", ps], capture_output=True,
                   creationflags=0x08000000)
    # never leave a Run-key entry behind (it causes the consent toast)
    subprocess.run(["reg", "delete",
                    r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run",
                    "/v", APP_ID, "/f"],
                   capture_output=True, creationflags=0x08000000)
    try:
        lnk = _startup_lnk()
        if os.path.exists(lnk):
            os.remove(lnk)
    except Exception:
        pass


def is_autostart():
    import subprocess
    r = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME],
                       capture_output=True, creationflags=0x08000000)
    return r.returncode == 0
