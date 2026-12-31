# Parade TMA525C touch controller (PIP protocol, I2C 0x24) as a scripted I2C peer, Onyx Picco.
# Source: freeink-sdk 4aee76c9 InputManager.cpp (piccoReadReport, probeTma525c, readTma525cReport,
# piccoInitialDistance), itself recovered from the stock firmware; report ids as Linux cyttsp5.
# Every message is [len u16 LE, ...]: the host reads 2 bytes, then re-reads the whole report; INT stays low
# until a report has been read whole. Empty queue reads as zeros.
# Lines: 0 = INT out (active low), 1 = RST in (low clears; release queues the 00 00 reset sentinel).
# config: {"touches": [{"at_ms": 5000, "x": 240, "y": 400, "for_ms": 100}]} in the digitizer's own 480x800
# frame (the driver turns it into px = 480 - x, py = 800 - y).
# MODELED SIMPLIFICATION: application mode only (no bootloader), one contact, down and lift-off reports only,
# only the commands the driver sends; any other write is ignored.

SENTINEL = bytes(2)


def report(rid, size, fields):
    r = bytearray(size)
    r[0], r[1], r[2] = size & 0xFF, size >> 8, rid
    for at, v in fields.items():
        r[at] = v
    return bytes(r)


# GET_SYSINFO: firmware 1.10, silicon 0B21, 9x15 electrodes, 480x800, two contacts (the driver's comment).
SYSINFO = report(0x1F, 51, {4: 0x02, 9: 1, 10: 10, 21: 0x21, 22: 0x0B, 33: 9, 34: 15,
                            39: 480 & 0xFF, 40: 480 >> 8, 41: 800 & 0xFF, 42: 800 >> 8, 50: 2})


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        self.queue = []
        self.pos = 0            # bytes of the head report read so far in this transaction
        self.distance = 30      # PIP parameter 0x0A, default per the driver's PICCO_INITIAL_DISTANCE
        self.events = []        # (t_us, report)
        for t in (getattr(ctx, "config", None) or {}).get("touches", []):
            at = int(t["at_ms"] * 1000)
            for t_us, event in ((at, 1), (at + int(t.get("for_ms", 100) * 1000), 3)):
                tick = t_us // 100 & 0xFFFF
                self.events.append((t_us, report(0x01, 17, {
                    3: tick & 0xFF, 4: tick >> 8, 5: 1, 8: event << 5,
                    9: t["x"] & 0xFF, 10: t["x"] >> 8, 11: t["y"] & 0xFF, 12: t["y"] >> 8})))
        self.events.sort(key=lambda e: e[0])
        ctx.gpio(0).release()
        self._arm()

    def _arm(self):
        if self.events:
            self.ctx.schedule_oneshot(max(1, self.events[0][0] - self.ctx.now_us))

    def _int(self):
        if self.queue:
            self.ctx.gpio(0).set(False)
        else:
            self.ctx.gpio(0).release()

    def _push(self, r):
        self.queue.append(r)
        self._int()

    def on_timer(self):
        while self.events and self.events[0][0] <= self.ctx.now_us:
            self._push(self.events.pop(0)[1])
        self._arm()

    def on_gpio(self, line, level):
        if line != 1:
            return
        self.queue = []
        self.distance = 30
        if level:
            self.queue = [SENTINEL]
        self._int()

    def on_write(self, data):
        d = bytes(data)
        if d == b"\x01\x00":                                 # HID descriptor: byte 2 = 0xF7, application mode
            self._push(report(0xF7, 32, {}))
        elif d[:2] == b"\x05\x00" and d[3:4] == b"\x08":     # SET_POWER, d[2] = 0 on / 1 sleep
            self._push(report(0xF0, 5, {3: d[2], 4: 0x08}))
        elif d[:2] == b"\x04\x00" and d[4:5] == b"\x2f":     # PIP command on the output register
            cmd = d[6]
            if cmd == 0x02:
                self._push(SYSINFO)
            elif cmd == 0x05 and d[7] == 0x0A:               # GET_PARAM
                self._push(report(0x1F, 8, {4: cmd, 5: 0x0A, 6: 1, 7: self.distance}))
            elif cmd == 0x06 and d[7] == 0x0A:               # SET_PARAM
                self.distance = d[9]
                self._push(report(0x1F, 7, {4: cmd, 5: 0x0A, 6: 1}))

    def on_address(self, addr, is_read):
        self.pos = 0
        return True

    def on_read(self, count):
        # One transaction may arrive as several calls (the controller's ACKed bytes, then the NACKed last one).
        if not self.queue:
            return bytes(count)
        r = self.queue[0]
        out = (r[self.pos:] + bytes(count))[:count]
        self.pos += count
        if self.pos >= len(r):
            self.queue.pop(0)
            self.pos = 0
            self._int()
        return out


if __name__ == "__main__":
    class Pad:
        low = False
        def set(self, v): self.low = not v
        def release(self): self.low = False

    pad = Pad()

    class Ctx:
        now_us = 0
        config = {"touches": [{"at_ms": 5, "x": 300, "y": 400}]}
        def gpio(self, n): return pad
        def schedule_oneshot(self, us): pass

    s = Slave(Ctx())

    def read(n):
        s.on_address(0x24, True)
        return s.on_read(n - 1) + s.on_read(1)

    s.on_gpio(1, True)
    assert pad.low and read(2) == SENTINEL and not pad.low
    s.on_write(b"\x01\x00")
    assert read(2) == b"\x20\x00" and pad.low and read(32)[2] == 0xF7 and not pad.low
    s.on_write(bytes([4, 0, 8, 0, 0x2F, 0, 6, 0x0A, 1, 1]))
    assert read(7) == bytes([7, 0, 0x1F, 0, 6, 0x0A, 1]) and s.distance == 1
    s.ctx.now_us = 200_000
    s.on_timer()
    down, lift = read(17), read(17)
    assert down[8] >> 5 == 1 and down[9] | down[10] << 8 == 300 and lift[8] >> 5 == 3 and not pad.low
    print("tma525c selftest ok")
