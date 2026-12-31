# SSD1677 e-paper controller (800x480, 1 bpp BW plane) as a scripted SPI peer, vendored for this demo.
# Wiring: DC on input line 1 (low = command), BUSY on output line 2, chip select unused (one byte per
# transaction, as the firmware's EpdBus does). Keeps the BW RAM (0x24) and RED RAM (0x26) through the
# RAM window/counters (0x11, 0x44, 0x45, 0x4E, 0x4F, controller datasheet "RAM address" section) and, on
# MASTER_ACTIVATION (0x20) with 0x22 bit 2 (DISPLAY) set, drives the glass and writes it to <EPD_DUMP>-NNN.pgm
# (8-bit, 0 = black, 255 = white). Raw panel orientation (800 wide): convert with frame2png.py --transpose for
# the X4 as held (480x800).
# Refresh with the OTP waveform (0x22 bit 4 LOAD LUT, or no 0x32 since reset): the glass takes the BW plane
# (bit 1 = white), as before. Refresh with a register waveform written by 0x32 and not reloaded: each pixel
# runs LUT m = R bit * 2 + BW bit (datasheet table 6-4/6-5, after the 0x21 bypass/invert options) against VCOM
# LUT4. Bytes 0-49 VS[nX-LUTm] (00 VSS, 01 VSH1, 10 VSL, 11 VSH2), 50-99 TP[nA..nD], RP[n] (RP + 1 times).
# MODELED SIMPLIFICATION (ink response, not measured): each frame of source minus VCOM moves the pixel
# 1/sat_frames of the way to black (VSH1/VSH2) or white (VSL), clamped at black and white; VSH2 counts as
# VSH1, frame rate (bytes 100-104) and the voltage codes are not used. config: sat_frames 18.
# BUSY time is a declared model constant (1.6 s full refresh, 150 ms otherwise), not fitted.
# Control port: get property "state" ({"n": plain BW refreshes}) or "frame" ({"n", "w": 800, "h": 480, "bits":
# base64 of the BW plane at the last plain refresh, RAM layout, bit 1 = white}) on the bus peer's board name.
# A refresh after a custom waveform (0x32, CrossPoint's grayscale pass) does not replace the shown page.
# Mirroring (CrossPoint's 180-degree mounts, e.g. Paper Mono): with data entry X decrement (0x11 bit 0 clear) the
# counter walks pixels right to left, so a byte's MSB lands on the highest pixel of its 8; driver output control
# (0x01) byte 3 bit 0 (TB) scans the gates bottom to top, so RAM row y shows on glass row 479 - y.
# Not modelled: OTP waveform contents (an OTP refresh ends at the BW plane), the temperature/OTP commands.
import base64
import os

W, H = 800, 480
WB = W // 8
DC_LINE, BUSY_LINE = 1, 2
FULL_US, POWER_US = 1_600_000, 150_000
_REV8 = bytes(int("{:08b}".format(i)[::-1], 2) for i in range(256))
_BW = [bytes(255 if b >> (7 - i) & 1 else 0 for i in range(8)) for b in range(256)]


def _frames(lut, m, sign):
    """Per-frame drive of LUT m (+1 toward black, -1 toward white)."""
    out = []
    for n in range(10):
        vs, tp, rp = lut[m * 10 + n], lut[50 + n * 5:54 + n * 5], lut[54 + n * 5]
        for _ in range(rp + 1):
            for p in range(4):
                out += [sign[vs >> (6 - 2 * p) & 3]] * tp[p]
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


def _opt(plane, o):
    """0x21 RAM option nibble: 4 = bypass as 0, 8 = inverse."""
    return bytes(len(plane)) if o == 4 else bytes(b ^ 0xFF for b in plane) if o == 8 else plane


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        self.dc = False
        self.cmd = 0
        self.n = 0              # data byte index within the command
        self.p = 0              # 16-bit parameter assembly
        self.mode = 0x03
        self.scan = 0x00        # 0x01 byte 3: bit 0 TB (gate scan bottom to top)
        self.xs = self.xe = self.x = 0
        self.ys = self.ye = self.y = 0
        self.upd = 0xFF
        self.bw = bytearray(b"\xff" * (WB * H))
        self.red = bytearray(b"\xff" * (WB * H))
        self.lut = False        # a register waveform (0x32) is in use: no OTP LOAD LUT since it was written
        self.lutreg = bytearray(112)
        self.ctrl1 = 0x00       # 0x21 A: RED RAM option (high nibble), BW RAM option (low nibble)
        self.sat = float((getattr(ctx, "config", None) or {}).get("sat_frames", 18))
        self.glass = bytearray(b"\xff" * (W * H))
        self.frames = 0
        self.shown = bytes(self.bw)
        self.shown_n = 0        # plain BW refreshes: what "state"/"frame" report
        self.path = os.environ.get("EPD_DUMP", "sim/out/epd")
        ctx.gpio(BUSY_LINE).set(False)   # BUSY is active high: idle low from power-on (Sticky's probe reads it)

    def on_gpio(self, line, level):
        if line == DC_LINE:
            self.dc = bool(level)

    def on_transmit(self, v):
        if not self.dc:
            self.cmd, self.n = v, 0
            if v == 0x32:
                self.lut = True
            if v == 0x12:
                self.mode, self.upd, self.ctrl1, self.lut, self.scan = 3, 0xFF, 0x00, False, 0x00
            elif v == 0x20:
                self._activate()
            return 0
        c, n = self.cmd, self.n
        self.n += 1
        if c in (0x24, 0x26):
            if 0 <= self.y < H and 0 <= self.x < WB:
                (self.bw if c == 0x24 else self.red)[self.y * WB + self.x] = v if self.mode & 1 else _REV8[v]
            self._advance()
        elif c == 0x22 and n == 0:
            self.upd = v
        elif c == 0x21 and n == 0:
            self.ctrl1 = v
        elif c == 0x32 and n < len(self.lutreg):
            self.lutreg[n] = v
        elif c == 0x01 and n == 2:
            self.scan = v
        elif c == 0x11:
            self.mode = v
        elif c in (0x44, 0x45, 0x4E, 0x4F):
            self.p = v if n % 2 == 0 else self.p | (v << 8)
            if n % 2 == 1:
                self._param(c, n)
        return 0

    def _param(self, c, n):
        p = self.p
        if c == 0x44:       # X window: pixel addresses, kept as byte columns
            if n == 1: self.xs = p >> 3
            else: self.xe = p >> 3
        elif c == 0x45:
            if n == 1: self.ys = p
            else: self.ye = p
        elif c == 0x4E and n == 1:
            self.x = p >> 3
        elif c == 0x4F and n == 1:
            self.y = p

    def _advance(self):
        xi, yi = self.mode & 1, self.mode & 2
        self.x += 1 if xi else -1
        if (self.x > self.xe) if xi else (self.x < self.xe):
            self.x = self.xs
            self.y += 1 if yi else -1
            if (self.y > self.ye) if yi else (self.y < self.ye):
                self.y = self.ys

    def _activate(self):
        display = bool(self.upd & 0x04)
        if self.upd & 0x10:     # LOAD LUT from OTP replaces the register waveform
            self.lut = False
        if display:
            self.frames += 1
            if self.lut:
                self._drive()
            else:
                self.glass[:] = b"".join(_BW[b] for b in self._gates(self.bw))
                # "state"/"frame" report the BW page of the last OTP refresh, not register-waveform (grey) passes.
                self.shown = bytes(self.bw)
                self.shown_n += 1
            print("EPD frame %d at %.3f s upd=0x%02x lut=%d" % (self.frames, getattr(self.ctx, "now_us", 0) / 1e6, self.upd, self.lut), file=__import__("sys").stderr)
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open("%s-%03d.pgm" % (self.path, self.frames), "wb") as f:
                f.write(b"P5\n%d %d\n255\n" % (W, H))
                f.write(self.glass)
        self.ctx.gpio(BUSY_LINE).set(True)
        self.ctx.schedule_oneshot(FULL_US if display else POWER_US, self.on_timer)

    def _drive(self):
        vcom = _frames(self.lutreg, 4, (0, 1, -1, 0))
        maps = [_level_map(_frames(self.lutreg, m, (0, 1, -1, 1)), vcom, self.sat) for m in range(4)]
        red, bw, g = self._gates(_opt(self.red, self.ctrl1 >> 4)), self._gates(_opt(self.bw, self.ctrl1 & 0x0F)), self.glass
        for i in range(WB * H):
            r, b, p = red[i], bw[i], i * 8
            for k in range(8):
                sh = 7 - k
                g[p + k] = maps[(r >> sh & 1) * 2 + (b >> sh & 1)][g[p + k]]

    def _gates(self, plane):
        """RAM plane in glass row order (TB reverses the gate scan)."""
        if not self.scan & 1:
            return plane
        return b"".join(plane[y * WB:(y + 1) * WB] for y in range(H - 1, -1, -1))

    def on_timer(self):
        self.ctx.gpio(BUSY_LINE).set(False)

    def get_property(self, name):
        if name == "state":
            return {"n": self.shown_n}
        if name == "frame":
            return {"n": self.shown_n, "w": W, "h": H, "bits": base64.b64encode(self.shown).decode()}
        raise KeyError(name)


if __name__ == "__main__":
    import tempfile

    class G:
        def set(self, v): pass

    class Ctx:
        def gpio(self, n): return G()
        def schedule_oneshot(self, us, cb): pass

    os.environ["EPD_DUMP"] = os.path.join(tempfile.mkdtemp(), "t")
    s = Slave(Ctx())

    def cmd(c, *d):
        s.on_gpio(DC_LINE, 0); s.on_transmit(c); s.on_gpio(DC_LINE, 1)
        for b in d: s.on_transmit(b)

    cmd(0x11, 0x01)                                  # X inc, Y dec
    cmd(0x44, 0, 0, 15, 0); cmd(0x45, 1, 0, 0, 0)    # window: 2 byte columns, rows 1..0
    cmd(0x4E, 0, 0); cmd(0x4F, 1, 0)
    cmd(0x24, 0x00, 0x0F, 0xAA, 0x55)                # row1: 00 0F, row0: AA 55
    cmd(0x22, 0xF7); cmd(0x20)

    def frame(k):
        return open("%s-%03d.pgm" % (s.path, k), "rb").read().split(b"\n", 3)[3]

    d = frame(1)
    assert d[W:W + 16] == bytes(12) + b"\xff" * 4 and d[0:4] == b"\xff\x00\xff\x00", d[:4]
    # Grey pass on that glass: LUT1 VSH1 6, LUT2 VSL 6, LUT3 VSL 30 then VSH1 5 x (RP 1 + 1); LUT0, VCOM idle.
    lut = bytearray(105)
    lut[10], lut[20], lut[30], lut[31] = 0x40, 0x80, 0x20, 0x40
    lut[50:55], lut[55:60] = bytes([6, 30, 0, 0, 0]), bytes([5, 0, 0, 0, 1])
    cmd(0x4E, 0, 0); cmd(0x4F, 1, 0)
    cmd(0x24, 0x40, 0x4A, 0xAA, 0x55)                # row1 BW bits
    cmd(0x4E, 0, 0); cmd(0x4F, 1, 0)
    cmd(0x26, 0x00, 0xC6, 0x00, 0x00)                # row1 RED bits
    cmd(0x32, *lut); cmd(0x22, 0xCC); cmd(0x20)
    # black hold, black+VSH1, black->85, black->white->113, white->170, white+VSL, white->113, white hold
    assert frame(2)[W:W + 16] == bytes([0, 0, 0, 0, 0, 0, 0, 0, 85, 113, 0, 0, 170, 255, 113, 255]), list(frame(2)[W:W + 16])
    assert s.get_property("state")["n"] == 1                 # a grey pass is not a new shown page
    cmd(0x22, 0xF7); cmd(0x20)                               # OTP reload: back to the BW plane
    assert frame(3)[W:W + 16] == bytes([255 if 0x404A >> (15 - i) & 1 else 0 for i in range(16)])
    cmd(0x12); cmd(0x01, 0xDF, 0x01, 0x03); cmd(0x11, 0x00)  # TB flip, X dec
    cmd(0x44, 0x1F, 0x03, 0x10, 0x03); cmd(0x45, 0, 0, 0, 0); cmd(0x4E, 0x1F, 0x03); cmd(0x4F, 0, 0)
    cmd(0x24, 0x7F, 0xFE)                            # RAM row 0 (bit 0 = black): pixels 799 and 784 black
    cmd(0x22, 0xF7); cmd(0x20)
    last = frame(4)[(H - 1) * W:]                    # TB: RAM row 0 is the bottom glass row
    assert [i for i in range(784, W) if not last[i]] == [784, 799], [i for i in range(784, W) if not last[i]]
    print("ssd1677 selftest ok")
