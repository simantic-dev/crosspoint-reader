# sim/peers/cw2017.py, but it starts with the X4 Pro's battery profile loaded (as the X4 Classic's factory firmware
# leaves it) and reports every profile upload the firmware finishes.
exec(open("sim/peers/cw2017.py").read())
PRO = bytes.fromhex("5000000000000000aabfb5b4a49cebe2dfe5caa08a625348403a32b1aedab5ffffffe8dbd9d6d4d2d0cbc3bc9e877b71727c8ca3b7c8a54f0000ab020000000000006400000000000000000000000023")
assert len(PRO) == 80
_Slave = Slave
class Slave(_Slave):
    def __init__(self, ctx):
        super().__init__(ctx); self.regs[0x10:0x60] = PRO; self.regs[SOC_ALERT] = UPDATE_FLAG; self.regs[CONFIG] = 0; self.started_ns = 0; self.uploads = self.wrote = 0
        self.ctx.info("gauge starts with the X4 Pro profile")
    def on_write(self, data):
        profile = len(data) > 1 and 0x10 <= data[0] < 0x60; flag = len(data) > 1 and data[0] == SOC_ALERT and data[1] & UPDATE_FLAG
        super().on_write(data); self.wrote += bool(profile)
        if flag:
            self.uploads += 1; p = bytes(self.regs[0x10:0x60])
            self.ctx.info("upload %d: %d profile bytes written, %d of 80 differ from the X4 Pro's, checksum byte %02x" % (self.uploads, self.wrote, sum(a != b for a, b in zip(p, PRO)), p[-1])); self.wrote = 0
