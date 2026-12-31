# Copied from simantic-dev/sim-fixtures peers/i2c/bmi270.py (branch crosspoint-board-peers); edit there first.
# Bosch BMI270 6-axis IMU (7-bit 0x68, SDO low; 0x69 with SDO high) as a scripted I2C peer.
# Source: Bosch Sensortec BMI270 datasheet BST-BMI270-DS000-07 (section numbers below).
#   Register map 5.2: CHIP_ID 0x00 = 0x24 (5.2.1), STATUS 0x03 reset 0x10 with drdy_acc bit 7 / drdy_gyr bit 6 /
#   cmd_rdy bit 4 (5.2.3, p.76), DATA_8..DATA_19 0x0C..0x17 acc x,y,z then gyr x,y,z, each LSB first (5.2.9-5.2.20),
#   SENSORTIME_0..2 0x18..0x1A, 39.0625 us per LSB (section 4.x "Sensor time"), INTERNAL_STATUS 0x21
#   message[3:0] (5.2.33, p.86), ACC_CONF 0x40 reset 0xA8 with acc_odr[3:0] (5.2.41, p.100-101),
#   INIT_CTRL 0x59, INIT_DATA 0x5E, PWR_CONF 0x7C reset 0x03, PWR_CTRL 0x7D, CMD 0x7E.
#   Initialisation sequence (section 4.x "Performing initialization sequence"): PWR_CONF=0, INIT_CTRL=0, burst the
#   8 kB config file to INIT_DATA, INIT_CTRL=1, then INTERNAL_STATUS.message = 1 within 20 ms.
# Registers read auto-increment; INIT_DATA is a data port and does not increment on write.
# Registers are shadowed for a burst read in the datasheet; here a read sees one consistent snapshot per on_read.
#
# Stimulus (module globals, or `config:` JSON in the overlay): ACC and GYR are the raw int16 (x, y, z) at sample 0 and
# ACC_STEP / GYR_STEP the per-sample increment, so a test predicts sample n as base + n * step (wraps as int16).
# A sample period is 1/ODR from ACC_CONF.acc_odr; GYR uses the same period.
#
# MODELED SIMPLIFICATION: the config file is not interpreted: INIT_CTRL=1 after exactly 8192 or 352 bytes of INIT_DATA gives
# init_ok after INIT_DELAY_US (1 ms, the datasheet only bounds it at 20 ms); any other length gives init_err (2).
# Not modelled: FIFO, interrupts and pins, features (step counter etc.), offsets, self-test, AUX interface, power
# modes (data is served whatever PWR_CTRL says, but drdy only counts while PWR_CTRL acc_en/gyr_en are set),
# filters and noise, temperature (reads 0), I2C watchdog.
ACC = globals().get("ACC", (0, 0, 0))
GYR = globals().get("GYR", (0, 0, 0))
ACC_STEP = globals().get("ACC_STEP", (0, 0, 0))
GYR_STEP = globals().get("GYR_STEP", (0, 0, 0))
INIT_DELAY_US = 1000
# 8192: the base config file. 352: the 328-byte maximum-FIFO config file that Zephyr's bosch,bmi270 driver uploads
# (drivers/sensor/bosch/bmi270/bmi270_config_file.h), which its 32-byte write loop pads to 11 chunks; that driver initialises
# real parts, so a peer that refuses it is wrong. Found by running the unmodified driver on this peer.
CONFIG_BYTES = (8192, 352)
ODR_HZ = {1: 25 / 32, 2: 25 / 16, 3: 25 / 8, 4: 25 / 4, 5: 25 / 2, 6: 25, 7: 50, 8: 100, 9: 200, 10: 400, 11: 800, 12: 1600}

CHIP_ID, STATUS, DATA, SENSORTIME, INTERNAL_STATUS = 0x00, 0x03, 0x0C, 0x18, 0x21
ACC_CONF, INIT_CTRL, INIT_DATA, PWR_CTRL, CMD = 0x40, 0x59, 0x5E, 0x7D, 0x7E


def s16(v):
    return ((int(v) + 0x8000) & 0xFFFF) - 0x8000


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        cfg = getattr(ctx, "config", None) or {}
        self.acc, self.gyr = cfg.get("acc", ACC), cfg.get("gyr", GYR)
        self.acc_step, self.gyr_step = cfg.get("acc_step", ACC_STEP), cfg.get("gyr_step", GYR_STEP)
        self._reset()

    def _reset(self):
        self.regs = bytearray(0x80)
        self.regs[ACC_CONF] = 0xA8
        self.regs[0x42] = 0xA9   # GYR_CONF reset
        self.regs[0x7C] = 0x03   # PWR_CONF
        self.ptr = 0
        self.init_bytes = 0
        self.init_ok_at = None
        self.read_n = 0          # sample index at the last data read: drdy clears until the next period

    def _period_us(self):
        return round(1e6 / ODR_HZ.get(self.regs[ACC_CONF] & 0xF, 100))

    def _n(self):
        return self.ctx.now_us // self._period_us()

    def _drdy(self):
        en = self.regs[PWR_CTRL]
        return self._n() > self.read_n, en

    def _vals(self, n):
        return [s16(b + n * s) for b, s in zip(list(self.acc) + list(self.gyr), list(self.acc_step) + list(self.gyr_step))]

    def _reg(self, a, snap):
        if a == CHIP_ID:
            return 0x24
        if a == STATUS:
            new, en = self._drdy()
            return 0x10 | (0x80 if new and en & 4 else 0) | (0x40 if new and en & 2 else 0)
        if DATA <= a < DATA + 12:
            return snap[a - DATA]
        if SENSORTIME <= a < SENSORTIME + 3:
            return (int(self.ctx.now_us * 16 // 625) >> (8 * (a - SENSORTIME))) & 0xFF
        if a == INTERNAL_STATUS:
            if self.init_ok_at == -1:
                return 2
            return 1 if self.init_ok_at is not None and self.ctx.now_us >= self.init_ok_at else 0
        return self.regs[a & 0x7F]

    def on_write(self, data):
        if not data:
            return
        self.ptr = data[0] & 0x7F
        for b in data[1:]:
            if self.ptr == INIT_DATA:
                self.init_bytes += 1
            elif self.ptr == INIT_CTRL:
                self.regs[INIT_CTRL] = b
                if b == 1:
                    self.init_ok_at = self.ctx.now_us + INIT_DELAY_US if self.init_bytes in CONFIG_BYTES else -1
                else:
                    self.init_bytes = 0
                    self.init_ok_at = None
            elif self.ptr == CMD:
                if b == 0xB6:    # soft reset (CMD 0xB6)
                    self._reset()
            elif self.ptr not in (CHIP_ID, STATUS) and not DATA <= self.ptr < INTERNAL_STATUS:
                self.regs[self.ptr] = b
            if self.ptr != INIT_DATA:
                self.ptr = (self.ptr + 1) & 0x7F

    def on_read(self, count):
        n = self._n()
        snap = bytearray()
        for v in self._vals(n):
            snap += (v & 0xFFFF).to_bytes(2, "little")
        out = bytearray()
        for _ in range(count):
            out.append(self._reg(self.ptr, snap))
            if self.ptr in (DATA + 1, DATA + 7):   # acc_x MSB / gyr_x MSB read clears drdy (STATUS, 5.2.3)
                self.read_n = n
            self.ptr = (self.ptr + 1) & 0x7F
        return bytes(out)
