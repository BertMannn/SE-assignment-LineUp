"""Internal device-fixture proxy. Withhold the first committed response per fixture."""

from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock


paths = {
    f"/api/v1/me/enrollments/76b6ab7b-ae7e-41c5-91ae-87cde0a7d60{suffix}/cancellation"
    for suffix in (3, 4)
}
withheld = set()
guard = Lock()


class FixtureProxy(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path not in paths:
            self.send_error(404)
            return
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= 1024:
            self.send_error(400)
            return
        backend = HTTPConnection("api", 8000, timeout=15)
        try:
            backend.request("POST", self.path, self.rfile.read(size), {
                name: self.headers[name] for name in ("Authorization", "Content-Type") if name in self.headers
            })
            response = backend.getresponse()
            status, body = response.status, response.read()
            content_type = response.getheader("Content-Type", "application/json")
            challenge = response.getheader("WWW-Authenticate")
        finally:
            backend.close()
        with guard:
            if status == 200 and self.path not in withheld:
                withheld.add(self.path)
                status, content_type, challenge = 503, "text/plain", None
                body = b"Verification proxy withheld the committed cancellation response."
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if challenge:
            self.send_header("WWW-Authenticate", challenge)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format, *_args):
        pass


ThreadingHTTPServer(("0.0.0.0", 9000), FixtureProxy).serve_forever()
