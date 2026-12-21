# -*- coding: utf-8 -*-
"""Headset failure modes: a dead dongle channel must not look like a
powered-off headset, because the fix is different (replug vs. power on).
"""
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import collectors as c

ok = True


def check(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("  " + extra if extra else ""))
    if not cond:
        ok = False


REAL = {"vid": 0x38B1, "pid": 0x3418, "usage_page": 0xFF00,
        "input_len": 64, "output_len": 64, "path": "\\\\?\\fake"}

print("[1] 接收器不在 -> noplug，提示插上")
r = c.collect_headset([], {})
check("status=noplug", r["status"] == "noplug", r["status"])
check("说明提到未插入", "接收器" in r["detail"], r["detail"])

print("[2] 接口在但写不进去（本次故障） -> dead，提示拔插")
real_dev = c.lib_hid.HidDevice


class NoWrite:
    def __init__(self, *a, **k):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def read_input(self, *a, **k):
        return None

    def write_output(self, data):
        return False


c.lib_hid.HidDevice = NoWrite
cache = {"headset": {"pct": 88, "ts": time.time() - 3600, "detail": ""}}
r = c.collect_headset([REAL], cache)
check("status=dead", r["status"] == "dead", r["status"])
check("提示拔插接收器", "拔插" in r["detail"], r["detail"])
check("保留上次读数 88", r["pct"] == 88, str(r["pct"]))
check("写明上次时间", "上次" in r["detail"], r["detail"])

print("[3] 能写但没回复 -> offline，说明是耳机没开")
class WritesOnly(NoWrite):
    def write_output(self, data):
        return True


c.lib_hid.HidDevice = WritesOnly
r = c.collect_headset([REAL], cache)
check("status=offline", r["status"] == "offline", r["status"])
check("提示未连接或关机", "关机" in r["detail"] or "未连接" in r["detail"], r["detail"])
check("不是 dead", r["status"] != "dead", r["status"])

print("[4] 正常回复 -> ok")
class Replies(NoWrite):
    def write_output(self, data):
        return True

    def read_input(self, size, timeout_ms=300):
        # FF 00 04 FA 0C 2A ...  -> 42%
        return bytes([0xFF, 0x00, 0x04, 0xFA, 0x0C, 0x2A] + [0] * 58)


c.lib_hid.HidDevice = Replies
r = c.collect_headset([REAL], {})
check("status=ok", r["status"] == "ok", r["status"])
check("读到 42%", r["pct"] == 42, str(r["pct"]))

print("[5] 开机未就绪：第一次写失败，重试后恢复 -> ok，不报拔插")
class SlowWake(Replies):
    tries = 0

    def write_output(self, data):
        SlowWake.tries += 1
        if SlowWake.tries == 1:
            self.last_error = 31      # ERROR_GEN_FAILURE: device not ready yet
            return False
        return True


c.lib_hid.HidDevice = SlowWake
r = c.collect_headset([REAL], {})
check("重试后恢复", r["status"] == "ok", r["status"])
check("读到 42%", r["pct"] == 42, str(r["pct"]))
check("确实重试过", SlowWake.tries >= 2, str(SlowWake.tries))
check("没有喊拔插", "拔插" not in r.get("detail", ""), r.get("detail"))

print("[6] 不可写集合(错误码 1)不浪费时间重试")
class NoOutputReport(NoWrite):
    calls = 0

    def write_output(self, data):
        NoOutputReport.calls += 1
        self.last_error = 1           # ERROR_INVALID_FUNCTION
        return False


c.lib_hid.HidDevice = NoOutputReport
r = c.collect_headset([REAL], {})
check("判定 dead", r["status"] == "dead", r["status"])
check("只试一次", NoOutputReport.calls == 1, str(NoOutputReport.calls))

c.lib_hid.HidDevice = real_dev

print("")
print("RESULT: %s" % ("ALL OK" if ok else "FAILED"))
sys.exit(0 if ok else 1)
