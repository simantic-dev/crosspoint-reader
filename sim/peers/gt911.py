# Copied from simantic-dev/sim-fixtures peers/i2c/gt911.py (branch crosspoint-x4pro-peers); edit there first.
# Goodix GT911 5-point capacitive touch controller as a scripted I2C peer (address 0x5D; 0x14 strap).
# Source: GT911 Programming Guide rev. 0.1 / datasheet rev. 2.4: 16-bit big-endian register addresses with
# auto-increment; config block 0x8047-0x80FE (Config_Version 0x8047, X/Y output max 0x8048/0x804A LE,
# Touch_Number 0x804C, Module_Switch1 0x804D INT trigger bits 1:0 = 00 rising / 01 falling / 10 low level /
# 11 high level, Refresh_Rate 0x8056 = 5 + N ms), Config_Chksum 0x80FF (two's complement of the byte sum),
# Config_Fresh 0x8100 (host writes 1, the controller clears it once it has applied the table; a
# Config_Version of 0x00 resets the version to 'A'), Product ID 0x8140 "911", firmware 0x8144, resolution
# 0x8146/0x8148, vendor 0x814A, status 0x814E (bit 7 buffer ready, bit 4 HaveKey, bits 3:0 contacts),
# contact records of 8 bytes from 0x814F (track id, X LE, Y LE, size LE, reserved). The host clears 0x814E
# after reading; until then the controller does not overwrite the buffer.
# Power-on / reset: RST low resets; the INT level when RST rises picks the address (low 0x5D, high 0x14);
# the controller answers I2C after its boot time and the host then releases INT to the controller.
#
# Wiring (ctx lines; numberOfGpios: 4):
#   0  INT output to the host (`0 -> gpio@10`); driven only while reporting, else released (pad pull)
#   1  RST input (`4 -> touch@1`)
#   2  INT pad input (`10 -> touch@2`): the host's address strap during reset
#   3  power enable input (`2 -> touch@3`), active low as on the Xteink X4 Pro (power_active_high flips it)
#
# config (JSON), latencies in ns:
#   "touches": [{"at_ms": 9000, "x": 400, "y": 700, "for_ms": 120}, ...]  contact in controller coordinates;
#              add "to_x"/"to_y" for a swipe (straight line over for_ms), "key": true for the Home key
#              (HaveKey) instead of a contact
#   "boot_ns": 50e6     RST rising -> I2C answers (datasheet: >= 50 ms before the host may send config)
#   "config_ns": 10e6   Config_Fresh write -> table applied and Config_Fresh cleared (assumed)
#   "int_mode": 1       Module_Switch1 INT bits in the stored table (assumed: falling edge)
#   "x_max": 480, "y_max": 800   output resolution in the stored table (X4 Pro: portrait digitizer)
#   "power_active_high": false
#   "pins": true        false: no pad arrows reach the peer, so it starts powered, out of reset, at 0x5D
#
# MODELED SIMPLIFICATION: edge-mode INT pulses last one report period; the address strap is sampled but
# the board file registers the peer at one address, so the other strap NACKs. Not modelled: gestures,
# proximity, ESD check (0x8041), the command register's sleep/charger modes (stored only), multi-contact.
import struct

CFG, CFG_LEN, CHK, FRESH, STATUS, POINTS = 0x8047, 184, 0x80FF, 0x8100, 0x814E, 0x814F
INT_RISING, INT_FALLING, INT_LOW, INT_HIGH = 0, 1, 2, 3
OUT, RST, INT_IN, PWR = 0, 1, 2, 3


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        c = getattr(ctx, "config", {}) or {}
        self.boot_ns = int(c.get("boot_ns", 50_000_000))
        self.config_ns = int(c.get("config_ns", 10_000_000))
        self.pwr_high = bool(c.get("power_active_high", False))
        self.x_max, self.y_max = int(c.get("x_max", 480)), int(c.get("y_max", 800))
        self.int_mode = int(c.get("int_mode", INT_FALLING))
        self.touches = sorted(c.get("touches", []), key=lambda t: t["at_ms"])
        # Inputs start low: peers only see edges and an undriven pad with no pull reads low (pyrite #5120),
        # so an active-low power enable starts on and RST starts asserted.
        self.powered = not self.pwr_high
        self.rst = False
        self.int_level = False
        self.address = 0x5D
        self.ready_ns = None  # I2C answers from this time; None = off or in reset
        self.regs = bytearray(0x200)  # 0x8000..0x81FF
        self.ptr = 0
        self.addr_bytes = 0
        self.fresh_at = None
        self.down = False
        self.int_driven = False
        self._factory()
        if not c.get("pins", True):
            self.powered = self.rst = True
            self._restart()

    # ---- register file -----------------------------------------------------------------------
    def _r(self, a):
        return self.regs[a - 0x8000]

    def _w(self, a, v):
        self.regs[a - 0x8000] = v & 0xFF

    def _factory(self):
        self.regs[:] = bytes(len(self.regs))
        cfg = bytearray(CFG_LEN)
        cfg[0] = 0x41  # Config_Version 'A'
        struct.pack_into("<HHB", cfg, 1, self.x_max, self.y_max, 5)
        cfg[6] = self.int_mode & 0x03  # Module_Switch1
        cfg[0x8056 - CFG] = 0x05  # Refresh_Rate: 10 ms
        self._store_config(cfg)
        self.regs[0x140:0x14B] = b"911\x00" + struct.pack("<HHHB", 0x1060, self.x_max, self.y_max, 0)

    def _store_config(self, cfg):
        self.regs[CFG - 0x8000:CFG - 0x8000 + CFG_LEN] = cfg
        self._w(CHK, -sum(cfg))
        self._w(FRESH, 0)
        self.saved = bytes(self.regs[CFG - 0x8000:CHK + 1 - 0x8000])

    def _apply_config(self):
        cfg = bytearray(self.regs[CFG - 0x8000:CFG - 0x8000 + CFG_LEN])
        if (sum(cfg) + self._r(CHK)) & 0xFF:
            self.ctx.warning("GT911 config checksum bad: table refused")
            self.regs[CFG - 0x8000:CHK + 1 - 0x8000] = self.saved
            self._w(FRESH, 0)
            return
        if cfg[0] == 0:
            cfg[0] = 0x41
        self._store_config(cfg)

    def _period_ns(self):
        return (5 + (self._r(0x8056) & 0x0F)) * 1_000_000

    # ---- pins ----------------------------------------------------------------------------------
    def on_gpio(self, line, level):
        level = bool(level)
        if line == INT_IN:
            self.int_level = level
            return
        if line == PWR:
            on = level == self.pwr_high
            if on == self.powered:
                return
            self.powered = on
        elif line == RST:
            if level == self.rst:
                return
            self.rst = level
            if level:
                self.address = 0x14 if self.int_level else 0x5D
        else:
            return
        self._restart()

    def _restart(self):
        self.ctx.cancel_timer()
        self._release_int()
        self.down = False
        self.fresh_at = None
        if self.powered and self.rst:
            self._factory()
            self.ready_ns = self.ctx.now_ns + self.boot_ns
            self.ctx.schedule_oneshot_ns(self.boot_ns)
        else:
            self.ready_ns = None

    def _ready(self):
        return self.ready_ns is not None and self.ctx.now_ns >= self.ready_ns

    def _release_int(self):
        if self.int_driven:
            self.ctx.gpio(OUT).release()
            self.int_driven = False

    def _drive_int(self, level):
        self.ctx.gpio(OUT).set(level)
        self.int_driven = True

    # ---- scan loop -------------------------------------------------------------------------------
    def on_timer(self):
        if self.ready_ns is None:
            return
        if not self._ready():
            self.ctx.schedule_oneshot_ns(self.ready_ns - self.ctx.now_ns)
            return
        now = self.ctx.now_ns
        if self.fresh_at is not None and now >= self.fresh_at:
            self.fresh_at = None
            self._apply_config()
        mode = self._r(0x804D) & 0x03
        if mode in (INT_RISING, INT_FALLING):
            self._release_int()  # end of last period's pulse
        if not self._r(STATUS) & 0x80:
            self._scan(now, mode)
        self.ctx.schedule_oneshot_ns(self._period_ns())

    def _contact(self, now_ms):
        for t in self.touches:
            if t["at_ms"] <= now_ms < t["at_ms"] + t.get("for_ms", 100):
                if t.get("key"):
                    return None, True
                f = (now_ms - t["at_ms"]) / max(1, t.get("for_ms", 100))
                x = t["x"] + (t.get("to_x", t["x"]) - t["x"]) * f
                y = t["y"] + (t.get("to_y", t["y"]) - t["y"]) * f
                return (int(x), int(y)), False
        return None, False

    def _scan(self, now, mode):
        point, key = self._contact(now / 1e6)
        if point is None and not key and not self.down:
            return
        status = 0x80 | (0x10 if key else 0)
        if point is not None:
            status |= 1
            self.regs[POINTS - 0x8000:POINTS - 0x8000 + 8] = struct.pack("<BHHHB", 0, point[0], point[1], 30, 0)
        self.down = point is not None or key
        self._w(STATUS, status)
        if mode == INT_LOW:
            self._drive_int(False)
        elif mode == INT_HIGH:
            self._drive_int(True)
        else:
            self._drive_int(mode == INT_RISING)

    # ---- I2C -------------------------------------------------------------------------------------
    def on_address(self, addr, is_read):
        if not self._ready() or addr != self.address:
            return False
        if not is_read:
            self.addr_bytes = 0
        return True

    def on_write(self, data):
        for b in bytes(data):
            if self.addr_bytes < 2:
                self.ptr = (self.ptr | b) if self.addr_bytes else b << 8
                self.addr_bytes += 1
                continue
            a = self.ptr
            if a == STATUS:
                self._w(STATUS, b)
                if not b & 0x80 and (self._r(0x804D) & 0x03) in (INT_LOW, INT_HIGH):
                    self._release_int()
            elif a == FRESH:
                self._w(FRESH, b)
                if b:
                    self.fresh_at = self.ctx.now_ns + self.config_ns
            elif a == 0x8040 or CFG <= a <= CHK:
                self._w(a, b)
            self.ptr = (a + 1) & 0xFFFF

    def on_read(self, count):
        out = bytes(self._r(a) if 0x8000 <= a < 0x8200 else 0 for a in range(self.ptr, self.ptr + count))
        self.ptr = (self.ptr + count) & 0xFFFF
        return out
