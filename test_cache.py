# -*- coding: utf-8 -*-
"""Regression test: last_good.json survives concurrent writers.

Several processes touch the cache (main app, verify, settings).  Without a
lock two of them interleave into the same temp file and the JSON gets
truncated, which used to wipe every cached battery value.
"""
import json
import os
import subprocess
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import collectors

P = os.path.join(os.environ["LOCALAPPDATA"], "PeriphBattery", "last_good.json")
ok = True


def check(name, cond, extra=""):
    global ok
    print(("  PASS  " if cond else "  FAIL  ") + name + ("  " + extra if extra else ""))
    if not cond:
        ok = False


backup = None
if os.path.exists(P):
    with open(P, encoding="utf-8") as f:
        backup = f.read()

CHILD = (
    "import sys\n"
    "sys.path.insert(0, r'%s')\n"
    "import collectors\n"
    "i = int(sys.argv[1])\n"
    "for n in range(60):\n"
    "    c = collectors._load_cache()\n"
    "    collectors._cache_put(c, 'stress%%d' %% i, 40 + i, 'x')\n"
) % HERE

try:
    print("[1] 8 processes x 60 concurrent cache writes")
    procs = [subprocess.Popen([sys.executable, "-c", CHILD, str(i)], cwd=HERE)
             for i in range(8)]
    for pr in procs:
        pr.wait()

    raw = open(P, encoding="utf-8").read()
    try:
        data = json.loads(raw)
        parsed = True
    except Exception as e:
        data = {}
        parsed = False
        print("     parse error:", e)

    check("并发写后 JSON 仍然合法", parsed)
    keys = sorted(data.keys())
    want = ["stress%d" % i for i in range(8)]
    check("8 个进程的 key 全部保留", all(k in keys for k in want),
          "got %d keys" % len(keys))
    check("没有产生 .tmp 残留",
          not any(n.endswith(".tmp") for n in os.listdir(os.path.dirname(P))))

    print("[2] 按时间戳合并（旧值不覆盖新值）")
    c = {}
    collectors._cache_put(c, "fresh", 77, "new")
    old = collectors._load_cache()
    stale = {"pct": 11, "ts": 1.0, "detail": "old"}
    merged = dict(old)
    merged["fresh"] = stale
    with collectors._CacheLock():
        collectors._save_cache(merged)
    collectors._cache_put(c, "fresh", 88, "newer")
    got = collectors._load_cache().get("fresh", {}).get("pct")
    check("后写的更新值生效", got == 88, "got %s" % got)

    print("[3] _cache_get 忽略损坏条目")
    check("pct=None 的条目被忽略",
          collectors._cache_get({"k": {"pct": None}}, "k") is None)
    check("非 dict 条目被忽略",
          collectors._cache_get({"k": "junk"}, "k") is None)

    print("[4] 恢复")
finally:
    if backup is None:
        try:
            os.remove(P)
        except Exception:
            pass
    else:
        with open(P, "w", encoding="utf-8") as f:
            f.write(backup)

print()
print("结论: " + ("全部通过" if ok else "有失败项"))
sys.exit(0 if ok else 1)
