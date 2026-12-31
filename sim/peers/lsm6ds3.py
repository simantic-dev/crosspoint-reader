# Copied from simantic-dev/sim-fixtures peers/i2c/lsm6ds3.py (branch crosspoint-board-peers); edit there first.
# ST LSM6DS3TR-C 6-axis IMU (I2C 0x6A with SA0 low, 0x6B with SA0 high), as a scripted I2C peer.
# Source: ST LSM6DS3TR-C datasheet DS12164 Rev 4 (2017), section 8 register map and section 9 register descriptions:
#   0x0F WHO_AM_I = 0x6A; 0x10 CTRL1_XL (ODR_XL 7:4, FS_XL 3:2 = 2/16/4/8 g); 0x11 CTRL2_G (ODR_G 7:4, FS_G 3:2 =
#   250/500/1000/2000 dps, FS_125 1); 0x12 CTRL3_C (BOOT 7, BDU 6, IF_INC 2, SW_RESET 0; reset 0x04); 0x1E STATUS_REG
#   (TDA 2, GDA 1, XLDA 0); 0x20/0x21 OUT_TEMP (256 LSB/degC, 0 = 25 degC); 0x22..0x27 gyro X..Z; 0x28..0x2D accel X..Z,
#   all little-endian. ODR code n (1..10) = 12.5 * 2^(n-1) Hz; 0 = power-down (outputs keep their last value).
#   Sensitivity table 3: 0.061/0.122/0.244/0.488 mg/LSB, 4.375/8.75/17.5/35/70 mdps/LSB. Gyro turn-on 70 ms (table 3).
#   The register address auto-increments while IF_INC = 1; SW_RESET returns the user registers to reset values.
#
# Stimulus (`config:` JSON or control-port properties): "accel_g": [0, 0, 1], "gyro_dps": [0, 0, 0], "temp_c": 25,
#   "gyro_turn_on_ms": 70.
#
# MODELED SIMPLIFICATION: no noise, filters, FIFO, embedded functions (pedometer, tilt, tap), INT1/INT2 pins, sensor
# hub, self-test or offsets; accel data is valid one ODR period after it is enabled.
WHO, CTRL1_XL, CTRL2_G, CTRL3_C, STATUS, OUT_TEMP, OUTX_G, OUTX_XL = 0x0F, 0x10, 0x11, 0x12, 0x1E, 0x20, 0x22, 0x28
XL_MG = {0: 0.061, 1: 0.488, 2: 0.122, 3: 0.244}
G_MDPS = {0: 8.75, 1: 17.5, 2: 35.0, 3: 70.0}
IF_INC, SW_RESET = 0x04, 0x01
RO = {WHO} | set(range(0x1A, 0x54))


def s16(v):
    return max(-32768, min(32767, round(v)))


def odr_hz(code):
    return 12.5 * 2 ** (code - 1) if 1 <= code <= 10 else 0


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        cfg = getattr(ctx, "config", None) or {}
        self.accel = list(cfg.get("accel_g", [0, 0, 1]))
        self.gyro = list(cfg.get("gyro_dps", [0, 0, 0]))
        self.temp_c = float(cfg.get("temp_c", 25))
        self.g_on_us = int(cfg.get("gyro_turn_on_ms", 70) * 1000)
        self._reset()

    def _reset(self):
        self.regs = bytearray(0x80)
        self.regs[WHO], self.regs[CTRL3_C] = 0x6A, 0x04
        self.ptr = 0
        self.out = bytearray(14)          # OUT_TEMP, gyro, accel
        self.xl_since = self.g_since = None
        self.seen_xl = self.seen_g = -1

    def _n(self, since, hz):
        return int((self.ctx.now_us - since) * hz // 1e6) if since is not None and hz else -1

    def _snapshot(self):
        xl_hz, g_hz = odr_hz(self.regs[CTRL1_XL] >> 4), odr_hz(self.regs[CTRL2_G] >> 4)
        n_xl = self._n(self.xl_since, xl_hz)
        g_ready = self.g_since is not None and self.ctx.now_us >= self.g_since + self.g_on_us
        n_g = self._n(self.g_since + self.g_on_us, g_hz) if g_ready else -1
        if n_xl >= 1:
            mg = XL_MG[(self.regs[CTRL1_XL] >> 2) & 3]
            for i, v in enumerate(self.accel):
                self.out[8 + 2 * i:10 + 2 * i] = s16(v * 1000 / mg).to_bytes(2, "little", signed=True)
        if n_g >= 0:
            g = self.regs[CTRL2_G]
            mdps = 4.375 if g & 0x02 else G_MDPS[(g >> 2) & 3]
            for i, v in enumerate(self.gyro):
                self.out[2 + 2 * i:4 + 2 * i] = s16(v * 1000 / mdps).to_bytes(2, "little", signed=True)
        if n_xl >= 1 or n_g >= 0:
            self.out[0:2] = s16((self.temp_c - 25) * 256).to_bytes(2, "little", signed=True)
        return n_xl, n_g

    def set_property(self, name, value):
        if name == "accel_g":
            self.accel = list(value)
        elif name == "gyro_dps":
            self.gyro = list(value)
        elif name == "temp_c":
            self.temp_c = float(value)
        else:
            raise KeyError(name)

    def on_write(self, data):
        if not data:
            return
        self.ptr = data[0] & 0x7F
        for b in data[1:]:
            a = self.ptr
            if a == CTRL3_C and b & SW_RESET:
                self._reset()
                return
            if a not in RO:
                old = self.regs[a]
                self.regs[a] = b
                now = self.ctx.now_us
                if a == CTRL1_XL and (old ^ b) & 0xF0:
                    self.xl_since = now if b >> 4 else None   # new rate: first sample one period later
                if a == CTRL2_G and (old >> 4 == 0) != (b >> 4 == 0):
                    self.g_since = now if b >> 4 else None
            if self.regs[CTRL3_C] & IF_INC:
                self.ptr = (self.ptr + 1) & 0x7F

    def on_read(self, count):
        n_xl, n_g = self._snapshot()
        out = bytearray()
        for _ in range(count):
            a = self.ptr
            if a == STATUS:
                v = (1 if n_xl >= 1 and n_xl > self.seen_xl else 0) | (2 if n_g >= 0 and n_g > self.seen_g else 0)
                out.append(v | (4 if v else 0))
            elif OUT_TEMP <= a < OUT_TEMP + 14:
                out.append(self.out[a - OUT_TEMP])
                if a >= OUTX_XL:
                    self.seen_xl = n_xl
                elif a >= OUTX_G:
                    self.seen_g = n_g
            else:
                out.append(self.regs[a])
            if self.regs[CTRL3_C] & IF_INC:
                self.ptr = (self.ptr + 1) & 0x7F
        return bytes(out)
