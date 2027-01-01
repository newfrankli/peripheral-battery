"""Configuration storage for the battery widget."""
from __future__ import annotations

import copy
import json
import os

APP_ID = "PeriphBattery"
APP_NAME = "外设电量"

BASE_DIR = os.environ.get("PERIPHBATTERY_HOME") or os.path.join(
    os.environ.get("LOCALAPPDATA", r"C:\Temp"), APP_ID)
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


_NO_CHANGE = object()


def _diff(base, new):
    if isinstance(base, dict) and isinstance(new, dict):
        out = {}
        for k, v in new.items():
            if k not in base:
                out[k] = copy.deepcopy(v)
                continue
            d = _diff(base[k], v)
            if d is not _NO_CHANGE:
                out[k] = d
        return out if out else _NO_CHANGE
    if isinstance(base, (int, float)) and isinstance(new, (int, float)) \
            and not isinstance(base, bool) and not isinstance(new, bool):
        return _NO_CHANGE if float(base) == float(new) else copy.deepcopy(new)
    if type(base) is not type(new):
        return copy.deepcopy(new)
    if base != new:
        return copy.deepcopy(new)
    return _NO_CHANGE


def diff(base, new):
    """Return only the fields that differ from ``base``.

    The settings dialog opens with a snapshot that can already be stale: a
    drag or a tray toggle may have changed the live config while the window
    was open.  Sending the delta -- and merging it in the main thread --
    keeps those newer values instead of restoring the old snapshot."""
    d = _diff(base or {}, new or {})
    return {} if d is _NO_CHANGE else d


def apply_patch(patch):
    """Merge ``patch`` into the config file and return the merged result.

    The running app does this against its in-memory copy under a lock; this
    helper is for scripts and tests that only have the file."""
    merged = validate(_deep_merge(load(), patch or {}))
    save(merged)
    return merged


# -- validation ------------------------------------------------------------
# A hand-edited config.json may be valid JSON but still carry wrong types
# ("widget": null, "devices": [], "poll_seconds": "soon").  Every field is
# checked here; a bad value falls back to its default while the rest of the
# file is kept.

def _as_bool(v, default):
    return v if isinstance(v, bool) else default


def _as_int(v, default, lo=None, hi=None):
    if isinstance(v, bool) or v is None:
        return default
    try:
        n = int(v)
    except (TypeError, ValueError, OverflowError):
        return default
    if lo is not None and n < lo:
        n = lo
    if hi is not None and n > hi:
        n = hi
    return n


def _as_float(v, default, lo=None, hi=None):
    if isinstance(v, bool) or v is None:
        return default
    try:
        n = float(v)
    except (TypeError, ValueError, OverflowError):
        return default
    if n != n or n in (float("inf"), float("-inf")):
        return default
    if lo is not None and n < lo:
        n = lo
    if hi is not None and n > hi:
        n = hi
    return n


def _as_coord(v):
    """Window coordinates: integer or None (None = default position).

    Negative values are valid: a monitor to the left of the primary one
    lives at x < 0 and must not be clamped away."""
    if v is None or isinstance(v, bool):
        return None
    try:
        return int(v)
    except (TypeError, ValueError, OverflowError):
        return None


def _validate_devices(v):
    out = copy.deepcopy(DEFAULTS["devices"])
    if not isinstance(v, dict):
        return out
    for key, item in out.items():
        src = v.get(key)
        if not isinstance(src, dict):
            continue
        item["enabled"] = _as_bool(src.get("enabled"), item["enabled"])
        label = src.get("label")
        if isinstance(label, str) and label.strip() and len(label.strip()) <= 40:
            item["label"] = label.strip()
    return out


def _validate_widget(v):
    out = copy.deepcopy(DEFAULTS["widget"])
    if not isinstance(v, dict):
        return out
    for key in ("enabled", "locked", "embed", "show_labels", "show_ring"):
        out[key] = _as_bool(v.get(key), out[key])
    out["x"] = _as_coord(v.get("x"))
    out["y"] = _as_coord(v.get("y"))
    out["scale"] = round(_as_float(v.get("scale"), out["scale"], 0.5, 3.0), 2)
    out["opacity"] = round(_as_float(v.get("opacity"), out["opacity"], 0.1, 1.0), 2)
    if v.get("orientation") in ("row", "column"):
        out["orientation"] = v["orientation"]
    return out


def _validate_taskbar(v):
    out = copy.deepcopy(DEFAULTS["taskbar"])
    if not isinstance(v, dict):
        return out
    for key in ("enabled", "locked"):
        out[key] = _as_bool(v.get(key), out[key])
    out["x"] = _as_coord(v.get("x"))
    out["y"] = _as_coord(v.get("y"))
    out["scale"] = round(_as_float(v.get("scale"), out["scale"], 0.5, 3.0), 2)
    return out


def validate(cfg):
    """Return a fully typed config built from ``cfg`` (never raises)."""
    if not isinstance(cfg, dict):
        return copy.deepcopy(DEFAULTS)
    return {
        "devices": _validate_devices(cfg.get("devices")),
        "widget": _validate_widget(cfg.get("widget")),
        "taskbar": _validate_taskbar(cfg.get("taskbar")),
        "poll_seconds": _as_int(cfg.get("poll_seconds"),
                                DEFAULTS["poll_seconds"], 10, 3600),
        "autostart": _as_bool(cfg.get("autostart"), DEFAULTS["autostart"]),
    }


def load():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        return validate(_deep_merge(DEFAULTS, data))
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


def _remove_legacy_entries():
    """Drop the Run key and Startup shortcut (both raise the consent toast).

    Only called after the scheduled task really changed state, so a failed
    registration cannot leave the user with no autostart at all."""
    import subprocess
    try:
        subprocess.run(["reg", "delete",
                        r"HKCU\Software\Microsoft\Windows\CurrentVersion\Run",
                        "/v", APP_ID, "/f"],
                       capture_output=True, creationflags=0x08000000)
    except Exception:
        pass
    try:
        lnk = _startup_lnk()
        if os.path.exists(lnk):
            os.remove(lnk)
    except Exception:
        pass


def set_autostart(enable: bool) -> bool:
    """Register/remove the logon scheduled task.

    The Run key and the Startup folder both make Windows 11 raise a
    "new startup app" consent toast, so a logon task is used instead.

    Returns True only when the system state really matches the request: the
    command's exit code is checked *and* the task is queried back.
    """
    import subprocess
    enable = bool(enable)
    app = app_entry()
    frozen_or_exe = is_frozen() or app.lower().endswith(".exe")
    pyw = app if frozen_or_exe else _pythonw()
    work = os.path.dirname(app)
    try:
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
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy",
                                "Bypass", "-Command", ps],
                               capture_output=True, creationflags=0x08000000)
            if r.returncode != 0 or not is_autostart():
                return False
            _remove_legacy_entries()
            return True
        ps = ("Unregister-ScheduledTask -TaskName '%s' -Confirm:$false "
              "-ErrorAction SilentlyContinue" % TASK_NAME)
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                        "-Command", ps], capture_output=True,
                       creationflags=0x08000000)
        if is_autostart():
            return False
        _remove_legacy_entries()
        return True
    except Exception:
        return False


def is_autostart():
    import subprocess
    try:
        r = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME],
                           capture_output=True, creationflags=0x08000000)
    except Exception:
        return False
    return r.returncode == 0
