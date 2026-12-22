# Copied from simantic-dev/sim-fixtures peers/i2c/m5ioe1.py (branch crosspoint-board-peers); edit there first.
# M5Stack M5IOE1 14-pin I/O expander (PY32L020 MCU firmware acting as an I2C slave at 0x6F, or 0x4F by strap), as a
# scripted peer.
# Source: the official register map in m5stack/M5IOE1 src/M5IOE1.h (no separate datasheet is published): 0x00/0x01 UID,
#   0x02 REV, 16-bit L/H pairs with bit N = pin IO(N+1): 0x03/0x04 GPIO_MODE (1 = output), 0x05/0x06 GPIO_OUT,
#   0x07/0x08 GPIO_IN (read-only), 0x09/0x0A PU, 0x0B/0x0C PD, 0x0D/0x0E IE, 0x0F/0x10 IP, 0x11/0x12 IS (read-only),
#   0x13/0x14 DRV (1 = open drain), 0x15..0x17 ADC, 0x18..0x1A temperature, 0x1B..0x22 PWM1..4 duty (H byte: EN 7,
#   POL 6, duty 11:8), 0x23 I2C_CFG, 0x24 LED_CFG, 0x25/0x26 PWM frequency, 0x27/0x28 reference voltage (read-only),
#   0x29 factory reset key, 0x30..0x6F LED RAM, 0x70..0x8F RTC RAM. The pointer auto-increments.
#   GPIO_IN: an output pin reads its driven level (an open-drain output reads low only when driving low); an input
#   pin reads the board stimulus, else its pull (pull-up 1, pull-down 0, none = "float_level").
#
# Stimulus (`config:` JSON or control-port property "inputs"): "inputs": {"1": 0} pin levels by IO number (Paper Mono
#   IO1 = TF card detect, low with a card), "uid": 0x1234, "rev": 0x01, "vref_mv": 3300, "float_level": 1.
# Every change of the driven outputs is logged ("M5IOE1: out IO3=1 IO13=1 ...") so a run shows the rails the firmware
# raised (Paper Mono: IO3 EPD power, IO5 EPD reset, IO6 touch reset, IO13 touch power, IO14 SD power).
#
# MODELED SIMPLIFICATION: ADC, temperature, PWM, NeoPixel and interrupts are register state only (the PWM does not own
# its pin); the UID and revision are placeholders (the header names the registers, not their values); I2C idle sleep is
# not modelled.
MODE, OUT, IN, PU, PD, DRV = 0x03, 0x05, 0x07, 0x09, 0x0B, 0x13
RO = {0x00, 0x01, 0x02, 0x07, 0x08, 0x11, 0x12, 0x16, 0x17, 0x19, 0x1A, 0x27, 0x28}


class Slave:
    def __init__(self, ctx):
        self.ctx = ctx
        cfg = getattr(ctx, "config", None) or {}
        self.inputs = {int(k): int(v) for k, v in (cfg.get("inputs") or {}).items()}
        self.float_level = int(cfg.get("float_level", 1))
        self.regs = bytearray(256)
        uid = int(cfg.get("uid", 0x1234))
        self.regs[0x00], self.regs[0x01], self.regs[0x02] = uid & 0xFF, uid >> 8, int(cfg.get("rev", 0x01))
        vref = int(cfg.get("vref_mv", 3300))
        self.regs[0x27], self.regs[0x28] = vref & 0xFF, vref >> 8
        self.ptr = 0
        self.shown = None

    def _w(self, a):
        return self.regs[a] | self.regs[a + 1] << 8

    def _in(self):
        mode, out, drv, pu, pd = (self._w(a) for a in (MODE, OUT, DRV, PU, PD))
        v = 0
        for n in range(14):
            bit = 1 << n
            if mode & bit and not (drv & bit and out & bit):
                level = bool(out & bit)
            elif n + 1 in self.inputs:
                level = bool(self.inputs[n + 1])
            elif pu & bit:
                level = True
            elif pd & bit:
                level = False
            else:
                level = bool(self.float_level)
            v |= bit if level else 0
        return v

    def _log(self):
        mode, out = self._w(MODE), self._w(OUT)
        state = mode & out, mode
        if state != self.shown:
            self.shown = state
            pins = " ".join(f"IO{n + 1}={1 if out >> n & 1 else 0}" for n in range(14) if mode >> n & 1)
            self.ctx.info(f"M5IOE1: out {pins or '(none)'}")

    def set_property(self, name, value):
        if name != "inputs":
            raise KeyError(name)
        self.inputs.update({int(k): int(v) for k, v in value.items()})

    def on_write(self, data):
        if not data:
            return
        self.ptr = data[0]
        for b in data[1:]:
            if self.ptr not in RO:
                self.regs[self.ptr] = b
            self.ptr = (self.ptr + 1) & 0xFF
        self._log()

    def on_read(self, count):
        gpio_in = self._in()
        out = bytearray()
        for _ in range(count):
            a = self.ptr
            out.append(gpio_in & 0xFF if a == IN else gpio_in >> 8 if a == IN + 1 else self.regs[a])
            self.ptr = (self.ptr + 1) & 0xFF
        return bytes(out)
