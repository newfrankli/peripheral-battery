"""Per-device battery collectors.

Every collector returns a dict:
    id, name, pct (int|None), status ('ok','charging','asleep','offline',
    'missing','stale','wired'), detail (short human text), source
"""
from __future__ import annotations

import ctypes
import os
import re
import time
import glob
from datetime import datetime

import lib_hid

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

STATE_DIR = os.path.join(os.environ.get("LOCALAPPDATA", r"C:\Temp"), "PeriphBattery")


def _ensure_state_dir():
    os.makedirs(STATE_DIR, exist_ok=True)
    return STATE_DIR


def _load_cache():
    import json
    p = os.path.join(_ensure_state_dir(), "last_good.json")
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_cache(cache):
    import json
    try:
        p = os.path.join(_ensure_state_dir(), "last_good.json")
        tmp = "%s.%d.tmp" % (p, os.getpid())
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=1)
        os.replace(tmp, p)
    except Exception:
        pass


class _CacheLock:
    """Exclusive inter-process lock around the read-merge-write cycle.

    Several processes touch last_good.json (main app, verify script, settings
    window).  Without a lock two of them interleave their writes into the same
    temp file and the JSON ends up truncated/duplicated."""

    def __init__(self):
        self.path = os.path.join(_ensure_state_dir(), "last_good.lock")
        self.f = None

    def __enter__(self):
        try:
            import msvcrt
            self.f = open(self.path, "a+b")
            self.f.seek(0)
            msvcrt.locking(self.f.fileno(), msvcrt.LK_LOCK, 1)
        except Exception:
            self.f = None
        return self

    def __exit__(self, *exc):
        if self.f is not None:
            try:
                import msvcrt
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
            except Exception:
                pass
            try:
                self.f.close()
            except Exception:
                pass
        return False


def _cache_get(cache, key):
    e = cache.get(key)
    if not e or not isinstance(e, dict):
        return None
    if e.get("pct") is None:
        return None
    return e


def _cache_put(cache, key, pct, detail=""):
    entry = {"pct": int(pct), "ts": time.time(), "detail": detail}
    cache[key] = entry
    with _CacheLock():
        try:
            disk = _load_cache()
            for k, v in disk.items():
                if not isinstance(v, dict) or k == key:
                    continue
                cur = cache.get(k)
                if not cur or v.get("ts", 0) > cur.get("ts", 0):
                    cache[k] = v
        except Exception:
            pass
        _save_cache(cache)


def _pick(records, vid, pid, usage_page=None, usage=None, min_in=0, min_out=0,
          max_in=None):
    res = []
    for r in records:
        if r["vid"] != vid or r["pid"] != pid:
            continue
        if usage_page is not None and r["usage_page"] != usage_page:
            continue
        if usage is not None and r["usage"] != usage:
            continue
        if r["input_len"] < min_in or r["output_len"] < min_out:
            continue
        if max_in is not None and r["input_len"] > max_in:
            continue
        res.append(r)
    return res


# ---------------------------------------------------------------------------
# 1) AULA / 狼蛛 V3 SE  (Compx-style 17 byte, report id 0x08)
# ---------------------------------------------------------------------------

def _compx_crc(frame):
    return (0x55 - (sum(frame[:16]) & 0xFF)) & 0xFF


def _compx_query(path, cmd, olen=17):
    rec = {"w": 0, "frames": []}
    try:
        with lib_hid.HidDevice(path, write=True) as dev:
            frame = [0] * 17
            frame[0] = 0x08
            frame[1] = cmd
            frame[16] = _compx_crc(frame)
            # drain stale reports (never before the write of the first attempt)
            for _ in range(2):
                dev.read_input(olen, 20)
            ok = dev.write_output(frame)
            rec["w"] = 1 if ok else 0
            for _ in range(3):
                data = dev.read_input(olen, 220)
                if data:
                    rec["frames"].append(data)
                else:
                    break
    except Exception as e:
        rec["error"] = str(e)
    return rec


def collect_mouse(records, cache):
    name = "狼蛛 V3 SE"
    res = {"id": "mouse", "name": name, "pct": None, "status": "missing",
           "detail": "", "source": "compx"}
    cands = _pick(records, 0x3554, 0xF5D5, usage_page=0xFF02, min_in=17, min_out=17)
    if not cands:
        # fall back to any 3554 collection with a 17-byte report pair
        cands = [r for r in records if r["vid"] == 0x3554 and r["input_len"] == 17
                 and r["output_len"] == 17]
    if not cands:
        return res
    rec = cands[0]
    q = _compx_query(rec["path"], 0x04, 17)
    frame = None
    for f in q["frames"]:
        if len(f) >= 17 and f[0] in (0x08, 0x09) and f[1] == 0x04:
            if f[16] in (_compx_crc(f), (0x55 - (sum([0x08] + list(f[1:16])) & 0xFF)) & 0xFF):
                frame = f
                break
    if frame:
        pct = frame[6]
        charging = frame[7] != 0
        mv = (frame[8] << 8) | frame[9]
        if pct <= 100:
            status = "charging" if charging else "ok"
            if pct == 0 and not charging:
                # link check frame (cmd 0x03) tells whether the mouse is awake
                link = _compx_query(rec["path"], 0x03, 17)
                online = False
                for lf in link["frames"]:
                    if len(lf) >= 17 and lf[0] in (0x08, 0x09) and lf[1] == 0x03:
                        # Octans: online when resp[2] == 0 and resp[6] == 1
                        online = (lf[2] == 0 and lf[6] == 1) or lf[5] == 1 and lf[7] > 0
                        break
                status = "ok" if (online and not charging) else "asleep"
            res.update(pct=pct, status=status,
                       detail=(f"{mv} mV" if mv else "") +
                              (" · 充电中" if charging else ""))
            if pct > 0:
                _cache_put(cache, "mouse", pct, res["detail"])
                res["pct"] = pct
            elif status == "charging":
                res["pct"] = 0
            else:
                c = _cache_get(cache, "mouse")
                if c:
                    res["pct"] = c["pct"]
                    res["detail"] = (res["detail"] + " · 休眠，为上次读数").strip(" ·")
            return res
    # no usable reply
    c = _cache_get(cache, "mouse")
    if c:
        res.update(pct=c["pct"], status="asleep",
                   detail="休眠，为上次读数（%s）" % _ago(c["ts"]))
    else:
        res.update(status="asleep", detail="鼠标休眠中")
    return res


def _ago(ts):
    d = max(0, int(time.time() - ts))
    if d < 90:
        return "刚刚"
    if d < 3600:
        return f"{d // 60} 分钟前"
    if d < 86400:
        return f"{d // 3600} 小时前"
    return f"{d // 86400} 天前"


# ---------------------------------------------------------------------------
# 2) iKF 影刺 Pro  (Jieli/LinkCodec 64 byte frames)
# ---------------------------------------------------------------------------

IKF_REQUEST = bytes([0x02, 0x55, 0x80, 0x00, 0x06, 0x00, 0xFF,
                     0x00, 0x02, 0xFA, 0x0C, 0xAA])


def _parse_ikf(frame):
    """Return (percent, charging) from a Jieli LinkCodec reply."""
    if not frame:
        return None
    b = frame
    for i in range(len(b) - 5):
        if b[i] != 0xFF:
            continue
        alen = b[i + 2]
        if alen == 0 or i + 3 + alen > len(b):
            continue
        payload = b[i + 3:i + 3 + alen]
        if payload and payload[0] == 0xFA and len(payload) >= 3 and payload[1] == 0x0C:
            return int(payload[2]), False
        if payload and payload[0] == 0x0C and len(payload) >= 2:
            return int(payload[1]), False
    # very old firmware: direct -> 55 80 .. 0C <pct>
    m = re.search(rb"\x0c(.)", b)
    if m:
        return m.group(1)[0], False
    return None


def _ikf_query(rec, attempts=3):
    """Ask one HID collection for the headset battery.

    Returns (state, pct, charging, err) where state is
      'ok'      got a real reading
      'nowrite' this collection has no usable output report
      'noreply' the write went through but the headset stayed silent
    """
    last_err = 0
    for attempt in range(attempts):
        try:
            with lib_hid.HidDevice(rec["path"], write=True) as dev:
                # flush stale reports; this also nudges a dongle that fell
                # into USB selective suspend back to D0
                for _ in range(3):
                    dev.read_input(rec["input_len"], 15)
                req = list(IKF_REQUEST) + [0] * (64 - len(IKF_REQUEST))
                if not dev.write_output(req[:64]):
                    last_err = getattr(dev, "last_error", 0)
                    # ERROR_INVALID_FUNCTION / ERROR_INVALID_PARAMETER mean
                    # this collection simply has no output report; retrying
                    # only wakes the dongle for nothing.
                    if last_err in (1, 87):
                        return ("nowrite", None, False, last_err)
                else:
                    for _ in range(8):
                        data = dev.read_input(rec["input_len"], 160)
                        if not data:
                            continue
                        p = _parse_ikf(data)
                        if p and 0 <= p[0] <= 100:
                            return ("ok", p[0], p[1], 0)
                    return ("noreply", None, False, 0)
        except Exception as e:
            last_err = getattr(e, "winerror", 0) or last_err
        if attempt + 1 < attempts:
            # Device may still be coming up after boot / resume.  A short
            # pause plus a fresh handle is usually enough to recover.
            time.sleep(0.2)
    return ("nowrite", None, False, last_err)


def collect_headset(records, cache):
    res = {"id": "headset", "name": "iKF 影刺 Pro", "pct": None,
           "status": "missing", "detail": "", "source": "ikf"}
    cands = [r for r in records if r["vid"] == 0x38B1 and r["pid"] == 0x3418
             and r["input_len"] >= 64 and r["output_len"] >= 64]
    if not cands:
        res.update(status="noplug", detail="未检测到 2.4G 接收器")
        return res
    # FF00 is the writable vendor collection; FF02 also advertises 64-byte
    # reports but has no output report at all (write fails with err 1).
    cands.sort(key=lambda r: (r["usage_page"] != 0xFF00, r["input_len"]))
    got = None
    wrote = False
    for rec in cands[:3]:
        state, pct, charging, _err = _ikf_query(rec)
        if state == "ok":
            got = (pct, charging)
            break
        if state == "noreply":
            wrote = True
    if got:
        pct, charging = got
        res.update(pct=pct, status="charging" if charging else "ok",
                   detail="2.4G 无线")
        _cache_put(cache, "headset", pct, res["detail"])
        return res
    # Distinguish the two failure modes, because the fix is completely
    # different: a dead vendor channel needs a physical replug, while a
    # powered-off headset just needs to be switched on.  The audio endpoint
    # stays healthy in the first case, which is why it looks like nothing
    # is wrong.
    if not wrote:
        status = "dead"
        why = "接收器无响应，请拔插 2.4G 接收器"
    else:
        status = "offline"
        why = "耳机未连接或已关机"
    c = _cache_get(cache, "headset")
    if c:
        res.update(pct=c["pct"], status=status,
                   detail="%s（上次 %s）" % (why, _ago(c["ts"])))
    else:
        res.update(status=status, detail=why)
    return res


# ---------------------------------------------------------------------------
# 3) Logitech K750 through the Logitech Solar service log
# ---------------------------------------------------------------------------

SOLAR_DETAILED = r"C:\ProgramData\LogiShrd\SolarApp\QID4002_3D3A17A8_detailed.log"
SOLAR_DAILY = r"C:\ProgramData\LogiShrd\SolarApp\QID4002_3D3A17A8.log"
SOLAR_GLOB = r"C:\ProgramData\LogiShrd\SolarApp\*_detailed.log"


def _read_tail(path, nbytes=16384):
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - nbytes))
        return f.read().decode("utf-8", "ignore")


def _parse_log_time(date_s, time_s):
    """'2026/12/9' + '14:3:50' -> epoch seconds (0.0 when unparseable)."""
    try:
        y, mo, da = [int(x) for x in date_s.split("/")]
        hh, mi, ss = [int(x) for x in time_s.split(":")]
        return time.mktime((y, mo, da, hh, mi, ss, 0, 0, -1))
    except Exception:
        return 0.0


def _parse_solar_daily():
    """Newest daily summary line -> (pct, date_str).  This is what the
    Logitech Solar app itself shows, so it is the authoritative value."""
    try:
        text = _read_tail(SOLAR_DAILY, 1 << 20)
    except Exception:
        return None, ""
    for line in reversed(text.strip().splitlines()):
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 2:
            continue
        try:
            v = int(parts[1])
        except ValueError:
            continue
        if 0 <= v <= 100:
            return v, parts[0]
    return None, ""


def _parse_solar_detailed():
    """Newest detailed row that carries a real battery reading -> (pct, ts).

    The battery column is -1 most of the time (link loss), so walk back to
    the last row that actually reported 0..100 and return its timestamp."""
    try:
        text = _read_tail(SOLAR_DETAILED, 1 << 20)
    except Exception:
        return None, 0.0
    for line in reversed(text.strip().splitlines()):
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 6:
            continue
        try:
            v = int(parts[3])
        except ValueError:
            continue
        if 0 <= v <= 100:
            return v, _parse_log_time(parts[1], parts[2])
    return None, 0.0


def collect_keyboard(records, cache):
    res = {"id": "keyboard", "name": "罗技 K750", "pct": None,
           "status": "missing", "detail": "", "source": "logi-solar"}
    path = SOLAR_DETAILED
    if not os.path.exists(path):
        cands = glob.glob(SOLAR_GLOB)
        if not cands:
            c = _cache_get(cache, "keyboard")
            if c:
                res.update(pct=c["pct"], status="offline",
                           detail="Solar 服务日志不可用")
            return res
        path = max(cands, key=os.path.getmtime)
    now = time.time()

    # 1) The detailed log is the live source: while the keyboard is linked it
    #    appends a row every ~90s, and the battery column is a real 0..100.
    #    (The -1 rows are link losses, not a dead column -- skip them.)
    pct = None
    src = ""
    pct_det, ts_det = _parse_solar_detailed()
    if pct_det is not None and 0 <= now - ts_det <= 1800:
        pct, src = pct_det, "detailed"

    # 2) Otherwise fall back to the daily summary -- the number the Logitech
    #    Solar app itself shows.  It is written at 00:01 for the *previous*
    #    day, so on its own it can be almost 24h old.
    if pct is None:
        pct_daily, _date_daily = _parse_solar_daily()
        if pct_daily is not None:
            pct, src = pct_daily, "daily"

    if pct is not None:
        # Liveness is judged by the detailed log, which is what stops being
        # written when the keyboard sleeps -- the daily file is only touched
        # once a day, so its mtime says nothing about the keyboard.
        age = now - os.path.getmtime(path)
        # K750 是太阳能键盘：休眠时 Solar 服务不写日志属正常现象，
        # 电量又几乎不掉，所以 30 分钟内算在线，6 小时内算休眠，再久才算过期。
        if src == "daily":
            # the value is yesterday's summary even though the service is up
            if age < 1800:
                status, detail = "ok", "太阳能 · 在线（日汇总）"
            elif age < 21600:
                status, detail = "asleep", "太阳能 · 休眠（日汇总）"
            else:
                status, detail = "stale", "太阳能 · 日汇总 %s" % _ago(now - age)
        elif age < 1800:
            status, detail = "ok", "太阳能 · 在线"
        elif age < 21600:
            status, detail = "asleep", "太阳能 · 休眠（日志 %s）" % _ago(now - age)
        else:
            status, detail = "stale", "太阳能 · 日志 %s" % _ago(now - age)
        res.update(pct=pct, status=status, detail=detail)
        _cache_put(cache, "keyboard", pct, res["detail"])
        return res
    c = _cache_get(cache, "keyboard")
    if c:
        res.update(pct=c["pct"], status="stale", detail="Solar 日志无数据")
    else:
        res.update(status="offline", detail="Solar 日志无数据")
    return res


# ---------------------------------------------------------------------------
# 4) Gamepad (BIGBIG WON / 墨将 烈风) - XInput + standard HID battery
# ---------------------------------------------------------------------------

class XINPUT_BATTERY_INFORMATION(ctypes.Structure):
    _fields_ = [("BatteryType", ctypes.c_ubyte), ("BatteryLevel", ctypes.c_ubyte)]


class XINPUT_STATE(ctypes.Structure):
    _fields_ = [("dwPacketNumber", ctypes.c_ulong),
                ("Gamepad", ctypes.c_ubyte * 16)]


_XINPUT = None


def _xinput():
    global _XINPUT
    if _XINPUT is not None:
        return _XINPUT
    for name in ("xinput1_4.dll", "xinput1_3.dll", "xinput9_1_0.dll"):
        try:
            lib = ctypes.WinDLL(name)
            break
        except OSError:
            continue
    else:
        _XINPUT = False
        return False
    lib.XInputGetState.argtypes = [ctypes.c_uint, ctypes.POINTER(XINPUT_STATE)]
    lib.XInputGetState.restype = ctypes.c_uint
    lib.XInputGetBatteryInformation.argtypes = [
        ctypes.c_uint, ctypes.c_ubyte, ctypes.POINTER(XINPUT_BATTERY_INFORMATION)]
    lib.XInputGetBatteryInformation.restype = ctypes.c_uint
    _XINPUT = lib
    return lib


def _xinput_scan():
    lib = _xinput()
    if not lib:
        return None
    for idx in range(4):
        st = XINPUT_STATE()
        if lib.XInputGetState(idx, ctypes.byref(st)) != 0:
            continue
        info = XINPUT_BATTERY_INFORMATION()
        lib.XInputGetBatteryInformation(idx, 0, ctypes.byref(info))
        if info.BatteryType == 0:  # disconnected
            continue
        lvl = {0: 0, 1: 25, 2: 60, 3: 100}.get(info.BatteryLevel, None)
        if info.BatteryType == 1:
            # Many 2.4G dongles (BIGBIG WON included) report BATTERY_TYPE_WIRED
            # even when the pad is wireless, so never claim "wired" here.
            return {"pct": lvl, "status": "ok",
                    "detail": "USB 连接 · 电量档位 %d/3" % info.BatteryLevel}
        if lvl is None:
            continue
        return {"pct": lvl, "status": "ok",
                "detail": "XInput · 电量档位 %d/3" % info.BatteryLevel}
    return None


# --- BIGBIG WON vendor config interface -----------------------------------
# Interface 2: usage page 0xFF7A / usage 0x01, 64-byte reports, no report id.
# Frame: A5 len cmd payload... sum   (len = total length, sum = 8-bit sum)
#   04 GetDevicePowerInfo -> payload [battery%, status]
#   FA GetWirelessFlag    -> payload [01] cable / [00] dongle
BBW_VID = 0x413D
BBW_PID_LINKED = 0x2104   # dongle with a controller linked, or the cable
BBW_PID_IDLE = 0x2106     # dongle idle: controller off / on the cable
BBW_USAGE_PAGE, BBW_USAGE = 0xFF7A, 0x0001


def _bbw_frame(cmd, payload=b""):
    body = bytes([0xA5, 4 + len(payload), cmd]) + bytes(payload)
    return body + bytes([sum(body) & 0xFF])


def _bbw_query(dev, cmd, olen=65, tries=6):
    frame = _bbw_frame(cmd)
    buf = bytes([0x00]) + frame + bytes(olen - 1 - len(frame))
    if not dev.write_output(buf):
        return None
    for _ in range(tries):
        data = dev.read_input(olen, 300)
        if not data:
            return None
        if len(data) < 4 or data[1] != 0xA5 or data[3] != cmd:
            continue
        total = data[2]
        body = data[1:1 + total]
        if len(body) < 4 or (sum(body[:-1]) & 0xFF) != body[-1]:
            continue
        return body[3:-1]
    return None


def _bbw_scan(records):
    """Read real battery % and cable/dongle flag over the vendor interface.

    Returns None when the controller is off.  When the dongle is present but
    idle (PID 0x2106, controller powered down or on the cable) it returns a
    marker so the caller can say so precisely instead of "not connected"."""
    target = None
    idle = False
    for r in records:
        if (r["vid"] != BBW_VID or r["usage_page"] != BBW_USAGE_PAGE
                or r["usage"] != BBW_USAGE or r["output_len"] < 65):
            continue
        if r["pid"] == BBW_PID_LINKED:
            target = r
            break
        if r["pid"] == BBW_PID_IDLE:
            idle = True
    if target is None:
        return {"idle": True} if idle else None
    try:
        with lib_hid.HidDevice(target["path"], write=True) as dev:
            for _ in range(2):
                dev.read_input(65, 40)
            flag = _bbw_query(dev, 0xFA)
            power = _bbw_query(dev, 0x04)
    except Exception:
        return None
    if not power:
        return {"idle": True} if idle else None
    pct = int(power[0])
    if not 0 <= pct <= 100:
        return None
    status_byte = power[1] if len(power) > 1 else 0
    wireless = None
    if flag:
        wireless = (flag[0] == 0x00)
    if wireless is True:
        mode = "2.4G 无线"
    elif wireless is False:
        mode = "USB 有线"
    else:
        mode = "已连接"
    status = "charging" if status_byte == 1 else "ok"
    return {"pct": pct, "status": status, "detail": mode, "wireless": wireless}


def collect_gamepad(records, cache):
    res = {"id": "gamepad", "name": "墨将 烈风", "pct": None,
           "status": "missing", "detail": "", "source": "xinput"}
    b = _bbw_scan(records)
    if b and b.get("idle"):
        # Dongle alive, controller off. Never show the old value as live.
        c = _cache_get(cache, "gamepad")
        if c:
            res.update(pct=c["pct"], status="offline", source="bbw",
                       detail="手柄已关机（上次 %s）" % _ago(c["ts"]))
        else:
            res.update(status="offline", source="bbw", detail="手柄已关机")
        return res
    if b:
        res.update(pct=b["pct"], status=b["status"], detail=b["detail"],
                   source="bbw")
        _cache_put(cache, "gamepad", b["pct"], b["detail"])
        return res
    x = _xinput_scan()
    if x:
        res.update(pct=x["pct"], status=x["status"], detail=x["detail"])
        if x["pct"] is not None:
            _cache_put(cache, "gamepad", x["pct"], x["detail"])
        return res
    c = _cache_get(cache, "gamepad")
    if c:
        res.update(pct=c["pct"], status="offline",
                   detail="手柄未连接（上次 %s）" % _ago(c["ts"]))
    else:
        res.update(status="missing", detail="手柄未连接")
    return res


# ---------------------------------------------------------------------------
# orchestrator
# ---------------------------------------------------------------------------

COLLECTORS = {
    "mouse": collect_mouse,
    "headset": collect_headset,
    "keyboard": collect_keyboard,
    "gamepad": collect_gamepad,
}

NAMES = {
    "mouse": "狼蛛 V3 SE",
    "headset": "iKF 影刺 Pro",
    "keyboard": "罗技 K750",
    "gamepad": "墨将 烈风",
}


def collect_all(enabled=None):
    cache = _load_cache()
    try:
        records = lib_hid.enumerate_hid()
    except Exception:
        records = []
    out = []
    for key, fn in COLLECTORS.items():
        if enabled is not None and not enabled.get(key, True):
            continue
        try:
            r = fn(records, cache)
        except Exception as e:
            r = {"id": key, "name": NAMES[key], "pct": None, "status": "error",
                 "detail": str(e)[:80], "source": ""}
        out.append(r)
    return out
