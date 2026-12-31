# Copied from simantic-dev/sim-fixtures peers/i2c/pcf85063.py (branch crosspoint-board-peers); edit there first.
# NXP PCF85063A real-time clock (I2C 0x51), as a scripted I2C peer.
# Source: NXP PCF85063A datasheet Rev. 7 (2018), section 7 "Functional description" and table 6 register overview:
#   0x00 Control_1 (EXT_TEST 7, STOP 5, SR via 0x58, CIE 2, 12_24 1, CAP_SEL 0), 0x01 Control_2, 0x02 Offset, 0x03 RAM_byte,
#   0x04 Seconds (OS bit 7, set at power-on), 0x05 Minutes, 0x06 Hours, 0x07 Days, 0x08 Weekdays, 0x09 Months, 0x0A Years,
#   0x0B..0x0F alarms (AEN_x bit 7 = 1 disabled at reset), 0x10 Timer_value, 0x11 Timer_mode (reset 0x18).
#   The register pointer auto-increments and wraps from 0x11 to 0x00. Time registers are BCD; writing Seconds clears the
#   prescaler (the second starts again) and OS is only cleared by writing it 0. STOP freezes the time counters.
#   Writing 0x58 to Control_1 is a software reset: every register returns to its reset value (OS = 1).
#
# Stimulus (`config:` JSON): "time": "2026-12-20T10:30:00" (the clock at power-on, default that value),
#   "weekday": 0..6 (default: from the date, 0 = Sunday), "os": true if the oscillator stopped since the last set
#   (backup cell lost; default false: the board kept time), "hour_12": false.
# Control port: property "time" (ISO string) sets the clock as if the cell had kept it.
#
# MODELED SIMPLIFICATION: alarms, countdown timer, minute/half-minute interrupts, CLKOUT and the INT pin are stored only
# (no flags, no pin). The Offset register does not trim the rate. 12-hour mode is decoded and served.
import datetime

EPOCH = datetime.datetime(2000, 1, 1)
RESET = {0x00: 0x00, 0x01: 0x00, 0x02: 0x00, 0x03: 0x00, 0x0B: 0x80, 0x0C: 0x80, 0x0D: 0x80, 0x0E: 0x80, 0x0F: 0x80,
         0x10: 0x00, 0x11: 0x18}
LAST = 0x11
SECONDS, YEARS = 0x04, 0x0A
OS, STOP, AMPM_MODE = 0x80, 0x20, 0x02


def bcd(v):
    return (v // 10) << 4 | v % 10


def unbcd(v):
    return (v >> 4) * 10 + (v & 0x0F)


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        cfg = getattr(ctx, "config", None) or {}
        self.cfg = cfg
        self._reset()
        self._set_clock(datetime.datetime.fromisoformat(cfg.get("time", "2026-12-20T10:30:00")), cfg.get("weekday"))
        self.os = bool(cfg.get("os", False))
        if cfg.get("hour_12"):
            self.regs[0x00] |= AMPM_MODE

    def _reset(self):
        self.regs = bytearray(LAST + 1)
        for a, v in RESET.items():
            self.regs[a] = v
        self.ptr = 0
        self.os = True
        self._set_clock(EPOCH, 6)   # 2000-01-01 was a Saturday

    def _set_clock(self, dt, weekday=None):
        self.base = dt
        self.base_us = self.ctx.now_us
        self.frozen_s = 0.0
        self.wd = (dt.isoweekday() % 7) if weekday is None else int(weekday) % 7

    def _elapsed(self):
        if self.regs[0x00] & STOP:
            return self.frozen_s
        return self.frozen_s + (self.ctx.now_us - self.base_us) / 1e6

    def _time_regs(self):
        t = self.base + datetime.timedelta(seconds=int(self._elapsed()))
        wd = (self.wd + (t.date() - self.base.date()).days) % 7
        if self.regs[0x00] & AMPM_MODE:
            h12 = t.hour % 12 or 12
            hours = (0x20 if t.hour >= 12 else 0) | bcd(h12)
        else:
            hours = bcd(t.hour)
        return [(OS if self.os else 0) | bcd(t.second), bcd(t.minute), hours, bcd(t.day), wd, bcd(t.month),
                bcd(t.year % 100)]

    def _load_time(self, raw):
        """Raw Seconds..Years written by the host: restart the clock there."""
        sec, minute, hours, day, wd, month, year = raw
        if self.regs[0x00] & AMPM_MODE:
            h = unbcd(hours & 0x1F) % 12 + (12 if hours & 0x20 else 0)
        else:
            h = unbcd(hours & 0x3F)
        try:
            dt = datetime.datetime(2000 + unbcd(year), unbcd(month & 0x1F), unbcd(day & 0x3F), h, unbcd(minute & 0x7F),
                                   unbcd(sec & 0x7F))
        except ValueError:
            self.ctx.warning(f"PCF85063: invalid time written {bytes(raw).hex()}, ignored")
            return
        self.os = bool(sec & OS)
        stopped = self.regs[0x00] & STOP
        self._set_clock(dt, wd & 7)
        if stopped:
            self.frozen_s = 0.0

    def set_property(self, name, value):
        if name != "time":
            raise KeyError(name)
        self._set_clock(datetime.datetime.fromisoformat(value))
        self.os = False

    def on_write(self, data):
        if not data:
            return
        self.ptr = data[0] % (LAST + 1)
        shadow = self._time_regs()
        touched = False
        for b in data[1:]:
            a = self.ptr
            if a == 0x00:
                if b == 0x58:
                    self._reset()
                    return
                was = self.regs[0x00]
                if (was ^ b) & STOP:
                    if b & STOP:
                        self.frozen_s = self._elapsed()
                    else:
                        self.base_us = self.ctx.now_us
                self.regs[0x00] = b & 0xB7
            elif SECONDS <= a <= YEARS:
                shadow[a - SECONDS] = b
                touched = True
            else:
                self.regs[a] = b
            self.ptr = (self.ptr + 1) % (LAST + 1)
        if touched:
            self._load_time(shadow)

    def on_read(self, count):
        t = self._time_regs()   # latched for the whole burst
        out = bytearray()
        for _ in range(count):
            a = self.ptr
            out.append(t[a - SECONDS] if SECONDS <= a <= YEARS else self.regs[a])
            self.ptr = (self.ptr + 1) % (LAST + 1)
        return bytes(out)
