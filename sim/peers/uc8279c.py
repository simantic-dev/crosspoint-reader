# UltraChip UC8279C of the EEGO Reader A4 (768x600 controller RAM, 768x552 glass) as a scripted SPI peer, built on
# uc8179.py (same command set, wiring, RAM planes and {NEW, OLD} register-LUT selection).
# Source: freeink-sdk 4aee76c9 Uc8279cA4Driver.cpp and lut/Uc8279cA4Luts.h: PSR 3F 4A (register LUT, KW), TRES
# 768x600, one-byte CDI (0xD7 fast, 0x97 full: DDX 1; 0x00 Gray3: DDX 0), LUTs 0x20-0x24 in 7-byte groups, rows
# streamed bottom-up followed by 48 white rows, BUSY_N low while busy.
#
# MODELED SIMPLIFICATION (no UC8279C datasheet used): a LUT group is [repeat, 4 x (level 7:6 | frames 5:0), 2 x
# repeat that is always 1 in this driver's tables]; frame time is chosen so the 62-frame full waveform takes 840 ms
# (driver: "full waveform 800-880 ms"), power on 50 ms (driver: 40-60 ms). Ink response as in uc8179.py.
import importlib.util
import os

_path = os.path.join(os.path.dirname(globals().get("__file__") or "sim/peers/uc8279c.py"), "uc8179.py")
_spec = importlib.util.spec_from_file_location("uc8179_for_8279c", _path)
_uc8179 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_uc8179)

WIDTH, ROWS = 768, 552
FRAME_NS = 840_000_000 // 62


def _frames(lut, sign):
    """Per-frame drive of one 7-byte-group LUT register (same return as uc8179._frames)."""
    out = []
    for g in range(0, len(lut) - 6, 7):
        out += [d for b in lut[g + 1:g + 5] for d in [sign[b >> 6]] * (b & 0x3F)] * lut[g]
    return out


_uc8179._frames = _frames


class Slave(_uc8179.Slave):
    def __init__(self, ctx):
        ctx.config = dict(getattr(ctx, "config", None) or {}, glass_top_gate=ROWS - 1, glass_rows=ROWS,
                          pon_ns=50_000_000)
        super().__init__(ctx)

    def _reset(self):
        super()._reset()
        self.luts = {r: bytearray(49) for r in range(0x20, 0x25)}

    def _arg(self, c, a):
        if c == 0x50:  # one byte: VBD[7:6] DDX[5:4] CDI[3:0]
            self.cdi = a[0] >> 4 & 3
            return
        super()._arg(c, a)

    def _refresh(self):
        self.drf_full_ns = self.drf_fast_ns = max(1, len(_frames(self.luts[0x20], (0, 0, 0, 0)))) * FRAME_NS
        super()._refresh()

    def _dump(self):
        self.frames += 1
        print("EPD frame %d at %.3f s" % (self.frames, self.ctx.now_us / 1e6), file=_uc8179.sys.stderr)
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        with open("%s-%03d.pgm" % (self.path, self.frames), "wb") as f:
            f.write(b"P5\n%d %d\n255\n" % (WIDTH, ROWS))
            f.write(b"".join(self.glass[y * _uc8179.HMAX:y * _uc8179.HMAX + WIDTH] for y in range(ROWS)))


if __name__ == "__main__":  # self-check: the Gray3 black record (Uc8279cA4Luts.h) is 18 VDH frames + 2 + 16 GND
    r = bytes([1, 0x52, 0, 0, 0, 1, 1, 1, 0x02, 0x10, 0, 0, 1, 1]) + bytes(35)
    f = _frames(r, (0, 1, -1, 1))
    assert f == [1] * 18 + [0] * 18, f
    print("ok")
