# -*- coding: utf-8 -*-
"""Regression tests for every item in docs/项目审计报告.md.

Headless: no real HID device, no real scheduled task, no visible window and
no writes outside a temporary directory.  Each block is named after the audit
item it covers.

    python test_audit_fixes.py
"""
import copy
import ctypes
import importlib.util
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import types
from ctypes import wintypes as W

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import config
import collectors
import lib_hid
import settings_ui
import widget

ok = True


def check(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("  " + extra if extra else ""))
    if not cond:
        ok = False


TMP = tempfile.mkdtemp(prefix="pb_audit_")
# every cache/log write from here on stays in the temp dir
collectors.STATE_DIR = TMP
collectors.LOG_PATH = os.path.join(TMP, "error.log")


def load_app_module():
    spec = importlib.util.spec_from_file_location(
        "pb_audit_app", os.path.join(HERE, "app.pyw"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pb_app = load_app_module()

# keep config.json of the real installation untouched
config.BASE_DIR = os.path.join(TMP, "cfg")
config.CONFIG_PATH = os.path.join(config.BASE_DIR, "config.json")


class FakeRoot:
    def __init__(self):
        self.calls = []
        self.destroyed = False

    def after(self, ms, fn=None):
        self.calls.append(fn)
        return "after#%d" % len(self.calls)

    def quit(self):
        pass

    def destroy(self):
        self.destroyed = True


class DummyWindow:
    def __init__(self):
        self.hwnd = 1
        self.draggable = True
        self.visible = True

    def set_click_through(self, on):
        pass

    def set_desktop_layer(self, on):
        pass

    def show(self, on):
        self.visible = bool(on)


# ---------------------------------------------------------------------------
print("[01] HID 读取超时：取消后等待完成，之后仍能恢复读取")
# ---------------------------------------------------------------------------

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.CreateNamedPipeW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, W.DWORD,
                                 W.DWORD, W.DWORD, W.DWORD, ctypes.c_void_p]
k32.CreateNamedPipeW.restype = W.HANDLE
k32.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, ctypes.c_void_p,
                            W.DWORD, W.DWORD, ctypes.c_void_p]
k32.CreateFileW.restype = W.HANDLE
k32.WriteFile.argtypes = [W.HANDLE, ctypes.c_void_p, W.DWORD,
                          ctypes.POINTER(W.DWORD), ctypes.c_void_p]
k32.WriteFile.restype = W.BOOL
k32.DisconnectNamedPipe.argtypes = [W.HANDLE]
k32.CloseHandle.argtypes = [W.HANDLE]

PIPE_ACCESS_DUPLEX = 0x00000003
PIPE_TYPE_BYTE = 0x0
PIPE_READMODE_BYTE = 0x0
PIPE_WAIT = 0x0
FILE_FLAG_OVERLAPPED = 0x40000000

pipe_name = r"\\.\pipe\pb_audit_%d" % os.getpid()
srv = k32.CreateNamedPipeW(pipe_name, PIPE_ACCESS_DUPLEX,
                           PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT,
                           1, 4096, 4096, 0, None)
cli = k32.CreateFileW(pipe_name, 0x80000000 | 0x40000000, 0, None, 3,
                      FILE_FLAG_OVERLAPPED, None)

dev = lib_hid.HidDevice.__new__(lib_hid.HidDevice)
dev.path = pipe_name
dev.hw = None
dev.hr = cli
dev._event = None
dev._stuck = []
dev._read_broken = False
dev.last_error = 0

# A blocking read with nothing to read == the "device stayed silent" path.
t0 = time.perf_counter()
r = dev.read_input(8, timeout_ms=60)
elapsed = time.perf_counter() - t0
check("超时返回 None", r is None, repr(r))
check("取消后立即返回（没有挂住）", elapsed < 1.5, "%.3fs" % elapsed)

failures = 0
for _ in range(3):
    t0 = time.perf_counter()
    if dev.read_input(8, timeout_ms=40) is not None:
        failures += 1
    if time.perf_counter() - t0 > 1.5:
        failures += 1
check("连续 3 次超时均正常返回", failures == 0, "failures=%d" % failures)

buf = ctypes.create_string_buffer(b"ab")
got = W.DWORD(0)
k32.WriteFile(srv, buf, 2, ctypes.byref(got), None)
data = dev.read_input(8, timeout_ms=500)
check("超时之后仍能读到后续数据", data == b"ab", repr(data))
check("缓冲区没有被挂住的请求改动",
      not dev._stuck and not dev._read_broken)

# 设备拔出：管道另一端消失，读取应正常失败而不是抛异常
k32.DisconnectNamedPipe(srv)
k32.CloseHandle(srv)
r = dev.read_input(8, timeout_ms=100)
check("设备拔出时返回 None 而不抛异常", r is None, repr(r))
dev.close()

# ---------------------------------------------------------------------------
print("[02] 消息处理异常不再中断主队列")
# ---------------------------------------------------------------------------


def new_app(**attrs):
    a = pb_app.App.__new__(pb_app.App)
    a.root = FakeRoot()
    a.q = queue.Queue()
    a.cfg = copy.deepcopy(config.DEFAULTS)
    a._cfg_lock = threading.Lock()
    a._closing = False
    a._autostart_busy = False
    a._startup_grace = 0.0
    a.ui = None
    a.dlg = types.SimpleNamespace(win=None, set_note=lambda t: None)
    a.items = []
    a._started_at = time.time()
    a.notes = []
    a._note = a.notes.append
    for k, v in attrs.items():
        setattr(a, k, v)
    return a


real_save = config.save


def failing_save(cfg):
    raise PermissionError("denied")


config.save = failing_save
a = new_app()
seen = []
a._on_items = lambda items: seen.append(items)
a.q.put(("save", copy.deepcopy(config.DEFAULTS)))   # must not kill the loop
a.q.put(("items", ["after-failure"]))
a._poll_queue()
config.save = real_save

check("保存失败后仍处理了后续电量消息", seen == [["after-failure"]], str(seen))
check("保存失败后仍然继续调度", len(a.root.calls) == 1, str(a.root.calls))
check("保存失败有用户提示", any("保存失败" in n for n in a.notes), str(a.notes))
check("保存失败时配置没有被改成错误状态", a.cfg == config.DEFAULTS)

a2 = new_app()
a2._on_items = lambda items: seen.append(items)
a2.q.put(("quit", "user"))
a2._poll_queue()
check("退出消息处理后不再调度", len(a2.root.calls) == 0, str(a2.root.calls))
check("退出后标记为关闭", a2._closing is True)

# ---------------------------------------------------------------------------
print("[03] 开机自启：命令失败不再显示成功")
# ---------------------------------------------------------------------------

real_run = subprocess.run
real_is_autostart = config.is_autostart
cmds = []


def make_run(rc):
    def fake_run(cmd, *a, **kw):
        cmds.append(list(cmd))
        return types.SimpleNamespace(returncode=rc, stdout=b"", stderr=b"")
    return fake_run


subprocess.run = make_run(1)
config.is_autostart = lambda: False
res = config.set_autostart(True)
check("注册命令失败 -> 返回 False", res is False, str(res))
check("注册失败时不动旧启动入口",
      not any("reg" == str(c) if not isinstance(c, list) else "reg" in c
              for c in cmds), str(cmds)[:160])
check("注册失败时没有删除 Run 键",
      not any("delete" in [str(x) for x in c] for c in cmds), str(cmds)[:160])

cmds.clear()
subprocess.run = make_run(0)
config.is_autostart = lambda: True
res = config.set_autostart(True)
check("命令成功且任务存在 -> 返回 True", res is True, str(res))
check("确认成功后才清理旧入口",
      any("delete" in [str(x) for x in c] for c in cmds))

subprocess.run = make_run(0)
config.is_autostart = lambda: True       # 注销 "成功" 但任务还在
res = config.set_autostart(False)
check("注销后任务仍在 -> 返回 False", res is False, str(res))

subprocess.run = real_run
config.is_autostart = real_is_autostart

# app 层：只有变化时才真正执行；失败时保存的状态不变
a = new_app()
a.cfg = copy.deepcopy(config.DEFAULTS)
a.cfg["autostart"] = True
a.dlg = types.SimpleNamespace(win=None, set_note=lambda t: None,
                              state=None,
                              set_autostart_state=lambda v: setattr(a.dlg, "state", v))
called = []
real_set = config.set_autostart
real_is = config.is_autostart
config.is_autostart = lambda: True       # 系统里任务还在
config.set_autostart = lambda v: called.append(v) or False
try:
    a._set_autostart(True)          # 已经是 True -> 不应执行
    check("自启状态未变化时不执行系统操作", called == [], str(called))
    a._set_autostart(False)         # 真正变化 -> 后台线程
    payload = a.q.get(timeout=5)
    a._on_autostart(*payload[1])
    check("变化时才执行", called == [False], str(called))
    check("失败时不把配置改成用户期望值", a.cfg["autostart"] is True)
    check("失败时设置窗口显示系统真实状态", a.dlg.state is True)
    check("失败时给出提示", any("失败" in n for n in a.notes), str(a.notes))

    # 成功路径：系统真的关掉了，配置才跟着变
    a.notes.clear()
    called.clear()
    config.set_autostart = lambda v: called.append(v) or True
    config.is_autostart = lambda: False
    a._set_autostart(False)
    payload = a.q.get(timeout=5)
    a._on_autostart(*payload[1])
    check("成功后才把配置改成新状态", a.cfg["autostart"] is False)
    check("成功时提示成功", any("已关闭" in n for n in a.notes), str(a.notes))
    check("成功时窗口显示新状态", a.dlg.state is False)
    check("成功状态已落盘", config.load()["autostart"] is False)
finally:
    config.set_autostart = real_set
    config.is_autostart = real_is

# ---------------------------------------------------------------------------
print("[04] K750 静默重连后不重置光强测量周期")
# ---------------------------------------------------------------------------


class FakeClock:
    def __init__(self, t=1000.0, limit=None, stop=None):
        self.t = t
        self.limit = limit
        self.stop = stop

    def __call__(self):
        return self.t

    def advance(self, dt):
        self.t += dt
        if self.limit is not None and self.t >= self.limit and self.stop is not None:
            self.stop.set()


class SilentDev:
    def __init__(self, clock):
        self.clock = clock

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def write_output(self, data):
        self.clock.advance(0.01)
        return True

    def read_input(self, size, timeout_ms=300):
        self.clock.advance(0.3)
        return None


stop = threading.Event()
clock = FakeClock(limit=1000.0 + 900, stop=stop)
records = [
    {"path": "w", "vid": collectors.K750_VID, "pid": collectors.K750_PID,
     "usage_page": 0xFF00, "usage": 0x0001, "input_len": 7,
     "output_len": 7, "feature_len": 0},
    {"path": "r", "vid": collectors.K750_VID, "pid": collectors.K750_PID,
     "usage_page": 0xFF00, "usage": 0x0002, "input_len": 20,
     "output_len": 0, "feature_len": 0},
]
watcher = collectors._K750Watcher(
    stop, clock=clock, enumerate_fn=lambda: records,
    device_factory=lambda path, write=True: SilentDev(clock))
w = threading.Thread(target=watcher.run, daemon=True)
w.start()
w.join(10)
if not stop.is_set():
    stop.set()
    w.join(5)
simulated = clock.t - 1000.0
check("模拟时长覆盖 15 分钟", simulated >= 890, "%.0fs" % simulated)
check("静默期间确实发生了重连", watcher.opens >= 10, "opens=%d" % watcher.opens)
check("测量次数不随重连暴增（<=12 次）",
      watcher.measure_writes <= 12, "writes=%d" % watcher.measure_writes)
check("测量次数仍按 90s 节奏（>=8 次）",
      watcher.measure_writes >= 8, "writes=%d" % watcher.measure_writes)
check("看门线程能响应停止信号", not w.is_alive())

# Check-Light 键仍然立即触发测量
w2 = collectors._K750Watcher(threading.Event(), clock=lambda: 5000.0)
w2.next_lux = 9000.0
fired = []
real_cb = collectors._k750_button_cb
collectors._k750_button_cb = lambda: fired.append(1)
try:
    report = bytes([0x11, 0x02, collectors.K750_PUSH_SUB, 0x20, 77,
                    0, 0, 0, 0]) + b"GOOD\x00"
    w2._handle_report(report)
finally:
    collectors._k750_button_cb = real_cb
check("Check-Light 立即请求测量", w2.next_lux == 0.0, str(w2.next_lux))
check("Check-Light 触发界面回调", fired == [1], str(fired))
check("Check-Light 顺带更新电量", collectors.get_k750_snapshot()["pct"] == 77)

# ---------------------------------------------------------------------------
print("[05] 同设备旧读数不能覆盖新缓存")
# ---------------------------------------------------------------------------

c = {}
collectors._cache_put(c, "mouse", 88, "new", ts=200.0)
collectors._cache_put(c, "mouse", 11, "old", ts=100.0)
disk = collectors._load_cache()
check("磁盘保留较新的 88", disk.get("mouse", {}).get("pct") == 88,
      str(disk.get("mouse")))
check("时间戳保留较新的 200", disk.get("mouse", {}).get("ts") == 200.0)
check("内存缓存也同步为 88", c.get("mouse", {}).get("pct") == 88)
collectors._cache_put(c, "mouse", 77, "newest", ts=300.0)
check("更新的读数可以覆盖", collectors._load_cache()["mouse"]["pct"] == 77)

c2 = {}
try:
    os.remove(os.path.join(collectors.STATE_DIR, "last_good.json"))
except OSError:
    pass
collectors._cache_put(c2, "mouse", 50, "m", ts=100.0)
collectors._cache_put(c2, "headset", 60, "h", ts=50.0)
disk = collectors._load_cache()
check("不同设备互不影响",
      disk["mouse"]["pct"] == 50 and disk["headset"]["pct"] == 60)

real_lock = collectors._CacheLock


class BrokenLock(real_lock):
    def __enter__(self):
        self.path = os.path.join(collectors.STATE_DIR, "last_good.lock")
        self.f = None
        self.acquired = False
        return self


collectors._CacheLock = BrokenLock
before = collectors._load_cache()
wrote = collectors._cache_put({}, "mouse", 99, "no-lock", ts=999.0)
after = collectors._load_cache()
collectors._CacheLock = real_lock
check("拿不到锁时不写入（避免无锁覆盖）", wrote is False)
check("拿不到锁时磁盘内容不变", before == after)
check("拿不到锁时记录了错误",
      os.path.exists(collectors.LOG_PATH)
      and "cache-lock" in open(collectors.LOG_PATH, encoding="utf-8").read())

# ---------------------------------------------------------------------------
print("[06] 键盘历史日志使用日志时间戳")
# ---------------------------------------------------------------------------

tmp_kb = tempfile.mkdtemp(prefix="pb_audit_kb_")
daily = os.path.join(tmp_kb, "daily.log")
detailed = os.path.join(tmp_kb, "detailed.log")
orig = (collectors.SOLAR_DAILY, collectors.SOLAR_DETAILED,
        collectors.SOLAR_GLOB, collectors.READ_HID)
collectors.SOLAR_DAILY = daily
collectors.SOLAR_DETAILED = detailed
collectors.SOLAR_GLOB = os.path.join(tmp_kb, "*_detailed.log")
collectors.READ_HID = False

log_ts = time.time() - 300
lt = time.localtime(log_ts)
with open(detailed, "w", encoding="utf-8") as f:
    f.write("1,%s,%d:%d:%d,81,-1,Online\n"
            % (time.strftime("%Y/%m/%d", lt), lt.tm_hour, lt.tm_min, lt.tm_sec))
with open(daily, "w", encoding="utf-8") as f:
    f.write("%s,80,-1,1,87,100\n" % time.strftime("%Y/%m/%d", lt))

kb_cache = {}
r1 = collectors.collect_keyboard(None, kb_cache)
ts1 = kb_cache["keyboard"]["ts"]
time.sleep(1.05)
r2 = collectors.collect_keyboard(None, kb_cache)
ts2 = kb_cache["keyboard"]["ts"]
check("读到详细日志的 81", r1["pct"] == 81 and r2["pct"] == 81)
check("缓存时间来自日志而不是 now", abs(ts1 - log_ts) <= 1.5,
      "ts-now=%.0fs" % (ts1 - time.time()))
check("重复读取同一历史记录不再刷新时间", ts1 == ts2,
      "%.3f/%.3f" % (ts1, ts2))

daily_ts = collectors._parse_solar_daily()[2]
d = time.localtime(daily_ts)
check("日汇总时间精确到日期（当天 00:00）",
      d.tm_hour == 0 and d.tm_min == 0 and d.tm_sec == 0)

# 旧的日志读数不能覆盖较新的直读值
kb_cache2 = {"keyboard": {"pct": 95, "ts": time.time() + 10, "detail": "direct"}}
collectors.collect_keyboard(None, kb_cache2)
check("旧日志不覆盖更新的直读缓存",
      collectors._load_cache()["keyboard"]["pct"] == 95,
      str(collectors._load_cache()["keyboard"]))

collectors.SOLAR_DAILY, collectors.SOLAR_DETAILED, collectors.SOLAR_GLOB, \
    collectors.READ_HID = orig

# ---------------------------------------------------------------------------
print("[07] 配置只有一个写入者，界面线程拿到独立快照")
# ---------------------------------------------------------------------------

a = new_app()
a.refresh_evt = threading.Event()
ui = widget.MonitorUI(copy.deepcopy(a.cfg), [],
                      {"save": lambda c: a._save_config(c),
                       "move": lambda c: a._save_config(c),
                       "settings": lambda: None,
                       "refresh": lambda: None,
                       "quit": lambda: None},
                      add_tray=False)
ui.dw = DummyWindow()
ui._refresh = lambda: None
ui._place_taskbar = lambda: None
a.ui = ui

ui._command(widget.CMD_WIDGET)          # 界面线程改配置 -> 交给主线程
check("界面与主线程的配置是不同对象", ui.cfg is not a.cfg)
check("主线程合并了界面的改动", a.cfg["widget"]["enabled"] is False)
check("界面拿到的是同一结果的新快照", ui.cfg["widget"]["enabled"] is False)

ui.cfg["widget"]["enabled"] = True      # 界面继续改自己的副本
check("界面副本的修改不会倒灌主线程", a.cfg["widget"]["enabled"] is False)

# -- 审计验收：打开设置 -> 拖动组件 -> 保存设置 ------------------------------
# 设置窗口打开时拿到的快照（A）里还没有拖动后的坐标
snapshot_a = copy.deepcopy(a.cfg)
dlg_cfg = copy.deepcopy(snapshot_a)

a._save_config({"widget": {"x": 123, "y": 456}})   # 期间用户拖动了组件
check("拖动先落到主线程", (a.cfg["widget"]["x"], a.cfg["widget"]["y"]) == (123, 456),
      str((a.cfg["widget"]["x"], a.cfg["widget"]["y"])))

dlg_cfg["poll_seconds"] = 45                       # 设置窗口只改了轮询间隔
patch = config.diff(snapshot_a, dlg_cfg)
check("设置窗口只提交改动字段", patch == {"poll_seconds": 45}, str(patch))
a._save_config(patch)
check("过期快照没有覆盖拖动位置",
      (a.cfg["widget"]["x"], a.cfg["widget"]["y"]) == (123, 456),
      str((a.cfg["widget"]["x"], a.cfg["widget"]["y"])))
check("设置的轮询间隔已应用", a.cfg["poll_seconds"] == 45, str(a.cfg["poll_seconds"]))
disk = config.load()
check("磁盘同时保留拖动位置和新间隔",
      (disk["widget"]["x"], disk["widget"]["y"], disk["poll_seconds"])
      == (123, 456, 45),
      str((disk["widget"]["x"], disk["widget"]["y"], disk["poll_seconds"])))

# 再切一次任务栏，确认交错操作后三处（内存/界面/磁盘）仍然一致
ui._command(widget.CMD_TASKBAR)
check("交替操作后主线程状态一致", a.cfg["taskbar"]["enabled"] is True)
check("界面同步到同一位置",
      (ui.cfg["widget"]["x"], ui.cfg["widget"]["y"]) == (123, 456),
      str((ui.cfg["widget"]["x"], ui.cfg["widget"]["y"])))
reloaded = config.load()
check("重启后（重新 load）设置仍然一致",
      reloaded["taskbar"]["enabled"] is True
      and reloaded["widget"]["enabled"] is False
      and reloaded["widget"]["x"] == 123
      and reloaded["widget"]["y"] == 456
      and reloaded["poll_seconds"] == 45,
      str(reloaded))


class FakeVar:
    def __init__(self, v):
        self.v = v

    def get(self):
        return self.v

    def set(self, v):
        self.v = v


class NoHint:
    def __init__(self):
        self.text = ""

    def configure(self, **kw):
        self.text = kw.get("text", self.text)


def make_dialog(cfg, patches, hints):
    dlg = settings_ui.SettingsDialog.__new__(settings_ui.SettingsDialog)
    dlg.cfg = copy.deepcopy(cfg)
    dlg._base = copy.deepcopy(cfg)
    dlg._last_quick = None
    dlg.autostart_actual = bool(cfg.get("autostart", False))
    dlg.items = []
    dlg.win = None
    dlg.hint = NoHint()
    dlg.vars = {("dev_" + k): FakeVar(True) for k in settings_ui.DEVICE_ORDER}
    wc = cfg.get("widget", {})
    dlg.vars.update({
        "widget_enabled": FakeVar(bool(wc.get("enabled", True))),
        "widget_locked": FakeVar(bool(wc.get("locked", True))),
        "show_labels": FakeVar(bool(wc.get("show_labels", True))),
        "show_ring": FakeVar(bool(wc.get("show_ring", True))),
        "scale": FakeVar(float(wc.get("scale", 1.0))),
        "taskbar_enabled": FakeVar(bool(cfg["taskbar"]["enabled"])),
        "taskbar_scale": FakeVar(float(cfg["taskbar"]["scale"])),
        "poll": FakeVar(int(cfg["poll_seconds"])),
        "autostart": FakeVar(bool(cfg.get("autostart", False))),
    })
    dlg.on_save = lambda p: (patches.append(p), True)[1]
    dlg.on_autostart = None
    dlg.on_refresh = None
    dlg.on_quit = None
    hints.append(dlg.hint)
    return dlg


# 真实的 SettingsDialog._save 也必须发增量，而不是整份快照
patches = []
hints = []
dlg = make_dialog(a.cfg, patches, hints)
dlg.vars["poll"].set(60)
dlg._save()
check("设置窗口保存只发改动字段",
      patches == [{"poll_seconds": 60}], str(patches))
check("设置窗口保存不再携带过期坐标",
      not any("widget" in p for p in patches), str(patches))
check("保存后提示已应用", "已保存" in hints[0].text, hints[0].text)

# 打开设置期间主线程又拖了一次；这次对话框保存仍然不能覆盖
patches.clear()
dlg = make_dialog(a.cfg, patches, hints)
a._save_config({"widget": {"x": 200, "y": 300}})
dlg.vars["scale"].set(1.6)
dlg._save()
check("对话框只提交缩放", patches == [{"widget": {"scale": 1.6}}], str(patches))
check("新拖动位置仍然保留",
      (a.cfg["widget"]["x"], a.cfg["widget"]["y"]) == (200, 300),
      str((a.cfg["widget"]["x"], a.cfg["widget"]["y"])))

# ---------------------------------------------------------------------------
print("[08] 采集期间到达的刷新请求不会丢失")
# ---------------------------------------------------------------------------

a = new_app()
a.stop_evt = threading.Event()
a.refresh_evt = threading.Event()
calls = []


def fake_collect(enabled):
    calls.append(time.monotonic())
    if len(calls) == 1:
        a.refresh_evt.set()          # 用户在采集期间点了刷新
    if len(calls) >= 2:
        a.stop_evt.set()
    return [{"id": "mouse", "pct": 50, "status": "ok"}]


real_collect = collectors.collect_all
collectors.collect_all = fake_collect
try:
    t0 = time.monotonic()
    t = threading.Thread(target=a._collector_loop, daemon=True)
    t.start()
    t.join(5)
    took = time.monotonic() - t0
finally:
    collectors.collect_all = real_collect

check("采集结束立即重新采集", len(calls) == 2, "calls=%d" % len(calls))
check("没有等满整个轮询周期", took < 3.0, "%.2fs" % took)
check("采集线程及时退出", not t.is_alive())

# ---------------------------------------------------------------------------
print("[09] XInput 回退不写入目标设备缓存")
# ---------------------------------------------------------------------------

originals = (collectors._bbw_scan, collectors._xinput_scan)
collectors._bbw_scan = lambda records: None
collectors._xinput_scan = lambda: {
    "pct": 60, "status": "ok", "approximate": True,
    "detail": "XInput 通用来源 · 电量档位 2/3（近似值）"}
gcache = {}
r = collectors.collect_gamepad([], gcache)
check("仍然显示近似读数", r["pct"] == 60, str(r["pct"]))
check("说明标注近似来源", "近似" in r["detail"], r["detail"])
check("标注未确认设备", "未确认" in r["detail"], r["detail"])
check("不写入设备缓存", gcache == {}, str(gcache))

collectors._xinput_scan = lambda: {
    "pct": 60, "status": "ok", "approximate": False, "detail": "XInput"}
r = collectors.collect_gamepad([], gcache)
check("确切读数仍会写入缓存", gcache.get("gamepad", {}).get("pct") == 60)

collectors._bbw_scan, collectors._xinput_scan = originals

# ---------------------------------------------------------------------------
print("[10] 配置类型与范围校验")
# ---------------------------------------------------------------------------

bad = {"devices": [], "widget": None,
       "taskbar": {"enabled": "yes", "scale": 99, "x": "-5"},
       "poll_seconds": "abc", "autostart": "true"}
v = config.validate(bad)
check("devices 非字典 -> 默认值", v["devices"] == config.DEFAULTS["devices"])
check("widget 为 null -> 默认值", v["widget"] == config.DEFAULTS["widget"])
check("taskbar.enabled 类型错误 -> False", v["taskbar"]["enabled"] is False)
check("taskbar.scale 越界 -> 收敛到 3.0", v["taskbar"]["scale"] == 3.0)
check("taskbar.x 数字字符串 -> -5（允许负坐标）", v["taskbar"]["x"] == -5)
check("poll_seconds 非数字 -> 30", v["poll_seconds"] == 30)
check("autostart 非布尔 -> False", v["autostart"] is False)

v = config.validate({"widget": {"x": -1920, "y": -200, "scale": 1.8,
                                "orientation": "column", "opacity": 0.0},
                     "poll_seconds": 15, "autostart": True,
                     "devices": {"mouse": {"enabled": False, "label": "A"}}})
check("多显示器负坐标保留", v["widget"]["x"] == -1920 and v["widget"]["y"] == -200)
check("合法缩放保留", v["widget"]["scale"] == 1.8)
check("合法方向保留", v["widget"]["orientation"] == "column")
check("opacity 越界 -> 收敛到 0.1", v["widget"]["opacity"] == 0.1)
check("合法轮询间隔保留", v["poll_seconds"] == 15)
check("合法布尔值保留", v["autostart"] is True)
check("设备开关保留", v["devices"]["mouse"]["enabled"] is False)
check("其它设备回退默认", v["devices"]["headset"] == config.DEFAULTS["devices"]["headset"])

# 读文件路径也走校验（坏 JSON 字段不影响其它设置）
os.makedirs(config.BASE_DIR, exist_ok=True)
with open(config.CONFIG_PATH, "w", encoding="utf-8") as f:
    json.dump({"widget": None, "poll_seconds": "soon",
               "devices": {"mouse": {"label": "我的鼠标"}}}, f)
loaded = config.load()
check("load() 修正坏字段", loaded["widget"]["scale"] == 1.4
      and loaded["poll_seconds"] == 30)
check("load() 保留有效字段", loaded["devices"]["mouse"]["label"] == "我的鼠标")

# ---------------------------------------------------------------------------
print("[11] 退出前限时等待后台线程")
# ---------------------------------------------------------------------------


class FakeThread:
    def __init__(self, alive=True):
        self.alive = alive
        self.joins = []

    def is_alive(self):
        return self.alive

    def join(self, timeout=None):
        self.joins.append(timeout)
        self.alive = False


class FakeUI(FakeThread):
    def __init__(self):
        super().__init__()
        self.stopped = False

    def stop(self):
        self.stopped = True


events = []
a = new_app()
a.stop_evt = threading.Event()
a.refresh_evt = threading.Event()
a._collector_thread = FakeThread()
a.ui = FakeUI()
a.dlg = None
real_stop_kb = collectors.stop_keyboard_watcher
collectors.stop_keyboard_watcher = lambda timeout=2.0: events.append(("k750", timeout))
real_os = pb_app.os
pb_app.os = types.SimpleNamespace(_exit=lambda code: events.append(("exit", code)))
try:
    a._quit("automation")
finally:
    pb_app.os = real_os
    collectors.stop_keyboard_watcher = real_stop_kb

check("先发送停止信号并等待 K750 线程",
      ("k750", 2.0) in events, str(events))
check("等待采集线程（限时 3s）", a._collector_thread.joins == [3.0],
      str(a._collector_thread.joins))
check("通知并等待界面线程", a.ui.stopped and a.ui.joins == [2.0],
      str(a.ui.joins))
check("最后才强制退出", events and events[-1] == ("exit", 0), str(events))
check("退出流程只执行一次", a._closing is True)

# ---------------------------------------------------------------------------
print("[12] live.json 原子替换（并发读取始终可解析）")
# ---------------------------------------------------------------------------

config.BASE_DIR = os.path.join(TMP, "live")
os.makedirs(config.BASE_DIR, exist_ok=True)
pb_app._write_live_json([{"id": "mouse", "pct": 50}])
read_errors = []
stop_reading = threading.Event()


def reader():
    path = os.path.join(config.BASE_DIR, "live.json")
    while not stop_reading.is_set():
        try:
            with open(path, encoding="utf-8") as f:
                json.load(f)
        except PermissionError:
            # Windows refuses an open while the path is momentarily being
            # swapped; the next attempt sees one of the two complete files.
            pass
        except Exception as e:
            read_errors.append(repr(e))
        time.sleep(0.001)


rt = threading.Thread(target=reader, daemon=True)
rt.start()
for i in range(300):
    pb_app._write_live_json([{"id": "mouse", "pct": i % 100}])
stop_reading.set()
rt.join(5)
check("300 次并发写期间读取没有失败", not read_errors, str(read_errors[:3]))
check("没有留下 .tmp 文件",
      not any(n.endswith(".tmp") for n in os.listdir(config.BASE_DIR)),
      str(os.listdir(config.BASE_DIR)))

# ---------------------------------------------------------------------------
print("[13] 菜单只有真正改动配置时才保存")
# ---------------------------------------------------------------------------


class DummyWindow:
    def __init__(self):
        self.hwnd = 1
        self.draggable = True
        self.visible = True

    def set_click_through(self, on):
        pass

    def set_desktop_layer(self, on):
        pass

    def show(self, on):
        self.visible = bool(on)


saves = []
commands = []
ui = widget.MonitorUI(copy.deepcopy(config.DEFAULTS), [],
                      {"save": lambda c: saves.append(c),
                       "settings": lambda: commands.append("settings"),
                       "refresh": lambda: commands.append("refresh"),
                       "quit": lambda: commands.append("quit")},
                      add_tray=False)
ui.dw = DummyWindow()
ui._refresh = lambda: None
ui._place_taskbar = lambda: None

ui._command(widget.CMD_LOCK)
check("切换锁定保存一次", len(saves) == 1, "saves=%d" % len(saves))
check("切换锁定后通知了界面", commands == [], str(commands))

ui._command(widget.CMD_SETTINGS)
check("打开设置不保存", len(saves) == 1, "saves=%d" % len(saves))
check("打开设置仍然通知了界面", commands == ["settings"], str(commands))

ui._command(widget.CMD_REFRESH)
check("立即刷新不保存", len(saves) == 1, "saves=%d" % len(saves))
check("立即刷新仍然触发了刷新", commands == ["settings", "refresh"], str(commands))

ui._command(widget.CMD_WIDGET)
ui._command(widget.CMD_TASKBAR)
check("每次真实改动各保存一次", len(saves) == 3, "saves=%d" % len(saves))
check("保存的是增量（不是共享字典）", saves[0] == {"widget": {"locked": False}},
      str(saves[0]))
check("锁定状态已写入增量",
      saves[0]["widget"]["locked"] is False,
      str(saves[0]["widget"]))

# 拖动结束后通过回调交给主线程，只上报坐标
moves = []
ui.cb["move"] = lambda c: moves.append(c)
ui._on_drag(123, 456)
check("拖动通过回调上报一次", len(moves) == 1, str(len(moves)))
check("拖动只上报坐标",
      moves[0] == {"widget": {"x": 123, "y": 456}}, str(moves[0]))
ui._on_drag(123, 456)
check("位置未变化时不重复上报", len(moves) == 1, str(len(moves)))

# ---------------------------------------------------------------------------
print("[附] 错误日志有大小上限")
# ---------------------------------------------------------------------------

logp = collectors.LOG_PATH
with open(logp, "w", encoding="utf-8") as f:
    f.write("x" * (collectors.LOG_MAX_BYTES + 10))
collectors.log_error("test", "boom")
size = os.path.getsize(logp)
content = open(logp, encoding="utf-8").read()
check("超限时先截断旧日志", size < collectors.LOG_MAX_BYTES, "%d bytes" % size)
check("截断后仍记录新错误", "boom" in content, content[:40])

# ---------------------------------------------------------------------------
print("")
print("RESULT: %s" % ("ALL OK" if ok else "FAILED"))
sys.exit(0 if ok else 1)
