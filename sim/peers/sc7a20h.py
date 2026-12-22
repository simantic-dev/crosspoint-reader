# Copied from simantic-dev/sim-fixtures peers/i2c/sc7a20h.py (branch crosspoint-board-peers); edit there first.
# Silan SC7A20H 3-axis accelerometer (I2C 0x18 with SA0 low, 0x19 with SA0 high), as a scripted I2C peer.
# Source: Silan SC7A20H datasheet v1.1, sections 11.1 (register map) and 13 (register descriptions):
#   0x0F WHO_AM_I = 0x11, 0x70 VERSION = 0x28, 0x1F CTRL_REG0 (HR bit 0: 12-bit output), 0x20 CTRL_REG1 (ODR 7:4 =
#   off/1/10/25/50/100/200/400 Hz, LPen 3: 8-bit output, Zen/Yen/Xen 2:0; reset 0x07), 0x21..0x25 CTRL_REG2..6,
#   0x23 CTRL_REG4 (BDU 7, BLE 6, FS 5:4 = 2/4/8/16 g), 0x27 STATUS (ZYXOR 7, ZYXDA 3, per-axis DA 2:0),
#   0x28..0x2D OUT_X_L..OUT_Z_H (left-aligned two's complement; 0x4000 = 1 g at +-2 g, 13.13), 0x2E FIFO_CTRL,
#   0x57 I2C/pull-up control (13.30). Bit 7 of the sub-address selects address auto-increment. Start-up 1 ms.
#   A disabled axis reads 0; power-down (ODR 0) keeps the last sample.
#
# Stimulus (`config:` JSON or control-port property): "accel_g": [0, 0, 1], "startup_ms": 1.
#
# MODELED SIMPLIFICATION: no noise, high-pass filter, FIFO, click/free-fall/6D engines or INT1/INT2 pins; CTRL_REG5
# BOOT is ignored; the 0x57 pull-up bits are stored only (pull-ups are board analog).
WHO, CTRL0, CTRL1, CTRL4, STATUS, OUT, VERSION = 0x0F, 0x1F, 0x20, 0x23, 0x27, 0x28, 0x70
ODR_HZ = {1: 1, 2: 10, 3: 25, 4: 50, 5: 100, 6: 200, 7: 400}
RO = {WHO, VERSION, STATUS} | set(range(OUT, OUT + 6))


def s16(v):
    return max(-32768, min(32767, round(v)))


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        cfg = getattr(ctx, "config", None) or {}
        self.accel = list(cfg.get("accel_g", [0, 0, 1]))
        self.startup_us = int(cfg.get("startup_ms", 1) * 1000)
        self.regs = bytearray(0x80)
        self.regs[WHO], self.regs[VERSION], self.regs[CTRL1] = 0x11, 0x28, 0x07
        self.ptr = 0
        self.auto_inc = False
        self.out = bytearray(6)
        self.since = None
        self.seen = -1

    def _n(self):
        hz = ODR_HZ.get(self.regs[CTRL1] >> 4)
        if self.since is None or not hz or self.ctx.now_us < self.since + self.startup_us:
            return -1
        return int((self.ctx.now_us - self.since - self.startup_us) * hz // 1e6)

    def _snapshot(self):
        n = self._n()
        if n < 0:
            return n
        fs = (self.regs[CTRL4] >> 4) & 3
        bits = 12 if self.regs[CTRL0] & 1 else 8 if self.regs[CTRL1] & 0x08 else 10
        mask = (0xFFFF << (16 - bits)) & 0xFFFF
        for i, g in enumerate(self.accel):
            v = s16(g * (16384 >> fs)) & mask if self.regs[CTRL1] & (1 << i) else 0
            lo, hi = v & 0xFF, v >> 8
            self.out[2 * i:2 * i + 2] = bytes((hi, lo) if self.regs[CTRL4] & 0x40 else (lo, hi))
        return n

    def set_property(self, name, value):
        if name != "accel_g":
            raise KeyError(name)
        self.accel = list(value)

    def on_write(self, data):
        if not data:
            return
        self.ptr, self.auto_inc = data[0] & 0x7F, bool(data[0] & 0x80)
        for b in data[1:]:
            a = self.ptr
            if a not in RO:
                old = self.regs[a]
                self.regs[a] = b
                if a == CTRL1 and (old ^ b) & 0xF0:
                    self.since = self.ctx.now_us if b >> 4 else None
            if self.auto_inc:
                self.ptr = (self.ptr + 1) & 0x7F

    def on_read(self, count):
        n = self._snapshot()
        out = bytearray()
        for _ in range(count):
            a = self.ptr
            if a == STATUS:
                new = n >= 0 and n > self.seen
                out.append((0x0F if new else 0) | (0xF0 if new and n > self.seen + 1 and self.seen >= 0 else 0))
            elif OUT <= a < OUT + 6:
                out.append(self.out[a - OUT])
                self.seen = max(self.seen, n)
            else:
                out.append(self.regs[a])
            if self.auto_inc:
                self.ptr = (self.ptr + 1) & 0x7F
        return bytes(out)
