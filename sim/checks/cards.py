"""SD card contents for the screens.py sessions, all self-made. Each function fills the directory it is given."""
import json, os, struct, zipfile
import books

def _json(card, name, data): json.dump(data, open(f"{card}/.crosspoint/{name}.json", "w"))

def reader(card):
    """A two-chapter book with two footnotes on page 1, and a StarDict dictionary that knows its words."""
    os.remove(card + "/book.epub")
    note = '<a epub:type="noteref" href="#n%d"><sup>%d</sup></a>'
    foot = "".join(f'<aside epub:type="footnote" id="n{i}"><p>Footnote {i}.</p></aside>' for i in (1, 2))
    books.epub(card + "/book.epub", "Notes", {
        "one": f"<p>river stone{note % (1, 1)} lantern winter{note % (2, 2)} garden.</p>" + "".join(map(books.para, range(1, 12))) + foot,
        "two": "<h1>Two</h1>" + "".join(map(books.para, range(1, 12)))})
    d = card + "/dictionaries/test"; os.makedirs(d); idx = text = b""
    for w in sorted(set(books.W) | {"paragraph"}):
        body = f"{w}: a word in the test dictionary.".encode()
        idx += w.encode() + b"\0" + struct.pack(">II", len(text), len(body)); text += body
    open(d + "/test.idx", "wb").write(idx); open(d + "/test.dict", "wb").write(text)
    open(d + "/test.ifo", "w").write(f"StarDict's dict ifo file\nversion=2.4.2\nwordcount={len(set(books.W)) + 1}\nidxfilesize={len(idx)}\nbookname=Test\nsametypesequence=m\n")

def files(card):
    """a.xtc: two pre-rendered 1-bit pages in two chapters; b.bmp: a 480x800 1-bit picture."""
    os.remove(card + "/book.epub")
    page = [b"\xff" * 60 * 100 + (b"\x0f" if n else b"\xaa") * 60 * 100 + b"\xff" * 60 * 600 for n in (0, 1)]
    blob = [struct.pack("<IHHBBIQ", 0x00475458, 480, 800, 0, 0, len(p), 0) + p for p in page]
    chapters = b"".join(n.ljust(80, b"\0") + struct.pack("<HH", i, i) + bytes(12) for i, n in ((1, b"First"), (2, b"Second")))
    table, data = 56 + len(chapters), 56 + len(chapters) + 32
    head = struct.pack("<IBBHBBBBIQQQQII", 0x00435458, 1, 0, 2, 0, 0, 0, 1, 1, 0, table, data, 0, 56, 0)
    rows = b"".join(struct.pack("<QIHH", data + i * len(blob[0]), len(b), 480, 800) for i, b in enumerate(blob))
    open(card + "/a.xtc", "wb").write(head + chapters + rows + b"".join(blob))
    bits = b"".join((b"\xf0" if y // 40 % 2 else b"\xff") * 60 for y in range(800))
    open(card + "/b.bmp", "wb").write(struct.pack("<2sIHHIIiiHHIIiiII", b"BM", 62 + len(bits), 0, 0, 62, 40, 480, 800, 1, 1, 0, len(bits), 2835, 2835, 2, 2) + b"\0\0\0\0\xff\xff\xff\0" + bits)

def plugins(card):
    d = card + "/plugins/hello"; os.makedirs(d)
    # app.bin, a dessen app: "DSN1", memory size, entry, API version 1, then RV32I: clear, text at (40, 60), refresh, wait, exit.
    text = b"A plugin app runs"; li = lambda reg, v: struct.pack("<I", v << 20 | reg << 7 | 0x13); lui = lambda reg, v: struct.pack("<I", v << 12 | reg << 7 | 0x37)
    call = lambda n: li(17, n) + struct.pack("<I", 0x73)
    code = lambda at: call(16) + lui(10, 0x3C0) + struct.pack("<I", 40 << 20 | 10 << 15 | 10 << 7 | 0x13) + li(11, 0) + li(12, at) + li(13, len(text)) + lui(14, 0x10) + call(22) + call(2) + call(1) + li(10, 0) + call(0)
    open(d + "/app.bin", "wb").write(struct.pack("<4sIII", b"DSN1", 0x10000, 16, 1) + code(16 + len(code(0))) + text)
    json.dump({"title": "Hello", "description": "Test app"}, open(d + "/manifest.json", "w"))

def wifi(card, url=None): _json(card, "wifi", {"lastConnectedSsid": "simnet", "credentials": [{"ssid": "simnet", "password": "11111111"}]})

def opds(card, url):
    wifi(card); _json(card, "opds", {"servers": [{"name": "Test", "url": url + "/opds"}]})

def kosync(card, url):
    wifi(card); _json(card, "koreader", {"cfgVersion": 2, "username": "reader", "password": "secret", "serverUrl": url})
