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
import threading
from datetime import datetime

import lib_hid

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

STATE_DIR = os.environ.get("PERIPHBATTERY_HOME") or os.path.join(
    os.environ.get("LOCALAPPDATA", r"C:\Temp"), "PeriphBattery")
LOG_PATH = os.path.join(STATE_DIR, "error.log")
LOG_MAX_BYTES = 256 * 1024


def _ensure_state_dir():
    os.makedirs(STATE_DIR, exist_ok=True)
    return STATE_DIR


def log_error(scope, exc):
    """Append one line to the error log, keeping the file small.

    Errors used to be swallowed silently, which is why a broken save looked
    like success.  The log is capped so a repeating failure cannot fill the
    disk."""
    try:
        _ensure_state_dir()
        try:
            if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > LOG_MAX_BYTES:
                with open(LOG_PATH, "w", encoding="utf-8") as f:
                    f.write("(log truncated)\n")
        except Exception:
            pass
        line = "%s  %s: %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), scope, exc)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line[:2000])
    except Exception:
        pass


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
        return True
    except Exception as e:
        log_error("cache-save", e)
        return False


class _CacheLock:
    """Exclusive inter-process lock around the read-merge-write cycle.

    Several processes touch last_good.json (main app, verify script, settings
    window).  Without a lock two of them interleave their writes into the same
    temp file and the JSON ends up truncated/duplicated."""

    def __init__(self):
        self.path = os.path.join(_ensure_state_dir(), "last_good.lock")
        self.f = None
        self.acquired = False

    def __enter__(self):
        try:
            import msvcrt
            self.f = open(self.path, "a+b")
            self.f.seek(0)
            msvcrt.locking(self.f.fileno(), msvcrt.LK_LOCK, 1)
            self.acquired = True
        except Exception as e:
            self.f = None
            self.acquired = False
            log_error("cache-lock", e)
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


def _cache_put(cache, key, pct, detail="", ts=None):
    """Merge one reading into the shared cache.

    The *collection* timestamp decides the winner -- for the entry being
    written too, not just for the other devices.  A late write of an old log
    row therefore cannot overwrite a newer direct reading.  If the
    inter-process lock cannot be taken the write is skipped (and logged)
    instead of racing another process into a corrupt file."""
    try:
        pct = int(pct)
    except (TypeError, ValueError):
        return False
    ts = time.time() if ts is None else ts
    try:
        ts = float(ts)
    except (TypeError, ValueError):
        ts = time.time()
    entry = {"pct": pct, "ts": ts, "detail": detail}
    lock = _CacheLock()
    with lock:
        if not lock.acquired:
            log_error("cache-lock", "lock not acquired, write skipped")
            return False
        disk = _load_cache()
        merged = {k: v for k, v in disk.items() if isinstance(v, dict)}
        for k, v in cache.items():
            if isinstance(v, dict) and v.get("ts", 0) > merged.get(k, {}).get("ts", 0):
                merged[k] = v
        cur = merged.get(key)
        if cur is None or ts >= cur.get("ts", 0):
            merged[key] = entry
        if not _save_cache(merged):
            return False
        cache.clear()
        cache.update(merged)
        return True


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

K750_VID = 0x046D
K750_PID = 0xC52B
K750_PUSH_SUB = 0x09      # HID++ 2.0 feature index of SOLAR DASHBOARD (0x4301)
K750_LUX_INTERVAL = 90    # ask for a light measurement this often (seconds)
K750_RETRY_WRITE = 12     # retry a failed measurement command sooner than 90s
K750_SILENCE_LIMIT = 20   # seconds without a report before the handle is reopened
READ_HID = True           # tests turn this off to stay off real hardware

_k750_lock = threading.Lock()
_k750_last = {"pct": None, "state": "", "lux": None, "lux_ts": 0.0, "ts": 0.0}
_k750_dev = 0x02          # device index, learned from the reports themselves
_k750_thread = None
_k750_stop = threading.Event()
_k750_button_cb = None    # called when the Check-Light key is pressed


def set_solar_button_callback(fn):
    """Register a callback fired whenever the keyboard's Check-Light key is
    pressed (HID++ solar event 0x20).  It runs on the watcher thread, so it
    must be quick and thread-safe -- hand off to the UI through a queue."""
    global _k750_button_cb
    _k750_button_cb = fn


def get_k750_snapshot():
    """Current battery / lux / state as last reported by the keyboard."""
    with _k750_lock:
        return {"pct": _k750_last["pct"], "lux": _k750_last["lux"],
                "state": _k750_last["state"], "ts": _k750_last["ts"],
                "lux_ts": _k750_last["lux_ts"]}


def start_keyboard_watcher():
    """Start the K750 watcher early, so the Check-Light key works even before
    the first battery collection has run."""
    global _k750_thread
    if not READ_HID:
        return
    with _k750_lock:
        if _k750_thread is not None and _k750_thread.is_alive():
            return
        _k750_stop.clear()
        _k750_thread = threading.Thread(target=_k750_watch_loop, daemon=True,
                                        name="k750-watcher")
        _k750_thread.start()


def stop_keyboard_watcher(timeout=2.0):
    """Ask the watcher to stop and give it a bounded amount of time to do so."""
    _k750_stop.set()
    t = _k750_thread
    if t is not None and t.is_alive():
        t.join(timeout)


class _K750Watcher:
    """Owns the keyboard handles and the light-measurement schedule.

    ``next_lux`` deliberately lives here, outside the handle scope: after a
    silent spell the receiver is reopened, and re-asking for a measurement on
    every reconnect used to multiply the USB traffic (~5s instead of 90s).
    Silence (no reports), read failures and a device that cannot even be
    enumerated are now handled separately."""

    def __init__(self, stop=None, clock=time.time, enumerate_fn=None,
                 device_factory=None):
        self.stop = stop or _k750_stop
        self.clock = clock
        self.enumerate_fn = enumerate_fn or lib_hid.enumerate_hid
        self.device_factory = device_factory or (
            lambda path, write=True: lib_hid.HidDevice(path, write=write))
        self.next_lux = 0.0
        self.measure_writes = 0
        self.measure_failures = 0
        self.enum_calls = 0
        self.opens = 0
        self.sleep = 0.2

    def _wait(self, seconds):
        return self.stop.wait(seconds)

    def run(self):
        global _k750_dev
        while not self.stop.is_set():
            try:
                self.enum_calls += 1
                records = self.enumerate_fn()
                shorts = _pick(records, K750_VID, K750_PID,
                               usage_page=0xFF00, usage=0x0001, min_in=7)
                longs = _pick(records, K750_VID, K750_PID,
                              usage_page=0xFF00, usage=0x0002, min_in=20)
                if not shorts or not longs:
                    if self._wait(5):
                        return
                    continue
                sw, lr = shorts[0], longs[0]
                with self.device_factory(sw["path"], write=True) as dev_w, \
                        self.device_factory(lr["path"], write=False) as dev_r:
                    self.opens += 1
                    idle = self.clock()
                    while not self.stop.is_set():
                        now = self.clock()
                        if now >= self.next_lux:
                            if self._measure(dev_w, sw):
                                self.next_lux = now + K750_LUX_INTERVAL
                            else:
                                self.next_lux = now + K750_RETRY_WRITE
                        data = dev_r.read_input(lr["input_len"], 300)
                        if data:
                            idle = self.clock()
                            self._handle_report(data)
                        elif self.clock() - idle > K750_SILENCE_LIMIT:
                            break       # handle went stale (receiver re-plugged?)
            except Exception as e:
                log_error("k750-watch", e)
                if self._wait(2):
                    return

    def _measure(self, dev_w, sw):
        """Ask for one light measurement (SetLightMeasure, period 1s)."""
        try:
            cmd = bytes([0x10, _k750_dev, K750_PUSH_SUB, 0x03, 0x01, 0x01, 0x00])
            buf = cmd + b"\x00" * (max(0, sw["output_len"] - len(cmd)))
            self.measure_writes += 1
            if dev_w.write_output(buf):
                return True
            self.measure_failures += 1
            return False
        except Exception as e:
            log_error("k750-measure", e)
            self.measure_failures += 1
            return False

    def _handle_report(self, data):
        global _k750_dev
        if len(data) < 10 or data[0] != 0x11 or data[2] != K750_PUSH_SUB:
            return
        _k750_dev = data[1]
        event, pct = data[3], data[4]
        now_ts = self.clock()
        state = data[9:].split(b"\x00", 1)[0].decode("ascii", "ignore")
        with _k750_lock:
            # Every solar event carries the battery level; only the
            # measurement reply carries lux.  The command's echo (event 0x03)
            # must be skipped: its byte 4 is max_num_of_reports, not a level.
            if event in (0x00, 0x10, 0x20) and 0 <= pct <= 100:
                _k750_last.update(pct=pct, state=state, ts=now_ts)
            if event == 0x10:
                _k750_last.update(lux=(data[5] << 8) | data[6], lux_ts=now_ts)
        if event == 0x20:
            # Check-Light pressed: the event carries the battery but lux=0,
            # so measure right away and let the UI pop up immediately.
            self.next_lux = 0.0
            cb = _k750_button_cb
            if cb:
                try:
                    cb()
                except Exception as e:
                    log_error("k750-button", e)


def _k750_watch_loop():
    """Thread entry point: keep the handles open, collect the keyboard's
    reports and ask for a light measurement every ``K750_LUX_INTERVAL``.

    A fresh handle only sees reports sent after it was opened, and the K750
    pushes one roughly every 90s, so reopening per poll would miss most of
    them.  A daemon thread holding the handles catches them all."""
    _K750Watcher(_k750_stop).run()


def _read_k750_push():
    """(battery, state, lux) from the keyboard's own reports, or None.

    Some receivers reject the 0xB5 discovery command the Logitech Solar
    service relies on, so the service never sees the keyboard.  The keyboard
    still sends HID++ 2.0 SOLAR DASHBOARD events (id 0x11, feature 0x09):
        0x00  periodic battery   byte 4 = %, byte 9.. = b"GOOD"
        0x10  light measurement  bytes 5-6 = lux, bytes 7-8 = battery ADC
        0x20  Check-Light key    byte 4 = %, byte 9.. = b"GOOD"
    Lux is only filled in after SetLightMeasure, which the watcher sends.
    """
    start_keyboard_watcher()
    with _k750_lock:
        pct, state, ts = _k750_last["pct"], _k750_last["state"], _k750_last["ts"]
        lux, lux_ts = _k750_last["lux"], _k750_last["lux_ts"]
    if pct is None or time.time() - ts > 300:
        return None
    if lux is not None and time.time() - lux_ts > 180:
        lux = None
    return pct, state, lux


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


def _parse_log_date(date_s):
    """'2026/12/9' -> epoch seconds at local midnight (0.0 when unparseable)."""
    try:
        y, mo, da = [int(x) for x in date_s.split("/")]
        return time.mktime((y, mo, da, 0, 0, 0, 0, 0, -1))
    except Exception:
        return 0.0


def _parse_solar_daily():
    """Newest daily summary line -> (pct, date_str, ts).  This is what the
    Logitech Solar app itself shows, so it is the authoritative value.

    The row only carries a date, so ``ts`` is that day's midnight: it must
    never be mistaken for a "just read" timestamp."""
    try:
        text = _read_tail(SOLAR_DAILY, 1 << 20)
    except Exception:
        return None, "", 0.0
    for line in reversed(text.strip().splitlines()):
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 2:
            continue
        try:
            v = int(parts[1])
        except ValueError:
            continue
        if 0 <= v <= 100:
            return v, parts[0], _parse_log_date(parts[0])
    return None, "", 0.0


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
    now = time.time()

    # 1) Talk to the keyboard directly.  The Logitech Solar service used to
    #    own the receiver, but this machine has it disabled (this receiver
    #    rejects the 0xB5 discovery command the service needs anyway), so we
    #    are the only reader and get both battery and light level.
    if READ_HID:
        push = _read_k750_push()
        if push:
            pct, state, lux = push
            detail = "太阳能 · 直读"
            if lux is not None:
                detail += " · %d lux" % lux
            if state and state.upper() != "GOOD":
                detail += "（%s）" % state
            res.update(pct=pct, status="ok", detail=detail)
            _cache_put(cache, "keyboard", pct, res["detail"])
            return res

    # 2) No direct reading (watcher still warming up): fall back to the logs
    #    the Solar service left behind, if it was ever enabled here.
    pct_det, ts_det = _parse_solar_detailed()
    if pct_det is not None and 0 <= now - ts_det <= 600:
        res.update(pct=pct_det, status="ok", detail="太阳能 · 在线")
        _cache_put(cache, "keyboard", pct_det, res["detail"], ts=ts_det)
        return res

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

    # 1) The detailed log is the live source: while the keyboard is linked it
    #    appends a row every ~90s, and the battery column is a real 0..100.
    #    (The -1 rows are link losses, not a dead column -- skip them.)
    pct = None
    src = ""
    pct_ts = 0.0
    pct_det, ts_det = _parse_solar_detailed()
    if pct_det is not None and 0 <= now - ts_det <= 1800:
        pct, src, pct_ts = pct_det, "detailed", ts_det

    # 2) Otherwise fall back to the daily summary -- the number the Logitech
    #    Solar app itself shows.  It is written at 00:01 for the *previous*
    #    day, so on its own it can be almost 24h old.
    if pct is None:
        pct_daily, _date_daily, ts_daily = _parse_solar_daily()
        if pct_daily is not None:
            pct, src, pct_ts = pct_daily, "daily", ts_daily

    if pct is not None:
        # Liveness is judged by the detailed log, which is what stops being
        # written when the keyboard sleeps -- the daily file is only touched
        # once a day, so its mtime says nothing about the keyboard.
        age = now - os.path.getmtime(path)
        # K750 是太阳能键盘：休眠时 Solar 服务不写日志属正常现象，
        # 电量又几乎不掉，所以 30 分钟内算在线，6 小时内算休眠，再久才算过期。
        # 过期很久的日汇总若写着 0%，是旧日志的空值，别当成"没电"显示。
        stale_zero = src == "daily" and pct == 0 and age > 21600
        if not stale_zero:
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
            # Cache the log row's own time, not "now": re-reading the same old
            # row must not keep refreshing the cache timestamp (or overwrite a
            # newer direct reading).
            _cache_put(cache, "keyboard", pct, res["detail"],
                       ts=pct_ts or None)
            return res
    c = _cache_get(cache, "keyboard")
    if c:
        res.update(pct=c["pct"], status="stale",
                   detail="按 Check-Light 刷新（上次 %s）" % _ago(c["ts"]))
    else:
        res.update(status="offline", detail="按 Check-Light 键读取电量")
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
    """First XInput slot that reports a battery.

    XInput does not expose which physical controller a slot belongs to, so
    the result is only an approximate reading of *some* pad.  Callers must
    not treat it as the target device's own measurement."""
    lib = _xinput()
    if not lib:
        return None
    for idx in range(4):
        st = XINPUT_STATE()
        if lib.XInputGetState(idx, ctypes.byref(st)) != 0:
            continue
        info = XINPUT_BATTERY_INFORMATION()
        if lib.XInputGetBatteryInformation(idx, 0, ctypes.byref(info)) != 0:
            continue
        if info.BatteryType == 0:  # disconnected
            continue
        if info.BatteryLevel > 3:  # the API only defines 0..3
            continue
        lvl = {0: 0, 1: 25, 2: 60, 3: 100}[info.BatteryLevel]
        if info.BatteryType == 1:
            # Many 2.4G dongles (BIGBIG WON included) report
            # BATTERY_TYPE_WIRED even when the pad is wireless, so never claim
            # "wired" here.
            return {"pct": lvl, "status": "ok", "approximate": True,
                    "detail": "USB 连接 · 电量档位 %d/3（近似值）" % info.BatteryLevel}
        return {"pct": lvl, "status": "ok", "approximate": True,
                "detail": "XInput 通用来源 · 电量档位 %d/3（近似值）"
                          % info.BatteryLevel}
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
        # The XInput slot cannot be tied to "our" controller, so a generic
        # reading is shown as an approximation and never written to the
        # device's cache -- another pad's level must not become this one's.
        if x.get("approximate"):
            res["detail"] = (x["detail"] + " · 未确认设备").strip()
            return res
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
