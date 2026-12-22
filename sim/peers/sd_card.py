# microSD card in SD bus mode (SD Physical Layer Simplified Specification v9, Part 1 section 4) as an
# `SD.ScriptedSdCard` on the ESP32-S3 SDMMC host: SDHC (CCS=1, block addressing), 64 MiB, sectors read from
# the FAT image named by $SD_IMAGE (made at run time by sim/test.sh); writes stay in memory.
# Workaround: the built-in `SD.SDCard @ sdmmc` ignores `imageFile:` on ESP32/ESP32-S3 boards and always
# presents a blank card (pyrite issue linked in sim/README.md); this script goes once that is fixed.
#
# Commands (what ESP-IDF sdmmc_card_init and sdmmc_read/write_sectors send): CMD0, CMD8 (R7 echo), CMD5
# (no response: not SDIO), CMD55 + ACMD41 (R3, busy for INIT_POLLS polls), CMD2 (CID), CMD3 (RCA), CMD9
# (CSD v2), CMD7 (select), ACMD51 (SCR), ACMD13 (SD status), ACMD6 (bus width), CMD6 (switch status:
# default speed only), CMD16, CMD13, CMD17/18 (read), CMD24/25 (write), CMD12. R1 carries CURRENT_STATE
# and READY_FOR_DATA; APP_CMD after CMD55.
import os

CAPACITY_BLOCKS = 64 * 1024 * 1024 // 512
INIT_POLLS = 2
RCA = 0x1234
IDLE, READY, IDENT, STBY, TRAN, DATA, RCV = 0, 1, 2, 3, 4, 5, 6
CID = bytes([0x03, 0x53, 0x44, 0x53, 0x49, 0x4D, 0x41, 0x4E, 0x10, 0x00, 0x59, 0x2E, 0x54, 0x01, 0x7A, 0x01])
SCR = bytes([0x02, 0x35, 0x80, 0x00, 0, 0, 0, 0])   # SD 2.0/3.0, 1- and 4-bit bus


def _csd_v2(blocks):
    c_size = blocks // 1024 - 1
    return bytes([0x40, 0x0E, 0x00, 0x32, 0x5B, 0x59, 0x00, (c_size >> 16) & 0x3F, (c_size >> 8) & 0xFF,
                  c_size & 0xFF, 0x7F, 0x80, 0x0A, 0x40, 0x00, 0x01])


def _words(b16):
    return [int.from_bytes(b16[i:i + 4], "big") for i in range(0, 16, 4)]


class Card:
    def __init__(self, ctx):
        self.ctx = ctx
        path = os.environ.get("SD_IMAGE")
        self.img = open(path, "rb") if path else None
        self.writes = {}
        self.state = IDLE
        self.app = False
        self.polls = 0
        self.next = None      # next block of a read stream, or the data to send (bytes)
        self.wblock = None

    def _status(self):
        return (self.state << 9) | 0x100 | (0x20 if self.app else 0)

    def _block(self, n):
        if n in self.writes:
            return self.writes[n]
        if self.img and n < CAPACITY_BLOCKS:
            self.img.seek(n * 512)
            return self.img.read(512).ljust(512, b"\0")
        return bytes(512)

    def command(self, index, arg):
        app, self.app = self.app, False
        st = self.state
        if index == 0:
            self.state, self.polls = IDLE, 0
            return ("none", 0, "none")
        if index == 8:
            return ("short", arg & 0xFFF, "none")
        if index == 55:
            self.app = True
            return ("short", self._status(), "none")
        if app and index == 41:
            self.polls += 1
            if self.polls >= INIT_POLLS and arg & 0x00FF8000:
                self.state = READY
                return ("r3", 0xC0FF8000, "none")
            return ("r3", 0x00FF8000, "none")
        if index == 2 and st == READY:
            self.state = IDENT
            return ("long", _words(CID), "none")
        if index == 3:
            self.state = STBY
            return ("short", RCA << 16 | (self._status() & 0x1FFF), "none")  # R6: RCA + status[12:0]
        if index == 9:
            return ("long", _words(_csd_v2(CAPACITY_BLOCKS)), "none")
        if index == 7:
            self.state = TRAN if arg >> 16 == RCA else STBY
            return ("short", self._status(), "none")
        if index in (16,) or (app and index == 6):
            return ("short", self._status(), "none")
        if app and index == 51:
            self.next = SCR
            return ("short", self._status(), "read")
        if app and index == 13:
            self.next = bytes(64)
            return ("short", self._status(), "read")
        if index == 13:
            return ("short", self._status(), "none")
        if index == 6:
            status = bytearray(64)
            status[1] = 0x64              # max current
            status[13] = 0x01             # group 1 supports default speed only
            self.next = bytes(status)
            return ("short", self._status(), "read")
        if index in (17, 18):
            if arg >= CAPACITY_BLOCKS:
                return ("short", self._status() | 0x80000000, "none")
            self.next = arg
            r = ("short", self._status(), "read")
            self.state = DATA
            return r
        if index in (24, 25):
            self.wblock = arg
            r = ("short", self._status(), "write")
            self.state = RCV
            return r
        if index == 12:
            self.next = self.wblock = None
            self.state = TRAN
            return ("short", self._status(), "none")
        return ("none", 0, "none")

    def read_block(self):
        if isinstance(self.next, bytes):
            data, self.next = self.next, None
            self.state = TRAN
            return data.ljust(512, b"\0")
        if self.next is None:
            return bytes(512)
        data = self._block(self.next)
        self.next += 1
        self.state = TRAN  # single-block reads end here; CMD12 ends a stream (state stays TRAN)
        return data

    def write_block(self, data):
        if self.wblock is not None:
            self.writes[self.wblock] = bytes(data)
            self.wblock += 1
        self.state = TRAN
