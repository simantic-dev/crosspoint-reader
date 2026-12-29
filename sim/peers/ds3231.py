# Copied from simantic-dev/sim-fixtures peers/i2c/ds3231.py (branch crosspoint-gap-x3); edit there first.
# Analog Devices (Maxim) DS3231 extremely accurate RTC with TCXO (I2C 0x68), as a scripted I2C peer.
# Source: DS3231 datasheet 19-5170 Rev 10 (2015), figure 1 "Timekeeping Registers" and the Control/Status/Aging/Temperature
#   register descriptions: 0x00..0x06 seconds, minutes, hours (bit 6 = 12-hour mode, bit 5 = PM), day 1..7, date,
#   month (bit 7 century), year; 0x07..0x0D alarms 1/2; 0x0E Control (EOSC 7, BBSQW 6, CONV 5, RS2 4, RS1 3, INTCN 2,
#   A2IE 1, A1IE 0; power-on 0x1C); 0x0F Status (OSF 7, EN32kHz 3, BSY 2, A2F 1, A1F 0; power-on 0x88); 0x10 Aging offset;
#   0x11/0x12 temperature (MSB signed degrees, LSB bits 7:6 = quarter degrees). The pointer wraps from 0x12 to 0x00.
#   Writing seconds resets the countdown chain. OSF and the alarm flags can only be cleared (written 0).
#   Temperature is converted every 64 s and on CONV (BSY for TCONV, 200 ms max).
#
# Stimulus (`config:` JSON): "time": ISO string (default "2026-12-20T10:30:00"), "day": 1..7 (default from the date,
#   Sunday = 1), "osf": true for a clock that stopped (power-on of a part with no backup; default false), "temp_c": 25.0,
#   "tconv_ms": 200 (CONV busy time).
# Control port: properties "time" (ISO string) and "temp_c".
#
# MODELED SIMPLIFICATION: alarms are stored but never match (A1F/A2F stay 0), INT/SQW and 32kHz pins are not driven,
# EOSC is ignored (it only stops the oscillator on VBAT, and the part runs on VCC here), Aging does not trim the rate.
import datetime

LAST = 0x12
CONTROL, STATUS, TEMP_MSB = 0x0E, 0x0F, 0x11
OSF, BSY, CONV = 0x80, 0x04, 0x20


def bcd(v):
    return (v // 10) << 4 | v % 10


def unbcd(v):
    return (v >> 4) * 10 + (v & 0x0F)


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        cfg = getattr(ctx, "config", None) or {}
        self.regs = bytearray(LAST + 1)
        self.regs[CONTROL] = 0x1C
        self.regs[STATUS] = 0x08 | (OSF if cfg.get("osf", False) else 0)
        self.temp_c = float(cfg.get("temp_c", 25.0))
        self.tconv_us = int(cfg.get("tconv_ms", 200) * 1000)
        self.conv_until = 0
        self.ptr = 0
        self.h12 = False
        self._set_clock(datetime.datetime.fromisoformat(cfg.get("time", "2026-12-20T10:30:00")), cfg.get("day"))

    def _set_clock(self, dt, day=None):
        self.base, self.base_us = dt, self.ctx.now_us
        self.day = (dt.isoweekday() % 7 + 1) if day is None else (int(day) - 1) % 7 + 1

    def _time_regs(self):
        t = self.base + datetime.timedelta(seconds=int((self.ctx.now_us - self.base_us) / 1e6))
        day = (self.day - 1 + (t.date() - self.base.date()).days) % 7 + 1
        if self.h12:
            hours = 0x40 | (0x20 if t.hour >= 12 else 0) | bcd(t.hour % 12 or 12)
        else:
            hours = bcd(t.hour)
        century = 0x80 if t.year >= 2100 else 0
        return [bcd(t.second), bcd(t.minute), hours, day, bcd(t.day), century | bcd(t.month), bcd(t.year % 100)]

    def _load_time(self, raw):
        sec, minute, hours, day, date, month, year = raw
        self.h12 = bool(hours & 0x40)
        h = unbcd(hours & 0x1F) % 12 + (12 if hours & 0x20 else 0) if self.h12 else unbcd(hours & 0x3F)
        try:
            dt = datetime.datetime(2000 + (100 if month & 0x80 else 0) + unbcd(year), unbcd(month & 0x1F),
                                   unbcd(date & 0x3F), h, unbcd(minute & 0x7F), unbcd(sec & 0x7F))
        except ValueError:
            self.ctx.warning(f"DS3231: invalid time written {bytes(raw).hex()}, ignored")
            return
        self._set_clock(dt, day & 7 or 7)

    def _temp(self):
        q = round(self.temp_c * 4)
        return [(q >> 2) & 0xFF, (q & 3) << 6]

    def set_property(self, name, value):
        if name == "time":
            self._set_clock(datetime.datetime.fromisoformat(value))
        elif name == "temp_c":
            self.temp_c = float(value)
        else:
            raise KeyError(name)

    def on_write(self, data):
        if not data:
            return
        self.ptr = data[0] % (LAST + 1)
        shadow = self._time_regs()
        touched = False
        for b in data[1:]:
            a = self.ptr
            if a <= 0x06:
                shadow[a] = b
                touched = True
            elif a == CONTROL:
                if b & CONV and self.ctx.now_us >= self.conv_until:
                    self.conv_until = self.ctx.now_us + self.tconv_us
                self.regs[a] = b
            elif a == STATUS:
                keep_flags = self.regs[a] & b & 0x83   # OSF, A2F, A1F: write 0 clears, 1 leaves
                self.regs[a] = keep_flags | (b & 0x08)
            elif a < TEMP_MSB:
                self.regs[a] = b
            self.ptr = (self.ptr + 1) % (LAST + 1)
        if touched:
            self._load_time(shadow)

    def _reg(self, a, t, temp):
        if a <= 0x06:
            return t[a]
        if a >= TEMP_MSB:
            return temp[a - TEMP_MSB]
        busy = self.ctx.now_us < self.conv_until
        if a == CONTROL:
            return self.regs[a] & ~CONV | (CONV if busy else 0)
        if a == STATUS:
            return self.regs[a] | (BSY if busy else 0)
        return self.regs[a]

    def on_read(self, count):
        t, temp = self._time_regs(), self._temp()
        out = bytearray()
        for _ in range(count):
            out.append(self._reg(self.ptr, t, temp))
            self.ptr = (self.ptr + 1) % (LAST + 1)
        return bytes(out)
