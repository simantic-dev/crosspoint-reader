# Copied from simantic-dev/sim-fixtures peers/spi/uc8253.py (branch crosspoint-gap-x3); edit there first.
# Xteink X3 e-paper panel (792x528, KW mode) as a scripted SPI peer: the controller FreeInk calls UC8253, and the
# UC8279d of later units. Built on uc8179.py (same wiring, RAM planes, PTL window, register LUTs, 3-wire reads).
# Sources: CrossPoint freeink-sdk Uc8253X3Driver.cpp, Uc8279Driver.cpp, Uc8279X3Luts.h, XteinkDetect.cpp
#   (probeX3DisplayController); UltraChip UC8253c datasheet A0.61 (2020) for command names and R70h.
#   NOTE: a UC8253c has 240x480 SRAM, so the X3's part is not that die. The bytes the driver sends it are in the
#   UC8179c layout (4-byte TRES 792x600, 2-byte CDI with N2OCP and DDX in byte 0), which is what is decoded here.
#
# config (JSON): "variant": "uc8253" (default) or "uc8279". R70h returns FF, 09, LUT_REV; the X3 reads three bytes
#   and picks UC8279 when the third is 0x66, UC8253 when it is FF (XteinkDetect.cpp). "drf_ns" (435e6: the driver's
#   comment on a warm fast refresh; every DRF uses it), "pon_ns", "pof_ns", "reset_ns", "sat_frames": as uc8179.py.
#
# A command the driver of the chosen variant does not send, extra argument bytes, a DSLP without its 0xA5 check code
# or a command while BUSY_N is low are reported with a warning (the command is then ignored, except while busy).
#
# MODELED SIMPLIFICATION: uc8279 waveforms use an undocumented 7-byte group, so they are not run: a refresh with the
# 42-byte B/W banks ends at the NEW plane, and one with the 49-byte 4-gray banks leaves the glass unchanged (text
# anti-aliasing and grayscale images are not shown). Drive voltages, frame rate and TSSET/CCSET are not used.
import importlib.util
import os

_path = os.path.join(os.path.dirname(globals().get("__file__") or "peers/spi/uc8253.py"), "uc8179.py")
_spec = importlib.util.spec_from_file_location("uc8179", _path)
_uc8179 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_uc8179)

WIDTH, ROWS = 792, 528
_LUTS = range(0x20, 0x25)
_RAM = (0x10, 0x13)
# command: argument bytes
_COMMON = {0x02: 0, 0x04: 0, 0x07: 1, 0x11: 0, 0x12: 0, 0x90: 9, 0x91: 0, 0x92: 0,
           0x00: 2, 0x01: 5, 0x03: 1, 0x06: 4, 0x30: 1, 0x82: 1, 0xE1: 1}
_ARGS = {
    "uc8253": _COMMON | {0x50: 2, 0x61: 4, 0x65: 4} | dict.fromkeys(_LUTS, 42),
    "uc8279": _COMMON | {0x06: 3, 0x50: 1, 0xE0: 1, 0xE5: 1} | dict.fromkeys(_LUTS, 49),
}
_LUT_REV = {"uc8253": 0xFF, "uc8279": 0x66}


class Slave(_uc8179.Slave):
    def __init__(self, ctx):
        c = getattr(ctx, "config", None) or {}
        self.variant = c.get("variant", "uc8253")
        self.args_max = _ARGS[self.variant]
        drf = int(c.get("drf_ns", 435_000_000))
        ctx.config = dict(c, glass_top_gate=ROWS - 1, glass_rows=ROWS, drf_full_ns=drf, drf_fast_ns=drf,
                          prod_rev=[0xFF, 0x09, _LUT_REV[self.variant]], lut_rev=[0xFF, 0xFF, 0xFF])
        super().__init__(ctx)

    def _reset(self):
        super()._reset()
        self.luts = {r: bytearray(60) for r in _LUTS}
        self.gray_bank = False

    def _read_reply(self, cmd):
        if cmd == 0x70:
            return self.prod_rev[:3] + [0xFF, 0xFF]
        if cmd == 0x71:
            return [self.flg()]
        return None  # no RMTP on the X3 path

    def _command(self, v):
        if self.busy:
            self.ctx.warning("%s: command 0x%02X while BUSY_N is low" % (self.variant, v))
        if v not in self.args_max and v not in _RAM:
            self.ctx.warning("%s: unknown command 0x%02X ignored" % (self.variant, v))
            self.cmd, self.args = None, []
            return
        super()._command(v)

    def _arg(self, c, a):
        if len(a) > self.args_max[c]:
            self.ctx.warning("%s: extra data for command 0x%02X ignored" % (self.variant, c))
            return
        if c == 0x07:
            if a[0] != 0xA5:
                self.ctx.warning("%s: DSLP without check code 0xA5 (got 0x%02X)" % (self.variant, a[0]))
        if self.variant == "uc8279":
            if c in _LUTS:
                self.gray_bank = len(a) > 42
            elif c == 0x50:  # one byte VBD[7:6] DDX[5:4] CDI[3:0]
                self.cdi = a[0] >> 4 & 3
                return
        super()._arg(c, a)

    def _refresh(self):
        if self.variant == "uc8279":
            if self.gray_bank:
                self.ctx.warning("uc8279: 4-gray waveform not modelled, glass unchanged")
                self._busy_for(self.drf_fast_ns)
                return
            psr, self.psr = self.psr, self.psr & ~0x20  # REG off: end at the NEW plane
            super()._refresh()
            self.psr = psr
            return
        super()._refresh()

    def _dump(self):
        self.frames += 1
        print("EPD frame %d at %.3f s" % (self.frames, self.ctx.now_us / 1e6), file=_uc8179.sys.stderr)
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open("%s-%03d.pgm" % (self.path, self.frames), "wb") as f:
            f.write(b"P5\n%d %d\n255\n" % (WIDTH, ROWS))
            f.write(b"".join(self.glass[y * _uc8179.HMAX:y * _uc8179.HMAX + WIDTH] for y in range(ROWS)))
