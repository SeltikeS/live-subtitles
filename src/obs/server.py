"""Loopback-only OBS browser source. Keep just the latest frame in memory."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from hashlib import sha256
import json
from pathlib import Path
from threading import Condition, Thread


class Handler(BaseHTTPRequestHandler):
    timeout = 3

    def log_message(self, *args):
        pass  # URLs contain the local access key.

    def do_GET(self):
        server = self.server
        if self.headers.get("Host") != server.host or self.path not in (
                server.route, server.route + "events"):
            self.send_error(404)
            return
        stream = self.path.endswith("/events")
        self.send_response(200)
        self.send_header("Content-Type", ("text/event-stream" if stream else "text/html") + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'")
        if not stream:
            self.send_header("Content-Length", str(len(server.page)))
        self.end_headers()
        if not stream:
            self.wfile.write(server.page)
            return
        previous = None
        try:
            while True:
                with server.changed:
                    server.changed.wait_for(lambda: server.closed or previous != server.frame, 2)
                    if server.closed:
                        return
                    frame = server.frame
                self.wfile.write(b": ping\n\n" if previous == frame else b"data: " + frame + b"\n\n")
                previous = frame
        except (ConnectionError, TimeoutError):
            return


class BrowserSource(ThreadingHTTPServer):
    def __init__(self, port, key):
        template = Path(__file__).with_name("obs.html").read_bytes()
        self.version = sha256(template).hexdigest()
        self.page = template.replace(b"__PAGE_VERSION__", self.version.encode())
        self.route = f"/{key}/"
        self.changed = Condition()
        self.closed = False
        self.frame = json.dumps(dict(lines=[], version=self.version)).encode()
        super().__init__(("127.0.0.1", port), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.url = "http://" + self.host + self.route
        self.thread = Thread(target=self.serve_forever, args=(.05,), daemon=True)
        self.thread.start()

    def publish(self, lines, size, alpha, color, theme="classic"):
        frame = json.dumps(dict(version=self.version, lines=lines, size=size, alpha=alpha, color=color, theme=theme)).encode()
        with self.changed:
            self.frame = frame
            self.changed.notify_all()

    def stop(self):
        with self.changed:
            self.closed = True
            self.frame = json.dumps(dict(lines=[], version=self.version)).encode()
            self.changed.notify_all()
        self.shutdown()
        self.server_close()
        self.thread.join()
