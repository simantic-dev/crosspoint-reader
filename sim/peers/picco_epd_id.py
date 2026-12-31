# The Picco panel's 10-byte user ID (command 0x2E), read half-duplex on SDA before SPI takes the pins.
# Source: freeink-sdk 4aee76c9 Ssd1677Driver.cpp epdReadId3Wire (bit-banged: 8 command bits sampled on SCLK
# rising with DC low, then MOSI released and each bit read before its clock pulse), piccoClassify.
# A Scripted.ScriptedGpioPeer: lines 0 = SDA out, 1 = CS, 2 = SCLK, 3 = DC, 4 = SDA in.
# config: {"id": "CAFE0016770000000000"}. Only 0x2E is answered; SDA is released whenever CS is high.


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        uid = bytes.fromhex((getattr(ctx, "config", None) or {})["id"])
        self.bits = [b >> (7 - i) & 1 for b in uid for i in range(8)]
        self.level = [0] * 5
        self.cmd = self.n = 0
        self.out = None             # index of the next ID bit while answering

    def on_gpio(self, line, level):
        rising, falling = level and not self.level[line], not level and self.level[line]
        self.level[line] = int(level)
        if line == 1:
            self.cmd = self.n = 0
            self.out = None
            if rising:
                self.ctx.gpio(0).release()
        elif self.level[1]:
            return
        elif line == 2 and rising and not self.level[3]:
            self.cmd = (self.cmd << 1 | self.level[4]) & 0xFF
            self.n += 1
        elif line == 3 and rising and self.n == 8 and self.cmd == 0x2E:
            self.out = 0
            self._bit()
        elif line == 2 and falling and self.out is not None:
            self._bit()

    def _bit(self):
        if self.out < len(self.bits):
            self.ctx.gpio(0).set(bool(self.bits[self.out]))
            self.out += 1


if __name__ == "__main__":
    class Pad:
        level = None
        def set(self, v): self.level = int(v)
        def release(self): self.level = None

    pad = Pad()

    class Ctx:
        config = {"id": "CAFE0016770000000000"}
        def gpio(self, n): return pad

    s = Slave(Ctx())
    s.on_gpio(1, True)
    s.on_gpio(1, False)
    for i in range(8):
        s.on_gpio(4, 0x2E >> (7 - i) & 1); s.on_gpio(2, True); s.on_gpio(2, False)
    s.on_gpio(3, True)
    got = 0
    for _ in range(80):
        got = got << 1 | pad.level
        s.on_gpio(2, True); s.on_gpio(2, False)
    assert got == 0xCAFE0016770000000000, hex(got)
    s.on_gpio(1, True)
    assert pad.level is None
    print("picco_epd_id selftest ok")
