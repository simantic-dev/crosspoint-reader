# Copied from simantic-dev/sim-fixtures peers/i2c/qmi8658.py (branch crosspoint-board-peers); edit there first.
# QST QMI8658A 6-axis IMU (I2C 0x6A with SA0 high, 0x6B with SA0 low), as a scripted I2C peer.
# Source: QST QMI8658A datasheet Rev A (2022), section 5 register map and sections 6-7:
#   0x00 WHO_AM_I = 0x05, 0x01 REVISION_ID = 0x7C, 0x02 CTRL1 (SIM 7, ADDR_AI 6, BE 5, SensorDisable 0; reset 0x20),
#   0x03 CTRL2 (aST 7, aFS 6:4 = 2/4/8/16 g, aODR 3:0), 0x04 CTRL3 (gST 7, gFS 6:4 = 16..2048 dps, gODR 3:0), 0x06 CTRL5,
#   0x08 CTRL7 (aEN 0, gEN 1), 0x09 CTRL8, 0x0A CTRL9, 0x2E STATUS0 (aDA 0, gDA 1), 0x30..0x32 TIMESTAMP (sample count),
#   0x33/0x34 TEMP (256 LSB/degC), 0x35..0x3A AX..AZ, 0x3B..0x40 GX..GZ, 0x60 RESET (0xB0 = soft reset).
#   The register address auto-increments only while CTRL1.ADDR_AI = 1. CTRL1.BE = 1 serves 16-bit data big-endian.
#   ODR (6DOF, gyro clock): code n = 7174.4 / 2^n Hz; accel-only: 3 = 1000 Hz ... 8 = 31.25 Hz.
#   Accel turn-on 3 ms, gyro turn-on 60 ms (datasheet table 3, typical).
#
# Stimulus (`config:` JSON or control-port properties): "accel_g": [0, 0, 1], "gyro_dps": [0, 0, 0], "temp_c": 25,
#   "accel_startup_ms": 3, "gyro_startup_ms": 60.
#
# MODELED SIMPLIFICATION: no noise, filters, self-test, FIFO, motion engine, CTRL9 host commands, INT1/INT2 pins, or
# AttitudeEngine; data registers hold their last sample while a sensor is off (zero after reset).
ACC_FS_LSB = {0: 16384, 1: 8192, 2: 4096, 3: 2048}
WHO, REV, CTRL1, CTRL2, CTRL3, CTRL7, STATUS0, TS, TEMP, AX, GX, RESET = (0x00, 0x01, 0x02, 0x03, 0x04, 0x08, 0x2E,
                                                                         0x30, 0x33, 0x35, 0x3B, 0x60)
AI, BE, SENSOR_DISABLE = 0x40, 0x20, 0x01
RO = {WHO, REV} | set(range(0x2D, 0x41))


def s16(v):
    return max(-32768, min(32767, round(v)))


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        cfg = getattr(ctx, "config", None) or {}
        self.accel = list(cfg.get("accel_g", [0, 0, 1]))
        self.gyro = list(cfg.get("gyro_dps", [0, 0, 0]))
        self.temp_c = float(cfg.get("temp_c", 25))
        self.acc_on_us = int(cfg.get("accel_startup_ms", 3) * 1000)
        self.gyr_on_us = int(cfg.get("gyro_startup_ms", 60) * 1000)
        self._reset()

    def _reset(self):
        self.regs = bytearray(0x80)
        self.regs[WHO], self.regs[REV], self.regs[CTRL1] = 0x05, 0x7C, 0x20
        self.ptr = 0
        self.data = bytearray(14)        # TEMP + AX..GZ, little-endian, last sample
        self.acc_since = self.gyr_since = None
        self.seen = 0                    # sample index at the last data read (STATUS0 clears)

    def _period_us(self):
        a_en, g_en = self.regs[CTRL7] & 1, self.regs[CTRL7] & 2
        if g_en:
            return 1e6 / (7174.4 / 2 ** (self.regs[CTRL3] & 0x0F))
        code = self.regs[CTRL2] & 0x0F
        if a_en and 3 <= code <= 8:
            return 1e6 / (1000 / 2 ** (code - 3))
        return 1e6 / (7174.4 / 2 ** min(code, 8))

    def _running(self):
        return not self.regs[CTRL1] & SENSOR_DISABLE

    def _sample_n(self):
        return int(self.ctx.now_us // self._period_us())

    def _update(self):
        now = self.ctx.now_us
        acc_ok = self.acc_since is not None and now - self.acc_since >= self.acc_on_us and self._running()
        gyr_ok = self.gyr_since is not None and now - self.gyr_since >= self.gyr_on_us and self._running()
        if acc_ok or gyr_ok:
            self.data[0:2] = s16(self.temp_c * 256).to_bytes(2, "little", signed=True)
        if acc_ok:
            lsb = ACC_FS_LSB[(self.regs[CTRL2] >> 4) & 3]
            for i, g in enumerate(self.accel):
                self.data[2 + 2 * i:4 + 2 * i] = s16(g * lsb).to_bytes(2, "little", signed=True)
        if gyr_ok:
            lsb = 2048 / 2 ** ((self.regs[CTRL3] >> 4) & 7)
            for i, d in enumerate(self.gyro):
                self.data[8 + 2 * i:10 + 2 * i] = s16(d * lsb).to_bytes(2, "little", signed=True)
        return acc_ok, gyr_ok

    def set_property(self, name, value):
        if name == "accel_g":
            self.accel = list(value)
        elif name == "gyro_dps":
            self.gyro = list(value)
        elif name == "temp_c":
            self.temp_c = float(value)
        else:
            raise KeyError(name)

    def _ctrl_changed(self):
        now = self.ctx.now_us
        on = self._running()
        en = self.regs[CTRL7]
        self.acc_since = (self.acc_since if self.acc_since is not None else now) if on and en & 1 else None
        self.gyr_since = (self.gyr_since if self.gyr_since is not None else now) if on and en & 2 else None

    def on_write(self, data):
        if not data:
            return
        self.ptr = data[0] & 0x7F
        for b in data[1:]:
            if self.ptr == RESET:
                if b == 0xB0:
                    self._reset()
                    return
            elif self.ptr not in RO:
                self.regs[self.ptr] = b
                if self.ptr in (CTRL1, CTRL7):
                    self._ctrl_changed()
            if self.regs[CTRL1] & AI:
                self.ptr = (self.ptr + 1) & 0x7F

    def _reg(self, a, acc_ok, gyr_ok, n):
        if a == STATUS0:
            new = n > self.seen
            return (1 if new and acc_ok else 0) | (2 if new and gyr_ok else 0)
        if TS <= a < TS + 3:
            return (n >> (8 * (a - TS))) & 0xFF
        if TEMP <= a < TEMP + 14:
            i = a - TEMP
            if self.regs[CTRL1] & BE:
                i ^= 1
            return self.data[i]
        return self.regs[a]

    def on_read(self, count):
        acc_ok, gyr_ok = self._update()
        n = self._sample_n()
        out = bytearray()
        for _ in range(count):
            out.append(self._reg(self.ptr, acc_ok, gyr_ok, n))
            if AX <= self.ptr < GX + 6:
                self.seen = n
            if self.regs[CTRL1] & AI:
                self.ptr = (self.ptr + 1) & 0x7F
        return bytes(out)
