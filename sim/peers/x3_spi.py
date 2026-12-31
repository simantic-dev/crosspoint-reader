# MODELED SIMPLIFICATION: one scripted peer standing in for the whole Xteink X3 SPI2 bus (SD card + panel), as
# x4_spi.py does for the X4. It also passes the panel the pads its ID probe bit-bangs before SPI starts.
# Lines (0 is the peer's own chip select and gets no on_gpio): 8 = EPD CS (GPIO21), 1 = DC (GPIO4), 2 = BUSY out (GPIO6), 3 = SCL (GPIO8), 4 = SDA in (GPIO10),
# 5 = SDA out (GPIO10), 6 = RST_N (GPIO5), 7 = SD CS (GPIO12); CS active low.
import importlib.util
import os

HERE = "sim/peers"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Slave:
    def __init__(self, ctx):
        self.epd = _load("uc8253").Slave(ctx)
        self.sd = _load("sd_spi").Slave(ctx)
        self.epd_cs = self.sd_cs = True          # both idle high

    def on_gpio(self, line, level):
        if line == 8:
            was, self.epd_cs = self.epd_cs, bool(level)
            if not was and self.epd_cs:
                self.epd.on_deselect()
        elif line == 7:
            was, self.sd_cs = self.sd_cs, bool(level)
            if was and not self.sd_cs:
                self.sd.on_select()
            elif not was and self.sd_cs:
                self.sd.on_deselect()
        elif line in (1, 6) or not self.epd_cs:  # SCL/SDA also carry the card's traffic
            self.epd.on_gpio(line, level)
        elif line == 3:
            self.epd.clk = bool(level)

    def on_timer(self):
        self.epd.on_timer()

    def get_property(self, name):
        return self.epd.get_property(name)

    def on_select(self):
        pass

    def on_deselect(self):
        pass

    def on_finish(self):
        pass

    def on_transmit(self, b):
        if not self.sd_cs:
            return self.sd.on_transmit(b)
        if not self.epd_cs:
            return self.epd.on_transmit(b)
        return 0xFF
