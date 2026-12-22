# Copied from simantic-dev/sim-fixtures peers/spi/uc8179.py (branch crosspoint-x4pro-peers); edit there first.
# UltraChip UC8179 e-paper controller (KW / KWR, 800x600 RAM, 1 bpp) as a scripted SPI peer, with the
# glass of the Xteink X4 Pro's 4.26" 800x480 panel. Source: UC8179c datasheet C0.6 (2019-11-26):
# command table, PSR (R00h), DSLP (R07h), DTM1/DTM2 (R10h/R13h), DRF (R12h), CDI (R50h, DDX/N2OCP),
# TRES (R61h), REV (R70h), FLG (R71h), PTL/PTIN/PTOUT (R90h-R92h), RMTP (RA2h), RST_N pin, 3-wire reads.
#
# Wiring (ctx lines; numberOfGpios: 7):
#   0  CS input (chip select, active low; `13 -> epd@0` under gpio:)
#   1  DC input: low = command, high = data
#   2  BUSY_N output: low while busy (`2 -> gpio@6`)
#   3  SCL pad input, 4 SDA pad input, 5 SDA pad output: the 3-wire half-duplex read the firmware
#      bit-bangs on the SPI pads (`12 -> epd@3`, `11 -> epd@4`, `5 -> gpio@11`)
#   6  RST_N input (`14 -> epd@6`): low resets every register; the falling edge leaves deep sleep
#
# Reads (REV 0x70, FLG 0x71, RMTP 0xA2): command bits shifted in on SCL rising with DC low; when DC
# rises after 8 bits the controller drives SDA, next bit on each SCL falling edge, and releases SDA
# after the last bit (the pad's pull-up then reads 1). REV = PROD_REV[23:0] LUT_REV[23:0] CHIP_REV
# (0x0C). FLG = PTL_FLAG(6) I2C_BUSYN(4) PON(2) POF(1) BUSY_N(0); 0x13 after reset.
#
# Refresh: DRF drives the glass from the RAM planes. OTP LUT (PSR REG=0): the glass ends at the target
# level of each pixel. KW mode (PSR KW/R=1): NEW plane (DTM2), polarity CDI DDX[0] (1: bit 1 = white).
# KWR mode: DTM1 = K/W (DDX[0]), DTM2 = red (DDX[1]), red shows dark.
# Register LUT (PSR REG=1) in KW mode: each pixel runs LUTWW/KW/WK/KK (R21h-R24h) picked by its {NEW, OLD}
# bits through the CDI DDX table, against LUTC (R20h). Each LUT is groups of [level select A..D (00 GND,
# 01 VDH, 10 VDL, 11 VDHR), frames A..D, times to repeat]; LUTC levels 00 VCOM_DC, 01 VCOMH, 10 VCOML,
# 11 floating. MODELED SIMPLIFICATION (ink response, not measured): each frame of source minus VCOM moves
# the pixel 1/sat_frames of the way to black (VDH, VDHR) or white (VDL), clamped at black and white;
# VDHR counts as VDH, floating VCOM as VCOM_DC, frame rate and voltages are not used.
# PSR UD/SHL pick the gate/source order; PTIN limits the refresh to the PTL window. N2OCP copies NEW
# into OLD after a KW refresh. DRF without PON leaves the glass unchanged (no drive voltage).
# Each DRF writes the glass to <EPD_DUMP>-NNN.pgm (800x480, 8-bit, 0 = black, 255 = white; frame2png.py).
#
# Glass: the panel's 480 rows sit on gates glass_top_gate, glass_top_gate + glass_gate_step, ...
# (default 479 down to 0: top row on G479). MODELED SIMPLIFICATION: taken from CrossPoint's UC8179
# driver for this panel (stream rows bottom-up, white padding past row 480 of the 600 addressed
# gates), which paints correctly on the owner's unit; not measured on the glass itself.
#
# config (JSON) keys, latencies in ns:
#   prod_rev  [0, 0, 1]   PROD_REV bytes from OTP; X4 Pro field unit reads VER = 00 00 01 FF FF
#   lut_rev   [255, 255, 255]
#   pon_ns 127e6, drf_full_ns 1538e6, drf_fast_ns 562e6: measured on the owner's X4 Pro (pyrite #2597)
#   pof_ns 40e6 (assumed), reset_ns 1e6 (datasheet: >1 ms internal init after RST_N rises; BUSY_N low)
#   glass_top_gate 479, glass_gate_step -1, glass_rows 480
#   sat_frames 18: frames of drive for a full black/white swing (ink response above; assumed)
#
# Not modelled: OTP waveform contents, register LUTs in KWR mode (they end at the target level),
# temperature sensing (TSC), auto VCOM measure (AMV/VV), program mode, cascade, data_flag/DTM stop.
import os
import sys

HMAX, VMAX = 800, 600
CHIP_REV = 0x0C
DC, BUSY, SCL, SDA_IN, SDA_OUT, RST = 1, 2, 3, 4, 5, 6
PSR_RESET = 0x0F
CDI_RESET = 0x31
_REV8 = bytes(int("{:08b}".format(i)[::-1], 2) for i in range(256))
_BW = [bytes(255 if b >> (7 - i) & 1 else 0 for i in range(8)) for b in range(256)]
# KW mode, register LUT by CDI DDX[1:0], indexed NEW * 2 + OLD (DDX[1] = 1: OLD unused).
_LUTSEL = ((0x21, 0x22, 0x23, 0x24), (0x24, 0x23, 0x22, 0x21), (0x22, 0x22, 0x23, 0x23), (0x23, 0x23, 0x22, 0x22))


def _frames(lut, sign):
    """Per-frame drive of one LUT register (+1 toward black, -1 toward white)."""
    out = []
    for g in range(0, len(lut), 6):
        for _ in range(lut[g + 5]):
            for p in range(4):
                out += [sign[lut[g] >> (6 - 2 * p) & 3]] * lut[g + 1 + p]
    return out


def _level_map(src, vcom, sat):
    """Glass level (0 black .. 255 white) after the waveform, for each start level."""
    m = bytearray(256)
    for lv in range(256):
        d = 1 - lv / 255
        for f in range(max(len(src), len(vcom))):
            s = (src[f] if f < len(src) else 0) - (vcom[f] if f < len(vcom) else 0)
            d = min(1.0, max(0.0, d + s / sat))
        m[lv] = round(255 * (1 - d))
    return bytes(m)


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        c = getattr(ctx, "config", {}) or {}
        self.prod_rev = list(c.get("prod_rev", [0x00, 0x00, 0x01]))
        self.lut_rev = list(c.get("lut_rev", [0xFF, 0xFF, 0xFF]))
        self.pon_ns = int(c.get("pon_ns", 127_000_000))
        self.pof_ns = int(c.get("pof_ns", 40_000_000))
        self.drf_full_ns = int(c.get("drf_full_ns", 1_538_000_000))
        self.drf_fast_ns = int(c.get("drf_fast_ns", 562_000_000))
        self.reset_ns = int(c.get("reset_ns", 1_000_000))
        self.top_gate = int(c.get("glass_top_gate", 479))
        self.gate_step = int(c.get("glass_gate_step", -1))
        self.rows = int(c.get("glass_rows", 480))
        self.sat = float(c.get("sat_frames", 18))
        self.path = os.environ.get("EPD_DUMP", "sim/out/epd")
        self.frames = 0
        self.glass = bytearray(b"\xff" * (HMAX * self.rows))  # one level per pixel, 255 = white
        self.ram = {0x10: bytearray(b"\xff" * (HMAX // 8 * VMAX)), 0x13: bytearray(b"\xff" * (HMAX // 8 * VMAX))}
        # Input levels start low: peers only see edges, and an undriven pad with no pull reads low, so the
        # firmware driving DC/SDA low first makes no edge (pyrite #5120).
        self.dc = False
        self.clk = False
        self.sda = False
        self.sleep = False
        self.spi_since_dc = False
        self._reset()
        ctx.gpio(BUSY).set(True)

    def _reset(self):
        self.psr = PSR_RESET
        self.cdi = CDI_RESET
        self.hres, self.vres = HMAX, VMAX
        self.on = False
        self.partial = False
        self.win = [0, HMAX - 1, 0, VMAX - 1]
        self.luts = {r: bytearray(42 if r == 0x21 else 60) for r in range(0x20, 0x25)}  # LUTWW has 7 groups
        self.busy = False
        self.cmd = None
        self.args = []
        self.x = self.y = 0
        self.pcmd = self.pbits = 0
        self.rx = []

    # ---- pins ------------------------------------------------------------------------------
    def on_deselect(self):
        self.pbits = 0
        self.rx = []
        self.ctx.gpio(SDA_OUT).release()

    def on_gpio(self, line, level):
        level = bool(level)
        if line == RST:
            if not level:
                self.sleep = False
                self._reset()
                self.ctx.gpio(SDA_OUT).release()
            else:
                self._busy_for(self.reset_ns)
        elif line == SDA_IN:
            self.sda = level
        elif line == SCL:
            rising = level and not self.clk
            self.clk = level
            if self.sleep:
                return
            if rising and not self.dc:
                self.pcmd = ((self.pcmd << 1) | self.sda) & 0xFF
                self.pbits += 1
            elif not level and self.rx:
                self.rx.pop(0)
                self._drive()
        elif line == DC:
            was, self.dc = self.dc, level
            if was and not level:
                self.pbits = 0
                self.spi_since_dc = False
            elif level and not was and self.pbits >= 8 and not self.spi_since_dc and not self.sleep:
                data = self._read_reply(self.pcmd)
                if data is not None:
                    self.rx = [(b >> (7 - i)) & 1 for b in data for i in range(8)]
                    self._drive()

    def _drive(self):
        pin = self.ctx.gpio(SDA_OUT)
        if self.rx:
            pin.set(bool(self.rx[0]))
        else:
            pin.release()

    def flg(self):
        return ((0x40 if self.partial else 0) | 0x10 | (0x04 if self.on else 0x02)
                | (0 if self.busy else 0x01))

    def _read_reply(self, cmd):
        if cmd == 0x70:
            return self.prod_rev + self.lut_rev + [CHIP_REV]
        if cmd == 0x71:
            return [self.flg()]
        if cmd == 0xA2:
            return [0x00] + [0xFF] * 256  # dummy byte, then MTP: unprogrammed (MODELED SIMPLIFICATION)
        return None

    # ---- SPI writes --------------------------------------------------------------------------
    def on_transmit(self, v):
        self.spi_since_dc = True
        if self.sleep:
            return 0
        if not self.dc:
            self._command(v)
            return 0
        c = self.cmd
        if c in self.ram:
            self._pixel_byte(self.ram[c], v)
        elif c is not None:
            self.args.append(v)
            self._arg(c, self.args)
        return 0

    def _command(self, v):
        self.cmd, self.args = v, []
        if v == 0x04:
            if not self.on:
                self.on = True
                self._busy_for(self.pon_ns)
        elif v == 0x02:
            if self.on:
                self.on = False
                self._busy_for(self.pof_ns)
        elif v in self.ram:
            w = self._window()
            self.x, self.y = w[0], w[2]
        elif v == 0x12:
            self._refresh()
        elif v == 0x91:
            self.partial = True
        elif v == 0x92:
            self.partial = False

    def _arg(self, c, a):
        n = len(a)
        if c == 0x00 and n == 1:
            self.psr = a[0]
            if not a[0] & 0x01:  # RST_N bit: soft reset
                self._reset()
        elif c == 0x50 and n == 1:
            self.cdi = a[0]
        elif c == 0x61 and n == 4:
            self.hres = min(HMAX, ((a[0] << 8 | a[1]) & 0x3F8))
            self.vres = min(VMAX, (a[2] << 8 | a[3]) & 0x3FF)
        elif c == 0x90 and n == 9:
            self.win = [(a[0] << 8 | a[1]) & 0x3F8, (a[2] << 8 | a[3]) | 0x07,
                        (a[4] << 8 | a[5]) & 0x3FF, (a[6] << 8 | a[7]) & 0x3FF]
        elif c in self.luts and n <= len(self.luts[c]):
            self.luts[c][n - 1] = a[-1]
        elif c == 0x07 and n == 1 and a[0] == 0xA5:
            self.sleep = True
            self.on = False

    def _window(self):
        if self.partial:
            return self.win
        return [0, self.hres - 1, 0, self.vres - 1]

    def _pixel_byte(self, plane, v):
        w = self._window()
        if 0 <= self.y < VMAX and 0 <= self.x < HMAX:
            plane[self.y * (HMAX // 8) + self.x // 8] = v
        self.x += 8
        if self.x > w[1]:
            self.x = w[0]
            self.y += 1
            if self.y > w[3]:
                self.y = w[2]

    # ---- refresh -----------------------------------------------------------------------------
    def _busy_for(self, ns):
        if ns <= 0:
            return
        self.busy = True
        self.ctx.gpio(BUSY).set(False)
        self.ctx.schedule_oneshot_ns(ns)

    def on_timer(self):
        self.busy = False
        self.ctx.gpio(BUSY).set(True)

    def _ram_row(self, line):
        """Target level of one RAM line, 1 = white, in RAM column order."""
        wb = HMAX // 8
        new = self.ram[0x13][line * wb:(line + 1) * wb]
        if self.psr & 0x10:  # KW mode: NEW plane
            return new if self.cdi & 0x01 else bytes(b ^ 0xFF for b in new)
        kw = self.ram[0x10][line * wb:(line + 1) * wb]
        if not self.cdi & 0x01:
            kw = bytes(b ^ 0xFF for b in kw)
        red = new if not self.cdi & 0x02 else bytes(b ^ 0xFF for b in new)
        return bytes(k & ~r & 0xFF for k, r in zip(kw, red))

    def _refresh(self):
        if not self.on:
            self.ctx.warning("DRF with the panel powered off (no PON): glass unchanged")
            self._busy_for(self.drf_fast_ns)
            return
        wb, hb = HMAX // 8, self.hres // 8
        w = self._window()
        x0, x1 = w[0] // 8, w[1] // 8
        y0, y1 = w[2], w[3]
        reg = self.psr & 0x30 == 0x30  # register LUT, KW mode
        if reg:
            vcom = _frames(self.luts[0x20], (0, 1, -1, 0))
            maps = {r: _level_map(_frames(self.luts[r], (0, 1, -1, 1)), vcom, self.sat) for r in range(0x21, 0x25)}
            sel = [maps[r] for r in _LUTSEL[self.cdi & 0x03]]
        for r in range(self.rows):
            gate = self.top_gate + r * self.gate_step
            if not 0 <= gate < self.vres:
                continue
            line = gate if self.psr & 0x08 else self.vres - 1 - gate  # UD
            if not y0 <= line <= y1:
                continue
            g = r * HMAX
            if reg:
                new, old, glass = self.ram[0x13], self.ram[0x10], self.glass
                for x in range(self.hres):  # glass column x
                    rx = x if self.psr & 0x04 else self.hres - 1 - x  # SHL
                    if x0 <= rx >> 3 <= x1:
                        i, sh = line * wb + (rx >> 3), 7 - (rx & 7)
                        glass[g + x] = sel[(new[i] >> sh & 1) * 2 + (old[i] >> sh & 1)][glass[g + x]]
                continue
            row = self._ram_row(line)
            for s in range(hb):  # source bank s on the glass
                xb = s if self.psr & 0x04 else hb - 1 - s  # SHL
                if x0 <= xb <= x1:
                    self.glass[g + 8 * s:g + 8 * s + 8] = _BW[row[xb] if self.psr & 0x04 else _REV8[row[xb]]]
        if self.psr & 0x10 and self.cdi & 0x08:  # N2OCP
            self.ram[0x10][:] = self.ram[0x13]
        self._dump()
        self._busy_for(self.drf_fast_ns if self.partial else self.drf_full_ns)

    def _dump(self):
        self.frames += 1
        print("EPD frame %d at %.3f s" % (self.frames, self.ctx.now_us / 1e6), file=sys.stderr)
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open("%s-%03d.pgm" % (self.path, self.frames), "wb") as f:
            f.write(b"P5\n%d %d\n255\n" % (HMAX, self.rows))
            f.write(self.glass)
