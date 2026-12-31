# Copied from simantic-dev/sim-fixtures peers/i2c/rx8130.py (branch crosspoint-board-peers); edit there first.
# Epson RX8130CE real-time clock (I2C 0x32), as a scripted I2C peer.
# Source: Epson RX8130CE Application Manual ETM50E-xx, register table and sections "Wake-up timer", "Flag register",
#   "Control register": 0x10 SEC, 0x11 MIN, 0x12 HOUR, 0x13 WEEK (one-hot, bit 0 = Sunday), 0x14 DAY, 0x15 MONTH,
#   0x16 YEAR; 0x17..0x19 alarm; 0x1A/0x1B timer counter 0/1 (reads return the preset value); 0x1C Extension
#   (FSEL 7:6, USEL 5, TE 4, WADA 3, TSEL 2:0: 0 = 4096 Hz, 1 = 64 Hz, 2 = 1 Hz, 3 = 1/60 Hz, 4 = 1/3600 Hz);
#   0x1D Flag (VBLF 7, UF 5, TF 4, AF 3, RSF 2, VLF 1, VBFF 0; written 0 clears, 1 leaves); 0x1E Control0 (TEST 7,
#   STOP 6, UIE 5, TIE 4, AIE 3, TSTP 2, TBKON 1, TBKE 0); 0x1F Control1; 0x20..0x23 user RAM.
#   VLF is set at power-on of the clock (time unreliable) until the host clears it. STOP freezes the clock; releasing
#   it restarts the second from zero. The wake-up timer counts down from the preset at the TSEL rate while TE = 1 and
#   TSTP = 0, then sets TF, drives /IRQ low if TIE = 1 and reloads.
#
# Stimulus (`config:` JSON): "time": ISO string (default "2026-12-20T10:30:00"), "vlf": true for a clock that lost
#   power (default false), "irq": true when /IRQ is wired (line 0, open drain, active low; default false: Paper Mono
#   routes it to the PM1 GPIO0, not to the MCU).
# Control port: property "time" (ISO string).
#
# MODELED SIMPLIFICATION: alarm and update interrupts, FOUT, the backup-battery switch (VBLF/VBFF/RSF stay 0) and the
# test mode are stored only. /IRQ releases when the host clears TF.
import datetime

TIME, COUNTER, EXT, FLAG, CTRL0 = 0x10, 0x1A, 0x1C, 0x1D, 0x1E
VLF, TF, STOP, TE, TIE, TSTP = 0x02, 0x10, 0x40, 0x10, 0x10, 0x04
TSEL_US = {0: 1e6 / 4096, 1: 1e6 / 64, 2: 1e6, 3: 60e6, 4: 3600e6}


def bcd(v):
    return (v // 10) << 4 | v % 10


def unbcd(v):
    return (v >> 4) * 10 + (v & 0x0F)


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        cfg = getattr(ctx, "config", None) or {}
        self.regs = bytearray(256)
        self.regs[FLAG] = VLF if cfg.get("vlf", False) else 0
        self.irq = bool(cfg.get("irq", False))
        self.ptr = 0
        self.frozen_s = 0.0
        self._set_clock(datetime.datetime.fromisoformat(cfg.get("time", "2026-12-20T10:30:00")))
        self.timer_armed = False
        if self.irq:
            ctx.gpio(0).release()

    def _set_clock(self, dt, weekday=None):
        self.base, self.base_us, self.frozen_s = dt, self.ctx.now_us, 0.0
        self.wd = (dt.isoweekday() % 7) if weekday is None else weekday

    def _elapsed(self):
        if self.regs[CTRL0] & STOP:
            return self.frozen_s
        return self.frozen_s + (self.ctx.now_us - self.base_us) / 1e6

    def _time_regs(self):
        t = self.base + datetime.timedelta(seconds=int(self._elapsed()))
        wd = (self.wd + (t.date() - self.base.date()).days) % 7
        return [bcd(t.second), bcd(t.minute), bcd(t.hour), 1 << wd, bcd(t.day), bcd(t.month), bcd(t.year % 100)]

    def _load_time(self, raw):
        sec, minute, hour, week, day, month, year = raw
        try:
            dt = datetime.datetime(2000 + unbcd(year), unbcd(month & 0x1F), unbcd(day & 0x3F), unbcd(hour & 0x3F),
                                   unbcd(minute & 0x7F), unbcd(sec & 0x7F))
        except ValueError:
            self.ctx.warning(f"RX8130: invalid time written {bytes(raw).hex()}, ignored")
            return
        wd = next((i for i in range(7) if week & (1 << i)), 0)
        self._set_clock(dt, wd)

    # --- wake-up timer ---
    def _rearm(self):
        run = (self.regs[EXT] & TE) and not (self.regs[CTRL0] & TSTP)
        count = self.regs[COUNTER] | self.regs[COUNTER + 1] << 8
        period = TSEL_US.get(self.regs[EXT] & 0x07)
        if run and count and period:
            self.ctx.schedule_oneshot(max(1, round(period * count)))
            self.timer_armed = True
        elif self.timer_armed:
            self.ctx.cancel_timer()
            self.timer_armed = False

    def on_timer(self):
        self.regs[FLAG] |= TF
        if self.irq and self.regs[CTRL0] & TIE:
            self.ctx.gpio(0).set(False)
        self.timer_armed = False
        self._rearm()   # auto reload

    def set_property(self, name, value):
        if name != "time":
            raise KeyError(name)
        self._set_clock(datetime.datetime.fromisoformat(value))

    def on_write(self, data):
        if not data:
            return
        self.ptr = data[0]
        shadow = self._time_regs()
        touched = timer = False
        for b in data[1:]:
            a = self.ptr
            if TIME <= a < TIME + 7:
                shadow[a - TIME] = b
                touched = True
            elif a == FLAG:
                self.regs[a] &= b | ~0xBF & 0xFF   # every flag but bit 6 is write-0-to-clear
                if self.irq and not self.regs[a] & TF:
                    self.ctx.gpio(0).release()
            elif a == CTRL0:
                if (self.regs[a] ^ b) & STOP:
                    if b & STOP:
                        self.frozen_s = self._elapsed()
                    else:
                        self.base_us = self.ctx.now_us
                self.regs[a] = b
                timer = True
            else:
                self.regs[a] = b
                timer |= a in (COUNTER, COUNTER + 1, EXT)
            self.ptr = (self.ptr + 1) & 0xFF
        if touched:
            stopped = self.regs[CTRL0] & STOP
            self._load_time(shadow)
            if stopped:
                self.frozen_s = 0.0
        if timer:
            self._rearm()

    def on_read(self, count):
        t = self._time_regs()
        out = bytearray()
        for _ in range(count):
            a = self.ptr
            out.append(t[a - TIME] if TIME <= a < TIME + 7 else self.regs[a])
            self.ptr = (self.ptr + 1) & 0xFF
        return bytes(out)
