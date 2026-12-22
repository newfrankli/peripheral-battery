# -*- coding: utf-8 -*-
"""Keyboard source priority: live detailed log beats the daily summary.

Uses synthetic logs so the result does not depend on what the Solar service
happened to write today.
"""
import os
import sys
import tempfile
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import collectors as c

ok = True
# keep the regression test off the real receiver
c.READ_HID = False


def check(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("  " + extra if extra else ""))
    if not cond:
        ok = False


tmp = tempfile.mkdtemp(prefix="pb_kb_")
daily = os.path.join(tmp, "daily.log")
detailed = os.path.join(tmp, "detailed.log")

# keep the originals so other tests are unaffected
orig_daily, orig_detailed, orig_glob = c.SOLAR_DAILY, c.SOLAR_DETAILED, c.SOLAR_GLOB
c.SOLAR_DAILY = daily
c.SOLAR_DETAILED = detailed
c.SOLAR_GLOB = os.path.join(tmp, "*_detailed.log")


def hhmmss(ts):
    t = time.localtime(ts)
    return "%d:%d:%d" % (t.tm_hour, t.tm_min, t.tm_sec)


def write_daily(pct, day=None):
    day = day or time.strftime("%Y/%m/%d")
    with open(daily, "w", encoding="utf-8") as f:
        f.write("%s,%d,-1,1,87,100\n" % (day, pct))


def write_detailed(pct, ts, state="Online"):
    day = time.strftime("%Y/%m/%d", time.localtime(ts))
    with open(detailed, "w", encoding="utf-8") as f:
        f.write("1,%s,%s,%d,-1,%s\n" % (day, hhmmss(ts), pct, state))


def collect():
    return c.collect_keyboard(None, {})


now = time.time()

print("[1] 详细日志新鲜 -> 用详细日志的实时值")
write_daily(99)
write_detailed(100, now - 60)
r = collect()
check("取详细日志的 100", r["pct"] == 100, str(r["pct"]))
check("状态在线", r["status"] == "ok", r["status"])
check("说明不带日汇总", "日汇总" not in r["detail"], r["detail"])

print("[2] 详细日志只有 -1（链路丢失）-> 回退日汇总")
write_daily(97)
write_detailed(-1, now - 60, "LinkLoss")
r = collect()
check("回退到日汇总 97", r["pct"] == 97, str(r["pct"]))
check("说明标注日汇总", "日汇总" in r["detail"], r["detail"])

print("[3] 详细日志停在 40 分钟前 -> 回退日汇总")
write_daily(96)
write_detailed(95, now - 2400)
os.utime(detailed, (now - 2400, now - 2400))
r = collect()
check("取日汇总 96", r["pct"] == 96, str(r["pct"]))
check("说明标注日汇总", "日汇总" in r["detail"], r["detail"])

print("[4] 详细日志 10 小时没写 -> 休眠/过期，不再声称在线")
os.utime(detailed, (now - 36000, now - 36000))
r = collect()
check("状态不是 ok", r["status"] != "ok", r["status"])
check("说明是小时前", "小时前" in r["detail"], r["detail"])

print("[5] 日志全没了 -> 走缓存")
os.remove(daily)
os.remove(detailed)
cache = {"keyboard": {"pct": 42, "ts": now, "detail": ""}}
r = c.collect_keyboard(None, cache)
check("用缓存值 42", r["pct"] == 42, str(r["pct"]))
check("状态 offline", r["status"] == "offline", r["status"])

c.SOLAR_DAILY, c.SOLAR_DETAILED, c.SOLAR_GLOB = orig_daily, orig_detailed, orig_glob

print("")
print("RESULT: %s" % ("ALL OK" if ok else "FAILED"))
sys.exit(0 if ok else 1)