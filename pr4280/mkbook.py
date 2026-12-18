# One long, self-made chapter (public-domain-free filler text), so the chapter build runs for a while.
import sys, zipfile
z = zipfile.ZipFile(sys.argv[1], "w"); n = int(sys.argv[2])
z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", zipfile.ZIP_STORED)
D = zipfile.ZIP_DEFLATED
z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>', D)
z.writestr("OEBPS/content.opf", '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Long Chapter</dc:title><dc:creator>Test</dc:creator><dc:identifier id="id">long-1</dc:identifier><dc:language>en</dc:language></metadata><manifest><item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/><item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/></manifest><spine toc="ncx"><itemref idref="c1"/></spine></package>', D)
z.writestr("OEBPS/toc.ncx", '<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head/><docTitle><text>Long Chapter</text></docTitle><navMap><navPoint id="n1" playOrder="1"><navLabel><text>Chapter 1</text></navLabel><content src="c1.xhtml"/></navPoint></navMap></ncx>', D)
w = "river stone lantern winter garden harbor quiet morning letter window silver mountain paper candle thunder meadow".split()
def para(i): return "<p>Paragraph %d. %s.</p>" % (i, " ".join(w[(i * 7 + k * k + k) % len(w)] for k in range(60)))
z.writestr("OEBPS/c1.xhtml", '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>Chapter 1</title></head><body><h1>Chapter 1</h1>' + "".join(para(i) for i in range(1, n + 1)) + "</body></html>", D)
z.close()
