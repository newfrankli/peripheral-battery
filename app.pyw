# -*- coding: utf-8 -*-
"""外设电量 - main entry point (run with pythonw.exe)."""
import ctypes
import os
import sys
import threading
import time
import queue

HERE = os.path.dirname(os.path.abspath(__file__))
if getattr(sys, "frozen", False):
    # PyInstaller: __file__ lives in the unpacked temp dir, but everything the
    # user can see (shortcuts, logs) belongs next to the exe.
    HERE = os.path.dirname(os.path.abspath(sys.executable))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# Per-monitor DPI awareness must be set before any window is created.
try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except Exception:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

kernel32 = ctypes.windll.kernel32
kernel32.CreateMutexW.restype = ctypes.c_void_p
MUTEX = "Local\\PeriphBattery.Singleton"
_h_mutex = kernel32.CreateMutexW(None, False, MUTEX)
_already = kernel32.GetLastError() == 183

import tkinter as tk
import config
import collectors
import widget as wui
from settings_ui import SettingsDialog

FLAG_PATH = os.path.join(config.BASE_DIR, "open_settings.flag")
QUIT_PATH = os.path.join(config.BASE_DIR, "quit.flag")
QUIT_USER_PATH = os.path.join(config.BASE_DIR, "quit_user.flag")
PAUSED_PATH = os.path.join(config.BASE_DIR, "paused.flag")


def _request_settings():
    os.makedirs(config.BASE_DIR, exist_ok=True)
    try:
        with open(FLAG_PATH, "w", encoding="utf-8") as f:
            f.write(str(time.time()))
    except Exception:
        pass


def _ensure_shortcut():
    marker = os.path.join(config.BASE_DIR, "shortcut.ok")
    if os.path.exists(marker):
        return
    try:
        import subprocess
        lnk = os.path.join(os.environ.get("APPDATA", ""),
                           r"Microsoft\Windows\Start Menu\Programs\外设电量.lnk")
        if getattr(sys, "frozen", False):
            target = sys.executable
            args = "--settings"
        else:
            target = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
            if not os.path.exists(target):
                target = sys.executable
            args = '"%s" --settings' % os.path.join(HERE, "app.pyw")
        ps = (
            "$s=(New-Object -ComObject WScript.Shell).CreateShortcut('%s');"
            "$s.TargetPath='%s';$s.Arguments='%s';"
            "$s.WorkingDirectory='%s';$s.Description='外设电量监控';$s.Save()"
            % (lnk.replace("'", "''"), target.replace("'", "''"),
               args.replace("'", "''"), HERE.replace("'", "''"))
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, creationflags=0x08000000)
        os.makedirs(config.BASE_DIR, exist_ok=True)
        open(marker, "w").close()
    except Exception:
        pass


class App:
    def __init__(self, root):
        self.root = root
        config.ensure_file()
        self.cfg = config.load()
        self._cfg_lock = threading.Lock()
        self.items = []
        self.q = queue.Queue()
        self.stop_evt = threading.Event()
        self.refresh_evt = threading.Event()
        self.ui = None
        self.dlg = SettingsDialog(
            root,
            on_save=lambda c: self.q.put(("save", c)),
            on_autostart=self._set_autostart,
            on_refresh=lambda: self.refresh_evt.set(),
            on_quit=lambda: self.q.put(("quit", "user")),
        )
        self._last_flag_check = 0.0
        self._started_at = time.time()

    # -- lifecycle -----------------------------------------------------
    def start(self):
        self.ui = wui.MonitorUI(self.cfg, self._placeholder_items(),
                                callbacks={
                                    "settings": lambda: self.q.put(("settings", None)),
                                    "save": lambda c: self.q.put(("save", c)),
                                    "refresh": lambda: self.refresh_evt.set(),
                                    "quit": lambda: self.q.put(("quit", "user")),
                                })
        self.ui.start()
        self.ui.ready.wait(3)
        # The Check-Light key should pop up the solar card even before the
        # first battery collection has finished.
        try:
            collectors.set_solar_button_callback(
                lambda: self.q.put(("solar_button", None)))
            collectors.start_keyboard_watcher()
        except Exception:
            pass
        threading.Thread(target=self._collector_loop, daemon=True,
                         name="collector").start()
        self.root.after(150, self._poll_queue)
        self.root.after(1000, self._tick_flag)
        self.refresh_evt.set()

    def _placeholder_items(self):
        dev = self.cfg.get("devices", {})
        out = []
        for key in ("mouse", "headset", "keyboard", "gamepad"):
            if dev.get(key, {}).get("enabled", True):
                out.append({"id": key, "name": collectors.NAMES[key],
                            "label": dev.get(key, {}).get("label", collectors.NAMES[key]),
                            "pct": None, "status": "", "detail": ""})
        return out

    def _enabled_map(self):
        with self._cfg_lock:
            dev = self.cfg.get("devices", {})
            return {k: bool(v.get("enabled", True)) for k, v in dev.items()}

    def _poll_seconds(self):
        with self._cfg_lock:
            try:
                return max(10, int(self.cfg.get("poll_seconds", 30)))
            except Exception:
                return 30

    def _collector_loop(self):
        # At logon the USB stack may still be enumerating the dongle; asking
        # for a report in the first second is the classic way to get a
        # spurious "dead dongle" that only a replug seems to fix.
        self.stop_evt.wait(3.0)
        while not self.stop_evt.is_set():
            try:
                items = collectors.collect_all(self._enabled_map())
                self.q.put(("items", items))
            except Exception as e:
                items = [{
                    "id": "error", "name": "采集错误", "pct": None,
                    "status": "error", "detail": str(e)[:100]}]
                self.q.put(("items", items))
            self.refresh_evt.clear()
            # A device that is asleep right now may wake up at any moment. Poll
            # it sooner so its first real reading is captured immediately and
            # cached, instead of showing "—" until the next full interval.
            interval = self._poll_seconds()
            if any(it.get("pct") is None
                   or it.get("status") in ("dead", "noplug")
                   for it in items):
                interval = min(interval, 10)
            deadline = time.time() + interval
            while not self.stop_evt.is_set():
                if self.refresh_evt.wait(0.5):
                    break
                if time.time() >= deadline:
                    break

    # -- main thread ---------------------------------------------------
    def _poll_queue(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "items":
                    self._on_items(payload)
                elif kind == "settings":
                    self._open_settings()
                elif kind == "save":
                    self._save_config(payload)
                elif kind == "solar_button":
                    self._show_solar_popup()
                elif kind == "quit":
                    self._quit(payload)
                    return
        except queue.Empty:
            pass
        self.root.after(120, self._poll_queue)

    def _on_items(self, items):
        # Give the receiver a grace period after launch: the dongle needs a
        # few seconds to settle, and shouting "please replug" during boot is
        # both wrong and alarming.  It still reports the cached reading.
        if time.time() - self._started_at < 90:
            for it in items:
                if it.get("status") == "dead":
                    it["status"] = "starting"
                    it["detail"] = "接收器初始化中…"
        with self._cfg_lock:
            cfg = self.cfg
            dev = cfg.get("devices", {})
        for it in items:
            meta = dev.get(it["id"])
            if meta:
                it["label"] = meta.get("label", it["name"])
        self.items = items
        # publish the full state (status included) for external checks
        try:
            import json
            os.makedirs(config.BASE_DIR, exist_ok=True)
            with open(os.path.join(config.BASE_DIR, "live.json"), "w",
                      encoding="utf-8") as f:
                json.dump({"ts": time.time(), "items": items}, f,
                          ensure_ascii=False, indent=1)
        except Exception:
            pass
        if self.ui:
            self.ui.update(items)
        if self.dlg.win and self.dlg.win.winfo_exists():
            self.dlg.update_items(items)

    def _open_settings(self):
        with self._cfg_lock:
            cfg = self.cfg
        self.dlg.show(cfg, self.items)

    def _show_solar_popup(self):
        """Win10-style card with the lux gauge and the battery level."""
        try:
            import solar_popup
            solar_popup.show(self.root, collectors.get_k750_snapshot)
            # The light measurement requested by the key press lands about a
            # second later; redraw once it has.
            self.root.after(1500, lambda: solar_popup.refresh_if_open(
                collectors.get_k750_snapshot))
        except Exception:
            pass

    def _save_config(self, cfg):
        with self._cfg_lock:
            self.cfg = cfg
        config.save(cfg)
        if self.ui:
            self.ui.apply_config(cfg)
        if self.dlg.win and self.dlg.win.winfo_exists():
            self.dlg.update_items(self.items)
        self.refresh_evt.set()

    def _set_autostart(self, enable):
        try:
            config.set_autostart(bool(enable))
        except Exception:
            pass
        with self._cfg_lock:
            self.cfg["autostart"] = bool(enable)
        config.save(self.cfg)

    def _tick_flag(self):
        try:
            now = time.time()
            if now - self._last_flag_check > 1.0:
                self._last_flag_check = now
                if os.path.exists(QUIT_USER_PATH):
                    try:
                        os.remove(QUIT_USER_PATH)
                    except Exception:
                        pass
                    self._quit("user")
                    return
                if os.path.exists(QUIT_PATH):
                    try:
                        os.remove(QUIT_PATH)
                    except Exception:
                        pass
                    self._quit("automation")
                    return
                if os.path.exists(FLAG_PATH):
                    try:
                        os.remove(FLAG_PATH)
                    except Exception:
                        pass
                    self._open_settings()
        finally:
            self.root.after(1000, self._tick_flag)

    def _quit(self, reason="user"):
        self.stop_evt.set()
        self.refresh_evt.set()
        if reason == "user":
            # tell the watchdog not to resurrect us: the user really wants out
            try:
                os.makedirs(config.BASE_DIR, exist_ok=True)
                with open(PAUSED_PATH, "w", encoding="utf-8") as f:
                    f.write(time.strftime("%Y-%m-%d %H:%M:%S"))
            except Exception:
                pass
        if self.ui:
            self.ui.stop()
            time.sleep(0.2)
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass
        os._exit(0)


def main():
    if _already:
        if "--quit" in sys.argv:
            # stop the running instance the same way the tray menu does
            try:
                os.makedirs(config.BASE_DIR, exist_ok=True)
                with open(QUIT_USER_PATH, "w", encoding="utf-8") as f:
                    f.write(time.strftime("%Y-%m-%d %H:%M:%S"))
            except Exception:
                pass
        else:
            _request_settings()
        return
    if "--quit" in sys.argv:
        # nothing to stop; make sure the watchdog stays quiet
        try:
            os.makedirs(config.BASE_DIR, exist_ok=True)
            with open(PAUSED_PATH, "w", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S"))
        except Exception:
            pass
        return
    # A manual/autostart launch means the user wants it running again, so the
    # watchdog's "stay away" marker must go.
    try:
        if os.path.exists(PAUSED_PATH):
            os.remove(PAUSED_PATH)
    except Exception:
        pass
    _ensure_shortcut()
    root = tk.Tk()
    root.withdraw()
    app = App(root)
    app.start()
    if "--settings" in sys.argv:
        root.after(800, app._open_settings)
    try:
        root.mainloop()
    finally:
        try:
            os._exit(0)
        except Exception:
            pass


if __name__ == "__main__":
    main()