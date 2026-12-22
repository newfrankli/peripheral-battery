"""Tkinter settings dialog (runs on the main thread)."""
from __future__ import annotations

import copy
import ctypes
import tkinter as tk
from tkinter import ttk

import config

DEVICE_ORDER = ["mouse", "headset", "keyboard", "gamepad"]
DEVICE_NAMES = {
    "mouse": "狼蛛 V3 SE（鼠标）",
    "headset": "iKF 影刺 Pro（耳机）",
    "keyboard": "罗技 K750（键盘）",
    "gamepad": "墨将 烈风（手柄）",
}


def _dpi_scale():
    try:
        u = ctypes.windll.user32
        try:
            dpi = u.GetDpiForSystem()
        except Exception:
            dc = u.GetDC(None)
            dpi = ctypes.windll.gdi32.GetDeviceCaps(dc, 88)
            u.ReleaseDC(None, dc)
        return max(1.0, dpi / 96.0)
    except Exception:
        return 1.0


class SettingsDialog:
    def __init__(self, root, on_save, on_autostart, on_refresh, on_quit):
        self.root = root
        self.on_save = on_save
        self.on_autostart = on_autostart
        self.on_refresh = on_refresh
        self.on_quit = on_quit
        self.win = None
        self.vars = {}
        self.items = []
        self.cfg = None
        self._base = None       # snapshot the delta is computed against
        self._last_quick = None
        self.autostart_actual = False

    def _build(self):
        s = _dpi_scale()
        try:
            self.root.tk.call("tk", "scaling", 96.0 / 72.0 * s)
        except Exception:
            pass
        win = tk.Toplevel(self.root)
        win.title("外设电量 · 设置")
        win.geometry("%dx%d" % (int(470 * s), int(578 * s)))
        win.minsize(int(430 * s), int(540 * s))
        win.protocol("WM_DELETE_WINDOW", self.hide)
        try:
            import os
            import widget as _w
            for p in _w.app_icon_paths():
                if os.path.exists(p):
                    win.iconbitmap(default=p)
                    break
        except Exception:
            try:
                win.iconbitmap(default="")
            except Exception:
                pass
        self.win = win

        style = ttk.Style(win)
        try:
            style.theme_use("vista")
        except Exception:
            pass
        base = ("Microsoft YaHei UI", 9)
        style.configure("TLabel", font=base)
        style.configure("TCheckbutton", font=base)
        style.configure("TButton", font=base, padding=(10, 4))
        style.configure("TLabelframe.Label", font=("Microsoft YaHei UI", 9, "bold"))
        style.configure("Hint.TLabel", foreground="#666")

        frm = ttk.Frame(win, padding=14)
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text="显示哪些设备", font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w")
        dev_box = ttk.LabelFrame(frm, text=" 设备与当前状态 ", padding=10)
        dev_box.pack(fill="x", pady=(6, 12))
        self.dev_labels = {}
        for key in DEVICE_ORDER:
            row = ttk.Frame(dev_box)
            row.pack(fill="x", pady=2)
            var = tk.BooleanVar(value=True)
            self.vars["dev_" + key] = var
            ttk.Checkbutton(row, text=DEVICE_NAMES[key], variable=var).pack(side="left")
            lab = ttk.Label(row, text="—", style="Hint.TLabel")
            lab.pack(side="right")
            self.dev_labels[key] = lab

        ttk.Label(frm, text="桌面小组件", font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w")
        wbox = ttk.LabelFrame(frm, text=" 外观与行为 ", padding=10)
        wbox.pack(fill="x", pady=(6, 12))
        for key, text in (("widget_enabled", "显示桌面小组件（融入桌面）"),
                          ("widget_locked", "锁定位置（鼠标穿透、不可拖动）"),
                          ("show_labels", "显示设备名称"),
                          ("show_ring", "显示圆环")):
            var = tk.BooleanVar(value=True)
            self.vars[key] = var
            ttk.Checkbutton(wbox, text=text, variable=var).pack(anchor="w", pady=1)

        row = ttk.Frame(wbox)
        row.pack(fill="x", pady=(8, 0))
        ttk.Label(row, text="缩放").pack(side="left")
        self.vars["scale"] = tk.DoubleVar(value=1.0)
        ttk.Scale(row, from_=0.8, to=1.8, variable=self.vars["scale"],
                  orient="horizontal", length=int(220 * _dpi_scale())).pack(side="left", padx=8)
        self.scale_lab = ttk.Label(row, text="1.00×", style="Hint.TLabel")
        self.scale_lab.pack(side="left")
        self.vars["scale"].trace_add("write", lambda *a: self._scale_changed())

        ttk.Label(frm, text="任务栏", font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w")
        tbox = ttk.LabelFrame(frm, text=" 任务栏电量 ", padding=10)
        tbox.pack(fill="x", pady=(6, 12))
        var = tk.BooleanVar(value=False)
        self.vars["taskbar_enabled"] = var
        ttk.Checkbutton(tbox, text="在任务栏空白处显示电量（随任务栏滑出/隐藏）",
                        variable=var,
                        command=self._quick_apply).pack(anchor="w")
        row2 = ttk.Frame(tbox)
        row2.pack(fill="x", pady=(6, 0))
        ttk.Label(row2, text="任务栏缩放").pack(side="left")
        self.vars["taskbar_scale"] = tk.DoubleVar(value=1.0)
        ttk.Scale(row2, from_=0.8, to=1.6, variable=self.vars["taskbar_scale"],
                  orient="horizontal", length=int(180 * _dpi_scale()),
                  command=lambda *a: self._quick_apply()).pack(side="left", padx=8)
        self.taskbar_hint = ttk.Label(
            tbox, text="勾选后立即生效，无需点“保存并应用”。",
            style="Hint.TLabel")
        self.taskbar_hint.pack(anchor="w", pady=(6, 0))

        ttk.Label(frm, text="刷新与启动", font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w")
        obox = ttk.LabelFrame(frm, text=" 其它 ", padding=10)
        obox.pack(fill="x", pady=(6, 8))
        row3 = ttk.Frame(obox)
        row3.pack(fill="x")
        ttk.Label(row3, text="刷新间隔（秒）").pack(side="left")
        self.vars["poll"] = tk.IntVar(value=30)
        ttk.Spinbox(row3, from_=10, to=600, increment=10, width=6,
                    textvariable=self.vars["poll"]).pack(side="left", padx=8)
        var = tk.BooleanVar(value=False)
        self.vars["autostart"] = var
        ttk.Checkbutton(obox, text="开机自动启动", variable=var).pack(anchor="w", pady=(8, 0))

        btns = ttk.Frame(frm)
        btns.pack(fill="x", pady=(8, 0))
        ttk.Button(btns, text="立即刷新", command=self._refresh).pack(side="left")
        ttk.Button(btns, text="重置位置", command=self._reset_pos).pack(side="left", padx=8)
        ttk.Button(btns, text="退出程序", command=self._quit).pack(side="left")
        ttk.Button(btns, text="保存并应用", command=self._save).pack(side="right")
        ttk.Button(btns, text="关闭", command=self.hide).pack(side="right", padx=(0, 8))

        self.hint = ttk.Label(frm, text="提示：取消“锁定位置”后可拖动小组件；右键小组件可打开本设置。",
                              style="Hint.TLabel", wraplength=int(430 * _dpi_scale()))
        self.hint.pack(anchor="w", pady=(10, 0))

    def _quick_apply(self):
        """Apply the taskbar strip immediately so the user sees the effect at
        once instead of having to hunt for the "保存并应用" button."""
        try:
            enabled = bool(self.vars["taskbar_enabled"].get())
            scale = round(float(self.vars["taskbar_scale"].get()), 2)
            key = (enabled, scale)
            if key == self._last_quick:
                return          # the scale slider fires a lot; save once
            self._last_quick = key
            tc = self.cfg.setdefault("taskbar", {})
            tc["enabled"] = enabled
            tc["scale"] = scale
            if self.on_save:
                # Only the taskbar group: a full snapshot would restore the
                # values this dialog saw when it opened.
                if self.on_save({"taskbar": {"enabled": enabled,
                                             "scale": scale}}) is False:
                    self._last_quick = None
                    raise RuntimeError("配置未能写入")
            msg = ("任务栏电量已开启（停靠在任务栏空白处）" if tc["enabled"]
                   else "任务栏电量已关闭")
            self.hint.configure(text="已应用：" + msg)
            if getattr(self, "taskbar_hint", None):
                self.taskbar_hint.configure(text="已应用：" + msg)
        except Exception as e:
            try:
                self.hint.configure(text="应用失败：%s" % e)
            except Exception:
                pass

    def _scale_changed(self):
        try:
            self.scale_lab.configure(text="%.2f×" % self.vars["scale"].get())
        except Exception:
            pass

    def show(self, cfg, items):
        self.cfg = cfg
        # Keep what the dialog started from: saving sends only the difference,
        # so changes the main thread made meanwhile (a drag, a tray toggle)
        # survive.
        self._base = copy.deepcopy(cfg)
        self.items = items
        if not self.win or not self.win.winfo_exists():
            self._build()
        dev = cfg.get("devices", {})
        for key in DEVICE_ORDER:
            self.vars["dev_" + key].set(bool(dev.get(key, {}).get("enabled", True)))
        wc = cfg.get("widget", {})
        self.vars["widget_enabled"].set(bool(wc.get("enabled", True)))
        self.vars["widget_locked"].set(bool(wc.get("locked", True)))
        self.vars["show_labels"].set(bool(wc.get("show_labels", True)))
        self.vars["show_ring"].set(bool(wc.get("show_ring", True)))
        self.vars["scale"].set(float(wc.get("scale", 1.0)))
        tc = cfg.get("taskbar", {})
        # Remember the values being shown, so the taskbar scale callback that
        # fires while filling the dialog does not cause a spurious save.
        self._last_quick = (bool(tc.get("enabled", False)),
                            round(float(tc.get("scale", 1.0)), 2))
        self.vars["taskbar_enabled"].set(bool(tc.get("enabled", False)))
        self.vars["taskbar_scale"].set(float(tc.get("scale", 1.0)))
        self.vars["poll"].set(int(cfg.get("poll_seconds", 30)))
        self.autostart_actual = bool(cfg.get("autostart", False))
        try:
            self.vars["autostart"].set(self.autostart_actual)
        except Exception:
            pass
        self.update_items(items)
        self.win.deiconify()
        self.win.lift()
        self.win.focus_force()

    def update_items(self, items):
        self.items = items
        if not self.win or not self.win.winfo_exists():
            return
        by = {i["id"]: i for i in items}
        for key in DEVICE_ORDER:
            it = by.get(key)
            if not it:
                self.dev_labels[key].configure(text="—")
                continue
            pct = it.get("pct")
            st = it.get("status")
            word = {"ok": "正常", "charging": "充电中", "asleep": "休眠",
                    "offline": "离线", "missing": "未连接", "stale": "缓存",
                    "wired": "有线", "error": "错误",
                    "dead": "接收器异常", "noplug": "无接收器",
                   "starting": "初始化中"}.get(st, st or "")
            if pct is None:
                text = word or "—"
            else:
                text = "%d%%  %s" % (pct, word)
            self.dev_labels[key].configure(text=text)

    def _save(self):
        cfg = self.cfg
        dev = cfg.setdefault("devices", {})
        for key in DEVICE_ORDER:
            dev.setdefault(key, {})["enabled"] = bool(self.vars["dev_" + key].get())
        wc = cfg.setdefault("widget", {})
        wc["enabled"] = bool(self.vars["widget_enabled"].get())
        wc["locked"] = bool(self.vars["widget_locked"].get())
        wc["show_labels"] = bool(self.vars["show_labels"].get())
        wc["show_ring"] = bool(self.vars["show_ring"].get())
        wc["scale"] = round(float(self.vars["scale"].get()), 2)
        tc = cfg.setdefault("taskbar", {})
        tc["enabled"] = bool(self.vars["taskbar_enabled"].get())
        tc["scale"] = round(float(self.vars["taskbar_scale"].get()), 2)
        try:
            cfg["poll_seconds"] = max(10, int(self.vars["poll"].get()))
        except (TypeError, ValueError):
            cfg["poll_seconds"] = 30
        # Send the delta, not the snapshot: the main thread merges it into
        # the live config, which may have moved on since show().
        patch = config.diff(self._base, cfg) if self._base is not None \
            else copy.deepcopy(cfg)
        applied = True
        if self.on_save and patch:
            try:
                applied = self.on_save(patch) is not False
            except Exception:
                applied = False
        # Only touch the scheduled task when the option really changed: a
        # size change must not re-register the autostart every time.
        want_auto = bool(self.vars["autostart"].get())
        if self.on_autostart and want_auto != bool(cfg.get("autostart", False)):
            self.on_autostart(want_auto)
            self.hint.configure(text="已保存，正在应用开机自启…")
        elif not patch:
            self.hint.configure(text="没有需要保存的改动。")
        elif applied:
            self.hint.configure(text="已保存并应用。")
        else:
            self.hint.configure(text="保存失败，请查看错误日志。")

    def sync_config(self, main_cfg, patch):
        """Called by the main thread after a merge: move the baseline to the
        truth and pull back the authoritative values for exactly the fields
        this dialog submitted, keeping edits the user has not saved yet."""
        self._base = copy.deepcopy(main_cfg)
        if self.cfg is None:
            self.cfg = copy.deepcopy(main_cfg)
            return
        for k, v in (patch or {}).items():
            if isinstance(v, dict) and isinstance(self.cfg.get(k), dict):
                for kk in v:
                    if kk in main_cfg.get(k, {}):
                        self.cfg[k][kk] = copy.deepcopy(main_cfg[k][kk])
            elif k in main_cfg:
                self.cfg[k] = copy.deepcopy(main_cfg[k])
        tc = main_cfg.get("taskbar", {})
        self._last_quick = (bool(tc.get("enabled", False)),
                            round(float(tc.get("scale", 1.0)), 2))

    def _refresh(self):
        if self.on_refresh:
            self.on_refresh()
        self.hint.configure(text="正在刷新电量…")

    def _reset_pos(self):
        wc = self.cfg.setdefault("widget", {})
        wc["x"] = None
        wc["y"] = None
        if self.on_save:
            self.on_save(self.cfg)
        self.hint.configure(text="已重置到右下角默认位置。")

    def _quit(self):
        self.hide()
        if self.on_quit:
            self.on_quit()

    def hide(self):
        if self.win and self.win.winfo_exists():
            self.win.withdraw()

    # -- feedback from the main thread ----------------------------------
    def set_note(self, text):
        try:
            if self.win and self.win.winfo_exists():
                self.hint.configure(text=text)
        except Exception:
            pass

    def set_autostart_state(self, actual):
        """Reflect the *system's* autostart state, not the user's wish."""
        self.autostart_actual = bool(actual)
        if self.cfg is not None:
            self.cfg["autostart"] = bool(actual)
        if self._base is not None:
            self._base["autostart"] = bool(actual)
        try:
            if self.win and self.win.winfo_exists():
                self.vars["autostart"].set(bool(actual))
        except Exception:
            pass
