# Copied from simantic-dev/sim-fixtures peers/i2c/axp2101.py (branch crosspoint-board-peers); edit there first.
# X-Powers AXP2101 single-cell PMIC with fuel gauge (I2C 0x34), as a scripted I2C peer.
# Source: X-Powers AXP2101 datasheet (register list chapter; the public V1.4 excerpt carries no register tables, so the
#   map follows the full datasheet as XPowersLib and the Waveshare ESP32-S3-ePaper-3.97 demo use it):
#   0x00 PMU status 1 (VBUS good 5, BATFET on 4, battery present 3), 0x01 PMU status 2 (battery current direction 6:5 =
#   00 standby / 01 charge / 10 discharge, system power on 4, charging status 2:0 = 000 tri-charge, 001 pre-charge,
#   010 CC, 011 CV, 100 done, 101 not charging), 0x03 chip ID = 0x4A, 0x10 common config (bit 0 = soft power-off),
#   0x30 ADC channel enable (bit 0 = VBAT), 0x34/0x35 VBAT (13-bit mV, H5L8), 0x38/0x39 VBUS, 0x3A/0x3B VSYS,
#   0x90 LDO on/off control 0 (bit 2 = ALDO3), 0x92..0x95 ALDO1..4 voltage ((mV - 500) / 100 in 4:0),
#   0xA2 fuel gauge control (bit 0 = gauge enable), 0xA4 battery percentage. The pointer auto-increments.
#   VBAT reads 0 while its ADC channel is off; the percentage reads 0xFF while the gauge is off or settling.
#
# Stimulus (`config:` JSON or control-port properties): "battery_mv": 3900, "soc": 70, "vbus": true (USB present),
#   "battery": true (cell present), "charging": true, "vbus_mv": 5000, "vsys_mv": 3900, "gauge_settle_ms": 0.
#
# MODELED SIMPLIFICATION: rails are register state only (enabling ALDO3 logs it, nothing is powered); every register
# not listed above is a plain register file reset to 0 (the one OTP-dependent reset value used here, 0x90 = 0x00 with
# ALDO3 off, is what the Waveshare board needs the firmware to turn on). Soft power-off logs and then NACKs. No IRQs,
# no charger regulation loop, no TS pin, no button (PWRKEY) events.
STATUS1, STATUS2, CHIP_ID, COMMON, ADC_EN, VBAT, VBUS, VSYS = 0x00, 0x01, 0x03, 0x10, 0x30, 0x34, 0x38, 0x3A
LDO_ON0, GAUGE_CTRL, BAT_PCT = 0x90, 0xA2, 0xA4


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        cfg = getattr(ctx, "config", None) or {}
        self.bat_mv = int(cfg.get("battery_mv", 3900))
        self.soc = int(cfg.get("soc", 70))
        self.vbus = bool(cfg.get("vbus", True))
        self.battery = bool(cfg.get("battery", True))
        self.charging = bool(cfg.get("charging", True))
        self.vbus_mv = int(cfg.get("vbus_mv", 5000))
        self.vsys_mv = int(cfg.get("vsys_mv", 3900))
        self.settle_us = int(cfg.get("gauge_settle_ms", 0) * 1000)
        self.regs = bytearray(256)
        self.regs[CHIP_ID] = 0x4A
        self.gauge_since = None
        self.off = False
        self.ptr = 0

    def on_address(self, addr, is_read):
        return not self.off

    def _status2(self):
        if not self.battery:
            return 0x10 | 0x05
        if self.vbus and self.charging:
            stat, cur = (0x04, 0) if self.soc >= 100 else (0x02, 1)
        else:
            stat, cur = 0x05, 0 if self.vbus else 2
        return cur << 5 | 0x10 | stat

    def _reg(self, a):
        adc = self.regs[ADC_EN]
        if a == STATUS1:
            return (0x20 if self.vbus else 0) | (0x18 if self.battery else 0)
        if a == STATUS2:
            return self._status2()
        if a in (VBAT, VBAT + 1):
            mv = self.bat_mv if adc & 1 and self.battery else 0
            return (mv >> 8) & 0x1F if a == VBAT else mv & 0xFF
        if a in (VBUS, VBUS + 1):
            mv = self.vbus_mv if adc & 0x04 and self.vbus else 0
            return (mv >> 8) & 0x3F if a == VBUS else mv & 0xFF
        if a in (VSYS, VSYS + 1):
            mv = self.vsys_mv if adc & 0x08 else 0
            return (mv >> 8) & 0x3F if a == VSYS else mv & 0xFF
        if a == BAT_PCT:
            ready = self.gauge_since is not None and self.ctx.now_us >= self.gauge_since + self.settle_us
            return max(0, min(100, self.soc)) if ready and self.battery else 0xFF
        return self.regs[a]

    def set_property(self, name, value):
        attr = {"battery_mv": "bat_mv", "soc": "soc", "vbus": "vbus", "battery": "battery", "charging": "charging"}
        if name not in attr:
            raise KeyError(name)
        setattr(self, attr[name], type(getattr(self, attr[name]))(value))

    def on_write(self, data):
        if not data:
            return
        self.ptr = data[0]
        for b in data[1:]:
            a = self.ptr
            if a not in (STATUS1, STATUS2, CHIP_ID, BAT_PCT) and not VBAT <= a <= 0x3D:
                old = self.regs[a]
                self.regs[a] = b
                if a == GAUGE_CTRL:
                    self.gauge_since = (self.gauge_since if old & 1 else self.ctx.now_us) if b & 1 else None
                elif a == LDO_ON0 and (old ^ b) & 0x04:
                    self.ctx.info(f"AXP2101: ALDO3 {'on' if b & 4 else 'off'} ({500 + 100 * (self.regs[0x94] & 0x1F)} mV)")
                elif a == COMMON and b & 1:
                    self.ctx.info("AXP2101: soft power-off")
                    self.off = True
            self.ptr = (self.ptr + 1) & 0xFF

    def on_read(self, count):
        out = bytes(self._reg((self.ptr + i) & 0xFF) for i in range(count))
        self.ptr = (self.ptr + count) & 0xFF
        return out
