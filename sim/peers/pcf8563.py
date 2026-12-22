# Copied from simantic-dev/sim-fixtures peers/i2c/pcf8563.py (branch crosspoint-x4pro-peers); edit there first.
# NXP PCF8563 real-time clock (and the register-compatible BM8563) at 0x51, as a scripted I2C peer.
# Source: PCF8563 datasheet Rev. 11 (2015-10-26): register overview (Table 4), reset values (Table 27),
# Control_status_1/2, VL_seconds..Years (BCD, century bit C in Century_months), alarm registers (AE bit 7),
# CLKOUT_control, Timer_control/Timer, and the I2C interface (address auto-increments, 0Fh wraps to 00h).
# A read of the time registers latches them for the transfer, so a burst is coherent.
#
# The clock runs from virtual time: seconds advance from the configured start while STOP (Control_status_1
# bit 5) is clear. A write to any time register sets the counters (and the VL bit with bit 7 of seconds).
#
# config (JSON):
#   "start": "2026-12-20T09:30:00"   time at virtual 0 (UTC as the firmware stores it)
#   "vl": false   the voltage-low flag at power-on; true models a lost backup supply: VL reads 1 and the
#                 time is not to be trusted until firmware writes the seconds register (which clears VL)
#   "absent": false   true NACKs every transfer (part not fitted)
#
# MODELED SIMPLIFICATION: alarm, timer and their INT output, the AF/TF flags and CLKOUT are stored only
# (no interrupts, no countdown). Not modelled: the TEST1/TESTC modes, 12/24 h (the part is 24 h only).
import calendar
import time as _time

RESET = {0x00: 0x08, 0x01: 0x00, 0x09: 0x80, 0x0A: 0x80, 0x0B: 0x80, 0x0C: 0x80, 0x0D: 0x80, 0x0E: 0x03,
         0x0F: 0x00}
STOP = 0x20


def bcd(v):
    return ((v // 10) << 4) | (v % 10)


def unbcd(b):
    return (b >> 4) * 10 + (b & 0x0F)


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        c = getattr(ctx, "config", {}) or {}
        self.absent = bool(c.get("absent", False))
        start = c.get("start", "2026-12-20T09:30:00")
        self.base = calendar.timegm(_time.strptime(start, "%Y-%m-%dT%H:%M:%S"))  # epoch s at base_us
        self.base_us = 0
        self.vl = bool(c.get("vl", False))
        self.regs = bytearray(16)
        for a, v in RESET.items():
            self.regs[a] = v
        self.ptr = 0
        self.first = True
        self.latched = None
        self.stopped_at = None

    def _now(self):
        if self.stopped_at is not None:
            return self.stopped_at
        return self.base + (self.ctx.now_us - self.base_us) // 1_000_000

    def _time_regs(self):
        t = _time.gmtime(self._now())
        century = 0x80 if t.tm_year >= 2100 else 0
        return bytes((bcd(t.tm_sec) | (0x80 if self.vl else 0), bcd(t.tm_min), bcd(t.tm_hour), bcd(t.tm_mday),
                      (t.tm_wday + 1) % 7, bcd(t.tm_mon) | century, bcd(t.tm_year % 100)))

    def _set_time(self, r):
        sec, mn, hr = unbcd(r[0] & 0x7F), unbcd(r[1] & 0x7F), unbcd(r[2] & 0x3F)
        day, mon = unbcd(r[3] & 0x3F), unbcd(r[5] & 0x1F)
        year = (2100 if r[5] & 0x80 else 2000) + unbcd(r[6])
        try:
            epoch = calendar.timegm((year, max(mon, 1), max(day, 1), hr, mn, sec, 0, 0, 0))
        except (ValueError, OverflowError):
            epoch = self._now()
        self.base, self.base_us = epoch, self.ctx.now_us
        if self.stopped_at is not None:
            self.stopped_at = epoch
        self.vl = bool(r[0] & 0x80)

    def on_address(self, addr, is_read):
        if self.absent:
            return False
        self.first = not is_read
        self.latched = self._time_regs() if is_read else None
        return True

    def on_write(self, data):
        data = bytes(data)
        if self.first and data:
            self.ptr, data = data[0] & 0x0F, data[1:]
            self.first = False
        if not data:
            return
        tregs = bytearray(self._time_regs())
        touched = False
        for b in data:
            if 0x02 <= self.ptr <= 0x08:
                tregs[self.ptr - 2] = b
                touched = True
            else:
                if self.ptr == 0x00:
                    if b & STOP and self.stopped_at is None:
                        self.stopped_at = self._now()
                    elif not b & STOP and self.stopped_at is not None:
                        self.base, self.base_us, self.stopped_at = self.stopped_at, self.ctx.now_us, None
                self.regs[self.ptr] = b
            self.ptr = (self.ptr + 1) & 0x0F
        if touched:
            self._set_time(tregs)

    def on_read(self, count):
        t = self.latched or self._time_regs()
        out = bytearray()
        for _ in range(count):
            out.append(t[self.ptr - 2] if 0x02 <= self.ptr <= 0x08 else self.regs[self.ptr])
            self.ptr = (self.ptr + 1) & 0x0F
        return bytes(out)
