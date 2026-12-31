# Silead GSLX680 touch controller (I2C 0x40, EEGO Reader A4) as a scripted I2C peer.
# Source: freeink-sdk 4aee76c9 InputManager.cpp (gslInitBody, gslUploadFirmware, pollGslx680): 8-bit register
# pointer; 0xF0 selects a RAM page; the host uploads the firmware into registers 0x00-0x7F of those pages, starts
# it with 0xE0 = 0x00, and reads 0xB0 = 5A 5A 5A 5A once it runs. Register 0x80 reads [count, 0, 0, 0] then per
# contact [y lo, y hi, x lo, x hi] (12-bit). The home key is the contact x 0x3A0, y 0x20. RST low loses the RAM.
#
# Wiring (ctx lines; numberOfGpios: 1): 0 = RST input (`3 -> touch@0`).
# config: "touches": [{"at_ms": 4000, "x": 462, "y": 340, "for_ms": 150}, ...]  raw digitizer coordinates
#   (x 0..920 along the long side, y 0..680); "key": true presses the home key instead.
#
# MODELED SIMPLIFICATION: the firmware image is not executed or checked beyond its size (>= 4 KiB, assumed, must
# have been written); one contact; no interrupt line.
KEY = (0x3A0, 0x20)


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        self.touches = (getattr(ctx, "config", None) or {}).get("touches", [])
        self.ptr = 0
        self.in_reset = False  # an undriven RST makes no edge
        self._lose()

    def _lose(self):
        self.page = bytearray(4)
        self.uploaded = 0
        self.running = False

    def on_gpio(self, line, level):
        self.in_reset = not level
        if self.in_reset:
            self._lose()

    def on_address(self, addr, is_read):
        return not self.in_reset

    def on_write(self, data):
        data = bytes(data)
        if not data:
            return
        self.ptr, data = data[0], data[1:]
        if not data:
            return
        if self.ptr == 0xF0:
            self.page[:len(data)] = data[:4]
        elif self.ptr < 0x80:
            self.uploaded += len(data)
        elif self.ptr == 0xE0:
            was, self.running = self.running, data[0] == 0 and self.uploaded >= 4096
            if self.running and not was:
                self.ctx.info("GSLX680 firmware running (%d bytes uploaded)" % self.uploaded)

    def _report(self):
        out = bytearray(24)
        now = self.ctx.now_us / 1000
        for t in self.touches if self.running else []:
            if t["at_ms"] <= now < t["at_ms"] + t.get("for_ms", 150):
                x, y = KEY if t.get("key") else (t["x"], t["y"])
                out[0] = 1
                out[4:8] = bytes((y & 0xFF, y >> 8, x & 0xFF, x >> 8))
        return out

    def on_read(self, count):
        if self.ptr == 0x80:
            reg = self._report()
        elif self.ptr == 0xB0:
            reg = b"\x5a" * 4 if self.running else bytes(4)
        else:
            reg = self.page
        return bytes(reg[:count]).ljust(count, b"\0")


if __name__ == "__main__":  # self-check: no report before upload + start; then the contact's byte layout
    class Ctx:
        now_us = 5_000_000
        config = {"touches": [{"at_ms": 5000, "x": 0x123, "y": 0x45}]}
        info = staticmethod(lambda msg: None)

    s = Slave(Ctx())
    s.on_write(b"\x80")
    assert s.on_read(24)[0] == 0
    for _ in range(64):
        s.on_write(bytes(65))
    s.on_write(b"\xe0\x00")
    s.on_write(b"\xb0")
    assert s.on_read(4) == b"ZZZZ"
    s.on_write(b"\x80")
    assert s.on_read(8) == bytes([1, 0, 0, 0, 0x45, 0, 0x23, 1])
    print("ok")
