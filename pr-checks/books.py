"""Self-made EPUBs, one per case."""
import zipfile
W = "river stone lantern winter garden harbor quiet morning letter window silver mountain paper candle thunder meadow".split()
def para(i): return "<p>Paragraph %d. %s.</p>" % (i, " ".join(W[(i * 7 + k * k + k) % len(W)] for k in range(60)))

def epub(path, title, chapters):
    z = zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED); w = lambda n, d, **k: z.writestr(zipfile.ZipInfo(n), d, k.get("c", zipfile.ZIP_DEFLATED))
    w("mimetype", "application/epub+zip", c=zipfile.ZIP_STORED)
    w("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
    n = list(chapters)
    w("content.opf", f'<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{title}</dc:title><dc:creator>Test</dc:creator><dc:identifier id="id">{title}</dc:identifier><dc:language>en</dc:language></metadata><manifest>' + "".join(f'<item id="{i}" href="{i}.xhtml" media-type="application/xhtml+xml"/>' for i in n) + '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/></manifest><spine toc="ncx">' + "".join(f'<itemref idref="{i}"/>' for i in n) + "</spine></package>")
    w("toc.ncx", f'<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head/><docTitle><text>{title}</text></docTitle><navMap>' + "".join(f'<navPoint id="n{k}" playOrder="{k}"><navLabel><text>{i}</text></navLabel><content src="{i}.xhtml"/></navPoint>' for k, i in enumerate(n, 1)) + "</navMap></ncx>")
    for i, t in chapters.items(): w(i + ".xhtml", f'<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><head><title>{i}</title></head><body>{t}</body></html>')
    z.close()

def plain(path): epub(path, "Plain", {"text": "<h1>Text</h1>" + "".join(map(para, range(1, 30)))})
def notes(path):
    """One note in the first paragraph, with a back link, then plain pages to read on."""
    epub(path, "Notes", {"text": '<h1>Text</h1><p>The first page has one note.<a id="r1" href="notes.xhtml#n1" epub:type="noteref">[1]</a></p>' + "".join(map(para, range(1, 40))),
                         "notes": '<h1>Old note page</h1><p id="n1">This is note 1. <a href="text.xhtml#r1">[back]</a></p>'})
