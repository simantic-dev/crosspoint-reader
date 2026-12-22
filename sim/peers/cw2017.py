# Copied from simantic-dev/sim-fixtures peers/i2c/cw2017.py (branch crosspoint-x4pro-peers); edit there first.
# CellWise CW2017 single-cell fuel gauge at 0x63, as a scripted I2C peer.
# Source: CW2017 datasheet DS V1.1 (Cellwise 2018-2019): register map (VERSION 0x00 = 0xA0, VCELL 0x02-0x03
# 14 bit x 312.5 uV, SOC 0x04-0x05 in 1/256 %, TEMP 0x06 = (T + 40) * 2, CONFIG 0x08 = 0xF0, INT_CONF 0x0A,
# SOC_ALERT 0x0B with UPDATE_FLAG bit 7, TEMP_MAX/MIN 0x0C/0x0D, VOLT_ID 0x0E-0x0F), "Power State":
# the part powers up asleep (CONFIG SLEEP + RESTART bits set); writing 0x30 then 0x00 to CONFIG restarts
# it, after which it reloads the battery profile and starts calculating; first VCELL within 10 ms.
# Register-at-a-time: a write's first byte is the address, the address auto-increments.
#
# Running state: the datasheet gives VERSION's reset value (0xA0) only. CellWise's driver and the Xteink
# X4 Pro OEM firmware read VERSION 0x0D / 0x0F once the calculation engine runs; this model reads
# `running_version` (0x0D) from `start_ns` after the restart write, and SOC 0 until `soc_ns` after it.
# The battery profile (BATINFO 0x10-0x5F, 80 bytes, from the same OEM driver) is plain storage that
# survives a restart; UPDATE_FLAG is the host's marker, cleared at power-on.
#
# config (JSON), latencies in ns:
#   "cell_mv": 3900   cell voltage       "soc": 78.5   state of charge in %    "temp_c": 25
#   "start_ns": 50e6  (assumed)  restart write -> VERSION running
#   "soc_ns": 10e6    restart write -> first SOC (datasheet: first VCELL within 10 ms; SOC is deduced from it)
#   "absent": false   true NACKs every transfer (part not fitted)
#
# MODELED SIMPLIFICATION: SOC is the stimulus, not FastCali from VCELL; no INT_N pulses (INT_CONF flags
# never set); sleep (CONFIG 0xF0 again) only stops SOC updates. Not modelled: ID pin (VOLT_ID reads 0).
VERSION, VCELL_H, SOC_H, TEMP, CONFIG, INT_CONF, SOC_ALERT = 0x00, 0x02, 0x04, 0x06, 0x08, 0x0A, 0x0B
RESET = {VERSION: 0xA0, CONFIG: 0xF0, INT_CONF: 0x40, SOC_ALERT: 0x14, 0x0C: 0xAA, 0x0D: 0x50}
WRITABLE = set(range(0x08, 0x0E)) | set(range(0x10, 0x60))
UPDATE_FLAG = 0x80
SLEEP_MASK, RESTART_MASK = 0xC0, 0x30


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        c = getattr(ctx, "config", {}) or {}
        self.cell_mv = float(c.get("cell_mv", 3900))
        self.soc = float(c.get("soc", 78.5))
        self.temp_c = float(c.get("temp_c", 25))
        self.start_ns = int(c.get("start_ns", 50_000_000))
        self.soc_ns = int(c.get("soc_ns", 10_000_000))
        self.absent = bool(c.get("absent", False))
        self.regs = bytearray(256)
        for a, v in RESET.items():
            self.regs[a] = v
        self.started_ns = None  # time of the restart release (CONFIG -> 0x00), None while asleep
        self.ptr = 0
        self.first = True
        self.reported = False  # one info line the first time the host reads a running SOC

    def _running(self, after_ns):
        return self.started_ns is not None and self.ctx.now_ns - self.started_ns >= after_ns

    def _reg(self, a):
        if a == VERSION:
            return 0x0D if self._running(self.start_ns) else 0xA0
        if a in (VCELL_H, VCELL_H + 1):
            if self.regs[CONFIG] & SLEEP_MASK:
                return 0
            raw = min(0x3FFF, round(self.cell_mv * 1000 / 312.5))
            return raw >> 8 if a == VCELL_H else raw & 0xFF
        if a in (SOC_H, SOC_H + 1):
            raw = round(self.soc * 256) if self._running(self.soc_ns) else 0
            if raw and not self.reported:
                self.reported = True
                self.ctx.info("CW2017 running, SOC %d%% read (UPDATE_FLAG %d)" % (raw >> 8, self.regs[SOC_ALERT] >> 7))
            return min(raw >> 8, 100) if a == SOC_H else raw & 0xFF
        if a == TEMP:
            return max(0, min(255, round((self.temp_c + 40) * 2))) if self._running(self.start_ns) else 0
        return self.regs[a]

    def on_address(self, addr, is_read):
        if self.absent:
            return False
        self.first = not is_read
        return True

    def on_write(self, data):
        data = bytes(data)
        if self.first and data:
            self.ptr, data = data[0], data[1:]
            self.first = False
        for b in data:
            if self.ptr == CONFIG:
                b &= 0xF0  # CONFIG[3:0] reserved, must be 0
                if b & (SLEEP_MASK | RESTART_MASK):
                    self.started_ns = None
                elif self.started_ns is None:
                    self.started_ns = self.ctx.now_ns
            if self.ptr in WRITABLE:
                self.regs[self.ptr] = b
            self.ptr = (self.ptr + 1) & 0xFF

    def on_read(self, count):
        out = bytes(self._reg((self.ptr + i) & 0xFF) for i in range(count))
        self.ptr = (self.ptr + count) & 0xFF
        return out
