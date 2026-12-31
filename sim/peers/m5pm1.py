# Copied from simantic-dev/sim-fixtures peers/i2c/m5pm1.py (branch crosspoint-board-peers); edit there first.
# M5Stack M5PM1 power-management controller (PY32L020 MCU firmware acting as an I2C slave at 0x6E), as a scripted peer.
# Source: the official register map in m5stack/M5PM1 src/M5PM1.h (the vendor publishes no separate datasheet; this
#   header is the "official M5PM1 datasheet" the freeink-sdk M5Pm1.h cites): 0x00 DEVICE_ID, 0x01 DEVICE_MODEL,
#   0x02 HW_REV, 0x03 SW_REV, 0x04 PWR_SRC, 0x05 WAKE_SRC (write 0 clears), 0x06 PWR_CFG (LED_EN 4, BOOST_EN 3, LDO_EN 2,
#   DCDC_EN 1, CHG_EN 0; cleared on reset), 0x07 HOLD_CFG, 0x08 BATT_LVP, 0x09 I2C_CFG (SPD 4, SLP_TO 3:0), 0x0A WDT_CNT
#   (s, 0 = off), 0x0B WDT_KEY (0xA5 feeds), 0x0C SYS_CMD (key 0xA in 7:4; 1 off, 2 reboot, 3 download), 0x10..0x19 GPIO
#   (MODE, OUT, IN, DRV, PUPD0/1, FUNC0/1, WAKE_EN, WAKE_CFG), 0x20..0x27 VREF/VBAT/VIN/5VINOUT (mV, 16-bit LE),
#   0x28..0x2A ADC, 0x30..0x35 PWM, 0x38..0x3D timer, 0x40..0x45 IRQ status/mask (write 0 clears status), 0x48
#   BTN_STATUS (BTN_FLAG 7 clears on read, BTN_STATE 0), 0x49/0x4A BTN_CFG, 0x50 NEO_CFG, 0x60..0x9F NeoPixel data,
#   0xA0..0xBF RTC RAM. The pointer auto-increments.
#   PWR_SRC: the header calls [2:0] an enum (0 5VIN, 1 5VINOUT, 2 BAT) but the Paper Mono reports a bitmap
#   (0x05 = BAT | 5VIN on USB, freeink-sdk BatteryMonitor.cpp); the bitmap is served (bit 0 5VIN, bit 1 5VINOUT, bit 2 BAT).
#
# Stimulus (`config:` JSON or control-port properties): "battery_mv": 3950, "vin_mv": 5000 (0 = no USB),
#   "vinout_mv": 0, "vref_mv": 3300, "device_id": 0x50, "sw_rev": 0x41 (the ID values are placeholders: the header names the
#   registers, not their contents; CrossPoint does not check them), "wake_src": 0x04 (power-button wake),
#   "gpio_in": 0x1F (levels on the five GPIO pads configured as inputs).
#   Control-port property "button": {"for_ms": 200} presses the power button (BTN_STATE while held, BTN_FLAG latched).
#
# MODELED SIMPLIFICATION: rails, GPIO pins, PWM, ADC, NeoPixel engine and timer are register state only; the watchdog
# and SYS_CMD log instead of resetting or powering off the board; I2C idle sleep (SLP_TO) is not modelled, nor the
# stale reply the PY32 firmware gives when a read follows its pointer write within ~500 us (freeink-sdk M5Pm1.h): the
# Arduino core sends pointer and read as one write-read, so the size of that window on the wire is unknown.
PWR_SRC, WAKE_SRC, PWR_CFG, WDT_CNT, WDT_KEY, SYS_CMD = 0x04, 0x05, 0x06, 0x0A, 0x0B, 0x0C
GPIO_IN, RAILS, BTN_STATUS, IRQ_STATUS = 0x12, 0x20, 0x48, (0x40, 0x41, 0x42)
RO = {0x00, 0x01, 0x02, 0x03, PWR_SRC, GPIO_IN, BTN_STATUS} | set(range(0x20, 0x2A))


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        cfg = getattr(ctx, "config", None) or {}
        self.bat_mv = int(cfg.get("battery_mv", 3950))
        self.vin_mv = int(cfg.get("vin_mv", 5000))
        self.vinout_mv = int(cfg.get("vinout_mv", 0))
        self.vref_mv = int(cfg.get("vref_mv", 3300))
        self.regs = bytearray(256)
        self.regs[0x00], self.regs[0x01] = int(cfg.get("device_id", 0x50)), int(cfg.get("device_model", 0x01))
        self.regs[0x02], self.regs[0x03] = int(cfg.get("hw_rev", 0x01)), int(cfg.get("sw_rev", 0x41))
        self.regs[WAKE_SRC] = int(cfg.get("wake_src", 0x04))
        self.gpio_in = int(cfg.get("gpio_in", 0x1F))
        self.btn_flag = False
        self.btn_until = 0
        self.ptr = 0

    def _rails(self):
        out = bytearray()
        for mv in (self.vref_mv, self.bat_mv, self.vin_mv, self.vinout_mv):
            out += int(mv).to_bytes(2, "little")
        return out

    def _reg(self, a):
        if a == PWR_SRC:
            return (1 if self.vin_mv > 4000 else 0) | (2 if self.vinout_mv > 4000 else 0) | (4 if self.bat_mv > 0 else 0)
        if RAILS <= a < RAILS + 8:
            return self._rails()[a - RAILS]
        if a == GPIO_IN:   # outputs read back their level, inputs read the "gpio_in" stimulus
            return (self.regs[0x11] & self.regs[0x10] | self.gpio_in & ~self.regs[0x10]) & 0x1F
        if a == BTN_STATUS:
            v = (0x80 if self.btn_flag else 0) | (1 if self.ctx.now_us < self.btn_until else 0)
            self.btn_flag = False
            return v
        return self.regs[a]

    def set_property(self, name, value):
        if name == "button":
            self.btn_until = self.ctx.now_us + int(value.get("for_ms", 200) * 1000)
            self.btn_flag = True
            return
        attr = {"battery_mv": "bat_mv", "vin_mv": "vin_mv", "vinout_mv": "vinout_mv"}.get(name)
        if attr is None:
            raise KeyError(name)
        setattr(self, attr, int(value))

    def on_write(self, data):
        if not data:
            return
        self.ptr = data[0]
        for b in data[1:]:
            a = self.ptr
            if a == SYS_CMD:
                if b >> 4 == 0xA and b & 3:
                    self.ctx.info(f"M5PM1: SYS_CMD {('', 'shutdown', 'reboot', 'download')[b & 3]} (not acted on)")
            elif a == WDT_KEY:
                pass
            elif a == WAKE_SRC or a in IRQ_STATUS:
                self.regs[a] &= b
            elif a not in RO:
                if a == PWR_CFG and (self.regs[a] ^ b) & 0x1F:
                    self.ctx.info(f"M5PM1: PWR_CFG 0x{b:02X}")
                self.regs[a] = b
            self.ptr = (self.ptr + 1) & 0xFF

    def on_read(self, count):
        out = bytes(self._reg((self.ptr + i) & 0xFF) for i in range(count))
        self.ptr = (self.ptr + count) & 0xFF
        return out
