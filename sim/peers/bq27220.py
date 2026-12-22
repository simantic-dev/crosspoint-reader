# Copied from simantic-dev/sim-fixtures peers/i2c/bq27220.py (branch crosspoint-board-peers); edit there first.
# TI BQ27220 single-cell CEDV fuel gauge (I2C 0x55), as a scripted I2C peer.
# Source: TI BQ27220 datasheet SLUSD38 and Technical Reference Manual SLUUBD4A (2019): standard commands (2.x, 16-bit
#   little-endian, the command code is the register pointer, auto-incrementing): 0x00 Control, 0x06 Temperature (0.1 K),
#   0x08 Voltage (mV), 0x0A BatteryStatus, 0x0C Current (mA, signed, + = charging), 0x10 RemainingCapacity,
#   0x12 FullChargeCapacity, 0x14 AverageCurrent, 0x16 TimeToEmpty, 0x18 TimeToFull, 0x2A CycleCount, 0x2C StateOfCharge,
#   0x2E StateOfHealth, 0x30 ChargingVoltage, 0x32 ChargingCurrent, 0x3A OperationStatus (SEC 2:1: 3 sealed, 2 unsealed,
#   1 full access; CFGUPDATE bit 10), 0x3C DesignCapacity, 0x3E/0x3F MACSubcmd, 0x40..0x5F MACData, 0x60 MACDataSum,
#   0x61 MACDataLen. Control subcommands (TRM 3.x): 0x0001 DEVICE_NUMBER (0x0220), 0x0002 FW_VERSION, 0x0030 SEAL,
#   0x0041 RESET, 0x0090 ENTER_CFG_UPDATE, 0x0091 EXIT_CFG_UPDATE_REINIT, 0x0092 EXIT_CFG_UPDATE; keys 0x0414 + 0x3672
#   unseal, 0xFFFF + 0xFFFF full access. Data memory (TRM 6.1): write a 16-bit address to MACSubcmd to load the 32-byte
#   block into MACData (MACDataSum = 0xFF - sum(address bytes + data), MACDataLen = 36); writing MACDataSum then
#   MACDataLen commits the block while CFGUPDATE is set and the checksum matches. Design Capacity (0x929F) and the
#   learned Full Charge Capacity (0x929D) are big-endian words, default 3000 mAh.
#
# Stimulus (`config:` JSON or control-port properties): "voltage_mv": 3850, "current_ma": -50, "soc": 60, "temp_c": 25,
#   "full_charge_mah": 3000 (learned FCC), "design_mah": 3000, "sealed": true, "cfg_update_ms": 100 (CONFIG UPDATE entry
#   latency; the TRM says to poll OperationStatus for it).
#
# MODELED SIMPLIFICATION: no gas-gauging algorithm: SOC, voltage, current and temperature are the stimulus; remaining
# capacity = SOC x FCC; TimeToEmpty/Full from the current. Only the two capacity parameters live in data memory (the rest
# of the 0x9000 page reads 0). Authentication, CEDV tables, the BAT_GD/BIN pins and sleep modes are not modelled.
CONTROL, TEMP, VOLT, BATT_STATUS, CURRENT = 0x00, 0x06, 0x08, 0x0A, 0x0C
OP_STATUS, DESIGN_CAP, MAC_SUB, MAC_DATA, MAC_SUM, MAC_LEN = 0x3A, 0x3C, 0x3E, 0x40, 0x60, 0x61
DM_LEARNED_FCC, DM_DESIGN_CAP = 0x929D, 0x929F
CFGUPDATE = 0x0400
SEALED, UNSEALED, FULL = 3, 2, 1


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        cfg = getattr(ctx, "config", None) or {}
        self.mv = int(cfg.get("voltage_mv", 3850))
        self.ma = int(cfg.get("current_ma", -50))
        self.soc = int(cfg.get("soc", 60))
        self.temp_c = float(cfg.get("temp_c", 25))
        self.cfg_update_us = int(cfg.get("cfg_update_ms", 100) * 1000)
        self.dm = bytearray(0x1000)        # 0x9000..0x9FFF
        self._dm_word(DM_LEARNED_FCC, int(cfg.get("full_charge_mah", 3000)))
        self._dm_word(DM_DESIGN_CAP, int(cfg.get("design_mah", 3000)))
        self.sec = SEALED if cfg.get("sealed", True) else UNSEALED
        self.cfg_at = None                 # CFGUPDATE set from this time
        self.key = None                    # first half of a two-word key
        self.ptr = 0
        self.mac = bytearray(36)           # address (2) + 32 data + sum + len
        self.mac_addr = 0

    def _dm_word(self, addr, value=None):
        i = addr - 0x9000
        if value is not None:
            self.dm[i:i + 2] = int(value).to_bytes(2, "big")
        return int.from_bytes(self.dm[i:i + 2], "big")

    def _cfg(self):
        return self.cfg_at is not None and self.ctx.now_us >= self.cfg_at

    def _fcc(self):
        return self._dm_word(DM_LEARNED_FCC)

    def _word(self, a):
        fcc = self._fcc()
        rem = fcc * self.soc // 100
        if a == TEMP:
            return round((self.temp_c + 273.15) * 10)
        if a == VOLT:
            return self.mv
        if a == BATT_STATUS:
            return (0x0001 if self.ma <= 0 else 0) | 0x0008 | (0x0200 if self.soc >= 100 else 0)
        if a in (CURRENT, 0x14):
            return self.ma & 0xFFFF
        if a == 0x10:
            return rem
        if a == 0x12:
            return fcc
        if a == 0x16:
            return min(0xFFFF, rem * 60 // -self.ma) if self.ma < 0 else 0xFFFF
        if a == 0x18:
            return min(0xFFFF, (fcc - rem) * 60 // self.ma) if self.ma > 0 else 0xFFFF
        if a == 0x2C:
            return self.soc
        if a == 0x2E:
            return 100
        if a == OP_STATUS:
            return (self.sec << 1) | (CFGUPDATE if self._cfg() else 0)
        if a == DESIGN_CAP:
            return self._dm_word(DM_DESIGN_CAP)
        return 0

    def _byte(self, a):
        if MAC_SUB <= a <= MAC_LEN:
            return self.mac[a - MAC_SUB]
        w = self._word(a & ~1)
        return (w >> 8) & 0xFF if a & 1 else w & 0xFF

    def _control(self, sub):
        key, self.key = self.key, None
        if sub == 0x0414:
            self.key = sub
        elif sub == 0x3672 and key == 0x0414 and self.sec == SEALED:
            self.sec = UNSEALED
        elif sub == 0xFFFF and key == 0xFFFF and self.sec == UNSEALED:
            self.sec = FULL
        elif sub == 0xFFFF:
            self.key = sub
        elif sub == 0x0030:
            self.sec, self.cfg_at = SEALED, None
        elif sub == 0x0090 and self.sec != SEALED:
            self.cfg_at = self.ctx.now_us + self.cfg_update_us
        elif sub in (0x0091, 0x0092) or sub == 0x0041:
            self.cfg_at = None
        elif sub in (0x0001, 0x0002):
            self._mac_result(sub, (0x0220 if sub == 1 else 0x0102).to_bytes(2, "little"))

    def _mac_result(self, sub, data):
        self.mac = bytearray(36)
        self.mac[0:2] = sub.to_bytes(2, "little")
        self.mac[2:2 + len(data)] = data
        self.mac[34] = (0xFF - sum(self.mac[0:2 + len(data)])) & 0xFF
        self.mac[35] = 4 + len(data)

    def _mac_select(self, addr):
        self.mac_addr = addr
        if 0x9000 <= addr <= 0x9FE0 and self.sec != SEALED:
            i = addr - 0x9000
            self._mac_result(addr, bytes(self.dm[i:i + 32]))
        elif addr in (0x0001, 0x0002):
            self._control(addr)
        else:
            self._mac_result(addr, b"")

    def _mac_commit(self):
        n = self.mac[35] - 4
        if not (self._cfg() and 0x9000 <= self.mac_addr <= 0x9FE0 and 0 < n <= 32):
            return
        if (0xFF - sum(self.mac[0:2 + n])) & 0xFF != self.mac[34]:
            self.ctx.warning(f"BQ27220: MACDataSum mismatch for 0x{self.mac_addr:04X}, block dropped")
            return
        i = self.mac_addr - 0x9000
        self.dm[i:i + n] = self.mac[2:2 + n]

    def set_property(self, name, value):
        attr = {"voltage_mv": "mv", "current_ma": "ma", "soc": "soc", "temp_c": "temp_c"}.get(name)
        if attr is None:
            raise KeyError(name)
        setattr(self, attr, type(getattr(self, attr))(value))

    def on_write(self, data):
        if not data:
            return
        self.ptr = data[0]
        body = data[1:]
        if self.ptr == CONTROL and len(body) >= 2:
            self._control(body[0] | body[1] << 8)
        elif self.ptr == MAC_SUB and len(body) >= 2:
            self._mac_select(body[0] | body[1] << 8)
        elif MAC_DATA <= self.ptr <= MAC_LEN:
            for k, b in enumerate(body):
                a = self.ptr + k
                if a <= MAC_LEN:
                    self.mac[a - MAC_SUB] = b
            if self.ptr + len(body) - 1 >= MAC_LEN:
                self._mac_commit()

    def on_read(self, count):
        out = bytes(self._byte((self.ptr + i) & 0xFF) for i in range(count))
        self.ptr = (self.ptr + count) & 0xFF
        return out
