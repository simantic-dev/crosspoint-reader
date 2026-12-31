"""The online services the screens.py sessions talk to: a one-book OPDS catalog and a KOReader sync server."""
import hashlib, http.server, io, json
import books

FEED = """<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom"><id>t</id><title>Test catalog</title>
<entry><id>b1</id><title>Served book</title><author><name>Test</name></author><summary>One book, for the details screen.</summary>
<link rel="http://opds-spec.org/acquisition" type="application/epub+zip" href="/book.epub"/></entry></feed>"""


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def reply(self, code, kind, body):
        body = body if isinstance(body, bytes) else body.encode(); self.send_response(code)
        self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/opds"): self.reply(200, "application/atom+xml;profile=opds-catalog", FEED)
        elif self.path == "/book.epub": f = io.BytesIO(); books.plain(f); self.reply(200, "application/epub+zip", f.getvalue())
        elif self.path == "/users/auth":  # the account cards.kosync puts on the card
            ok = (self.headers["x-auth-user"], self.headers["x-auth-key"]) == ("reader", hashlib.md5(b"secret").hexdigest())
            self.reply(200 if ok else 401, "application/json", json.dumps({"authorized": "OK"} if ok else {}))
        else: self.reply(404, "application/json", "{}")

    def do_PUT(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0)); self.reply(200, "application/json", "{}")

    do_POST = do_PUT

    def log_message(self, fmt, *a): self.server.log.write(fmt % a + "\n")
