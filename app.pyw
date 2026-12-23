# -*- coding: utf-8 -*-
"""外设电量 - main entry point (run with pythonw.exe)."""
import copy
import ctypes
import json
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


def _write_live_json(items):
    """Publish the full state for external checks.

    Written to a temp file and replaced in one step: a concurrent reader
    either sees the previous snapshot or the new one, never a truncated
    file.  Windows refuses the replace while somebody has the file open, so
    a few quick retries are expected."""
    os.makedirs(config.BASE_DIR, exist_ok=True)
    path = os.path.join(config.BASE_DIR, "live.json")
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"ts": time.time(), "items": items}, f,
                  ensure_ascii=False, indent=1)
    last = None
    for _ in range(20):
        try:
            os.replace(tmp, path)
            return
        except OSError as e:
            last = e
            time.sleep(0.01)
    try:
        os.remove(tmp)
    except Exception:
        pass
    if last is not None:
        raise last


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
        self._closing = False
        self._autostart_busy = False
        self._collector_thread = None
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
        # Let the USB stack settle before the first report is requested;
        # tests set this to 0.
        self._startup_grace = 3.0

    # -- lifecycle -----------------------------------------------------
    def start(self):
        self.ui = wui.MonitorUI(copy.deepcopy(self.cfg), self._placeholder_items(),
                                callbacks={
                                    "settings": lambda: self.q.put(("settings", None)),
                                    "save": lambda c: self.q.put(("save", c)),
                                    "move": lambda c: self.q.put(("save", c)),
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
        except Exception as e:
            collectors.log_error("k750-start", e)
        self._collector_thread = threading.Thread(
            target=self._collector_loop, daemon=True, name="collector")
        self._collector_thread.start()
        self.root.after(150, self._poll_queue)
        self.root.after(1000, self._tick_flag)
        # Compare the saved autostart flag with the real system state once the
        # UI is up, so the settings window never shows a stale value.
        self.root.after(2000, self._probe_autostart)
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
        self.stop_evt.wait(self._startup_grace)
        while not self.stop_evt.is_set():
            # Consume requests that arrived before this round.  Anything the
            # user asks for *while* collecting stays set, so the wait below
            # returns at once and a new round starts instead of it being
            # cleared away at the end of this one.
            self.refresh_evt.clear()
            try:
                items = collectors.collect_all(self._enabled_map())
                self.q.put(("items", items))
            except Exception as e:
                collectors.log_error("collect", e)
                items = [{
                    "id": "error", "name": "采集错误", "pct": None,
                    "status": "error", "detail": str(e)[:100]}]
                self.q.put(("items", items))
            # A device that is asleep right now may wake up at any moment. Poll
            # it sooner so its first real reading is captured immediately and
            # cached, instead of showing "—" until the next full interval.
            interval = self._poll_seconds()
            if any(it.get("pct") is None
                   or it.get("status") in ("dead", "noplug")
                   for it in items):
                interval = min(interval, 10)
            deadline = time.monotonic() + interval
            while not self.stop_evt.is_set():
                if self.refresh_evt.wait(0.5):
                    break
                if time.monotonic() >= deadline:
                    break

    # -- main thread ---------------------------------------------------
    def _poll_queue(self):
        if self._closing:
            return
        try:
            while True:
                try:
                    kind, payload = self.q.get_nowait()
                except queue.Empty:
                    break
                # One bad message must not stop the whole loop: without this
                # the root.after() below was skipped and the app went deaf
                # while still looking alive.
                try:
                    if kind == "items":
                        self._on_items(payload)
                    elif kind == "settings":
                        self._open_settings()
                    elif kind == "save":
                        self._save_config(payload)
                    elif kind == "solar_button":
                        self._show_solar_popup()
                    elif kind == "autostart":
                        self._on_autostart(*payload)
                    elif kind == "autostart_state":
                        self._on_autostart_state(payload)
                    elif kind == "quit":
                        self._quit(payload)
                        return
                except Exception as e:
                    collectors.log_error("queue-%s" % kind, e)
                    self._note("操作失败：%s" % e)
        finally:
            if not self._closing:
                try:
                    self.root.after(120, self._poll_queue)
                except Exception:
                    pass

    def _note(self, text):
        """Surface a problem to the user: settings hint when the dialog is
        open, and a tray balloon otherwise (the app normally runs with no
        visible window at all)."""
        try:
            if self.dlg and self.dlg.win and self.dlg.win.winfo_exists():
                self.dlg.set_note(text)
        except Exception:
            pass
        try:
            if self.ui:
                self.ui.notify(text, warning=True)
        except Exception:
            pass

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
            _write_live_json(items)
        except Exception as e:
            collectors.log_error("live-json", e)
        if self.ui:
            self.ui.update(items)
        if self.dlg.win and self.dlg.win.winfo_exists():
            self.dlg.update_items(items)

    def _open_settings(self):
        with self._cfg_lock:
            cfg = copy.deepcopy(self.cfg)
        self.dlg.show(cfg, self.items)

    def _show_solar_popup(self):
        """Show the K750 Check-Light card and refresh it after measurement."""
        try:
            import solar_popup
            solar_popup.show(self.root, collectors.get_k750_snapshot)
            # The light measurement requested by the key press lands about a
            # second later; redraw once it has.
            self.root.after(1500, lambda: solar_popup.refresh_if_open(
                collectors.get_k750_snapshot))
        except Exception:
            pass

    def _save_config(self, patch):
        """Merge a change set from another thread into the live config.

        Callers send only what they changed, e.g. ``{"widget": {"x": 1}}``.
        A full snapshot from a dialog opened minutes ago would restore the
        values it happened to see and silently undo a drag that landed in
        between, so the main thread is the one that merges."""
        with self._cfg_lock:
            merged = config._deep_merge(self.cfg, patch or {})
        merged = config.validate(merged)
        try:
            config.save(merged)
        except Exception as e:
            collectors.log_error("config-save", e)
            self._note("保存失败：%s" % e)
            return False
        with self._cfg_lock:
            self.cfg = merged
        if self.ui:
            self.ui.apply_config(merged)
        if self.dlg and self.dlg.win and self.dlg.win.winfo_exists():
            try:
                self.dlg.sync_config(merged, patch)
            except Exception:
                self.dlg.update_items(self.items)
        self.refresh_evt.set()
        return True

    def _set_autostart(self, enable):
        """Apply an autostart change off the Tk thread.

        The saved value is only updated after the system command was checked
        and the task state read back, so a failed registration cannot look
        like success."""
        enable = bool(enable)
        with self._cfg_lock:
            if bool(self.cfg.get("autostart", False)) == enable:
                return
            if self._autostart_busy:
                return
            self._autostart_busy = True

        def work():
            ok = False
            err = ""
            try:
                ok = config.set_autostart(enable)
            except Exception as e:
                err = str(e)
                collectors.log_error("autostart", e)
            try:
                actual = config.is_autostart()
            except Exception:
                actual = enable if ok else not enable
            self.q.put(("autostart", (enable, ok, actual, err)))

        threading.Thread(target=work, daemon=True, name="autostart").start()

    def _on_autostart(self, enable, ok, actual, err):
        self._autostart_busy = False
        # Follow the state the system really reports.  The disk is written
        # first; memory is only advanced once that succeeded, so a read-only
        # config file cannot leave memory ahead of the file.
        with self._cfg_lock:
            cfg = copy.deepcopy(self.cfg)
        if bool(cfg.get("autostart", False)) != bool(actual):
            cfg["autostart"] = bool(actual)
            try:
                config.save(cfg)
            except Exception as e:
                collectors.log_error("config-save", e)
                cfg = None
        else:
            cfg = None
        if cfg is not None:
            with self._cfg_lock:
                self.cfg = cfg
        if self.dlg:
            self.dlg.set_autostart_state(bool(actual))
        if bool(actual) == enable:
            self._note("开机自启已%s。" % ("开启" if enable else "关闭"))
        else:
            self._note("开机自启%s失败：%s"
                       % ("开启" if enable else "关闭",
                          err or "系统未接受任务注册"))

    def _probe_autostart(self):
        def work():
            try:
                self.q.put(("autostart_state", config.is_autostart()))
            except Exception as e:
                collectors.log_error("autostart-probe", e)

        threading.Thread(target=work, daemon=True, name="autostart-probe").start()

    def _on_autostart_state(self, actual):
        with self._cfg_lock:
            cfg = copy.deepcopy(self.cfg)
        if bool(cfg.get("autostart", False)) != bool(actual):
            cfg["autostart"] = bool(actual)
            try:
                config.save(cfg)
            except Exception as e:
                collectors.log_error("config-save", e)
                cfg = None
        else:
            cfg = None
        if cfg is not None:
            with self._cfg_lock:
                self.cfg = cfg
        if self.dlg:
            self.dlg.set_autostart_state(bool(actual))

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
            if not self._closing:
                try:
                    self.root.after(1000, self._tick_flag)
                except Exception:
                    pass

    def _quit(self, reason="user"):
        if self._closing:
            return
        self._closing = True
        self.stop_evt.set()
        self.refresh_evt.set()
        # Ask the background threads to stop and give them a bounded time to
        # finish their I/O and cache writes; only then force the exit.
        try:
            collectors.stop_keyboard_watcher(2.0)
        except Exception as e:
            collectors.log_error("quit-k750", e)
        t = self._collector_thread
        if t is not None and t.is_alive():
            try:
                t.join(3.0)
            except Exception:
                pass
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
            try:
                self.ui.join(2.0)
            except Exception:
                pass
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
