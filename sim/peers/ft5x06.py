# Copied from simantic-dev/sim-fixtures peers/i2c/ft5x06.py (branch crosspoint-board-peers); edit there first.
# FocalTech FT6336U (FT5x06/FT6x06 register family) capacitive touch controller (I2C 0x38), as a scripted I2C peer.
# Source: FocalTech FT6336U datasheet v1.0 and "FT6x06 / FT6x36 Application Note for Programming" (register map):
#   0x00 DEV_MODE (0 = working), 0x01 GEST_ID, 0x02 TD_STATUS (touch count 3:0), 0x03 P1_XH (event 7:6: 0 press down,
#   1 lift up, 2 contact; X 11:8 in 3:0), 0x04 P1_XL, 0x05 P1_YH (touch ID 7:4, Y 11:8), 0x06 P1_YL, 0x07 P1_WEIGHT,
#   0x08 P1_MISC, 0x09..0x0E point 2, 0x80 ID_G_THGROUP, 0x88 ID_G_PERIODACTIVE (report rate, Hz), 0xA3 ID_G_CIPHER
#   (chip: 0x64 FT6336U), 0xA4 ID_G_MODE (0 = interrupt polling: INT held low while a contact is reported; 1 = trigger:
#   one INT low pulse per report), 0xA5 ID_G_PMODE (3 = hibernate), 0xA6 ID_G_FIRMID, 0xA8 ID_G_FOCALTECH_ID (0x11),
#   0xAF ID_G_LIB_VERSION. The pointer auto-increments.
#   Line 0 is INT (active low, open drain; wire it to the IRQ pad, e.g. Paper Mono `0 -> gpio@4`).
#
# Stimulus (`config:` JSON): "touches": [{"at_ms": 3000, "x": 240, "y": 400, "for_ms": 100, "to_x": 240, "to_y": 100}]
#   (raw panel coordinates; to_x/to_y make a straight-line drag), "cipher": 0x64, "firmware": 0x10, "vendor": 0x11,
#   "pulse_us": 4000 (trigger-mode INT pulse width), "report_ms": 10
#   (report period while touched; ID_G_PERIODACTIVE is stored only, its unit is not documented).
# Control port: property "touch" with the same keys (start now).
#
# On ESP32-S3 the INT line reaches the pad from pyrite#7234 (fixes pyrite#7035).
# MODELED SIMPLIFICATION: one contact (point 2 reads empty), no gestures (GEST_ID 0), weight/area fixed; hibernate is
# stored only (the reset pin is not an input of this peer, so the part keeps reporting); the Paper Mono rail switch on
# the IOE1 is board wiring and is not modelled either: the part answers from power-on.
CHIP_DEFAULTS = {0x80: 0x16, 0x88: 0x0E, 0xA0: 0x00, 0xA1: 0x00, 0xA2: 0x00, 0xA4: 0x01, 0xA5: 0x00}
TD_STATUS, G_MODE = 0x02, 0xA4
RO = set(range(0x01, 0x0F)) | {0xA3, 0xA6, 0xA8, 0xAF}


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        cfg = getattr(ctx, "config", None) or {}
        self.regs = bytearray(256)
        for a, v in CHIP_DEFAULTS.items():
            self.regs[a] = v
        self.regs[0xA3] = int(cfg.get("cipher", 0x64))
        self.regs[0xA6] = int(cfg.get("firmware", 0x10))
        self.regs[0xA8] = int(cfg.get("vendor", 0x11))
        self.pulse_us = int(cfg.get("pulse_us", 4000))
        self.report_us = int(cfg.get("report_ms", 10) * 1000)
        self.ptr = 0
        self.touches = sorted((self._norm(t) for t in cfg.get("touches", [])), key=lambda t: t["at"])
        self.active = None       # the touch being reported
        self.reported = None     # (x, y, event) at the last report
        self.lift_pending = False
        self.int_low = False
        ctx.gpio(0).release()
        self._arm()

    def _norm(self, t, start=None):
        at = int(t["at_ms"] * 1000) if start is None else start
        return {"at": at, "end": at + int(t.get("for_ms", 100) * 1000), "x": int(t["x"]), "y": int(t["y"]),
                "to_x": int(t.get("to_x", t["x"])), "to_y": int(t.get("to_y", t["y"]))}

    def _period_us(self):
        return self.report_us

    def _arm(self, us=None):
        if us is None:
            if self.active or self.lift_pending:
                us = self._period_us()
            elif self.touches:
                us = max(1, self.touches[0]["at"] - self.ctx.now_us)
            else:
                return
        self.ctx.schedule_oneshot(us)

    def _int(self, low):
        self.int_low = low
        if low:
            self.ctx.gpio(0).set(False)
        else:
            self.ctx.gpio(0).release()

    def _report(self):
        now = self.ctx.now_us
        t = self.active
        if t is not None and now < t["end"]:
            f = (now - t["at"]) / max(1, t["end"] - t["at"])
            x, y = round(t["x"] + (t["to_x"] - t["x"]) * f), round(t["y"] + (t["to_y"] - t["y"]) * f)
            event = 0 if self.reported is None else 2
            self.reported = (x, y, event)
        elif self.lift_pending:
            x, y, _ = self.reported
            self.reported = (x, y, 1)
            self.lift_pending = False
        else:
            self.reported = None
        if self.reported is None or self.reported[2] == 1:
            self.regs[TD_STATUS] = 0
        else:
            self.regs[TD_STATUS] = 1
        if self.reported is not None:
            x, y, event = self.reported
            self.regs[0x03:0x09] = bytes((event << 6 | (x >> 8) & 0x0F, x & 0xFF, (y >> 8) & 0x0F, y & 0xFF, 0x20, 0x10))
        self.regs[0x09:0x0F] = b"\xff\xff\xff\xff\x00\x00"

    def on_timer(self):
        now = self.ctx.now_us
        if self.int_low and self.regs[G_MODE] == 1:
            self._int(False)               # end of the trigger-mode pulse; next report one period after its start
            busy = self.active is not None or self.lift_pending
            self._arm(max(1, self._period_us() - self.pulse_us) if busy else None)
            return
        while self.touches and self.touches[0]["at"] <= now and self.active is None:
            self.active = self.touches.pop(0)
        if self.active is not None and now >= self.active["end"]:
            self.active = None
            self.lift_pending = True
        if self.active is not None or self.lift_pending:
            self._report()
            contact = self.regs[TD_STATUS] != 0
            if self.regs[G_MODE] == 1:
                self._int(True)
                self.ctx.schedule_oneshot(self.pulse_us)
                return
            self._int(contact)
        elif self.reported is not None:
            self._report()
            self._int(False)
        self._arm()

    def set_property(self, name, value):
        if name != "touch":
            raise KeyError(name)
        self.touches.append(self._norm(value, start=self.ctx.now_us + 1))
        self.touches.sort(key=lambda t: t["at"])
        self._arm()

    def on_write(self, data):
        if not data:
            return
        self.ptr = data[0]
        for b in data[1:]:
            if self.ptr not in RO:
                self.regs[self.ptr] = b
            self.ptr = (self.ptr + 1) & 0xFF

    def on_read(self, count):
        out = bytes(self.regs[(self.ptr + i) & 0xFF] for i in range(count))
        self.ptr = (self.ptr + count) & 0xFF
        return out
