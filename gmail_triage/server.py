"""The dashboard server. Listens on this computer only."""
import json
import logging
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .agent import Agent

log = logging.getLogger("gmail_triage")
WEB = Path(__file__).parent / "web"
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, address reuse would let a second copy silently share the port.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, agent: Agent, port: int, demo: bool = False):
        self.agent = agent
        self.demo = demo
        super().__init__(("127.0.0.1", port), Handler)


class Handler(BaseHTTPRequestHandler):
    server: DashboardServer

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
            "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, value) -> None:
        self._send(status, json.dumps(value).encode(), "application/json")

    def _host_ok(self) -> bool:
        # Stops a website from reaching the dashboard by pointing its own domain at 127.0.0.1.
        port = self.server.server_address[1]
        if self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return True
        self._json(403, {"error": "forbidden"})
        return False

    def do_GET(self):
        if not self._host_ok():
            return
        if self.path == "/api/state":
            self._json(200, self._state())
        elif self.path in FILES:
            name, content_type = FILES[self.path]
            self._send(200, (WEB / name).read_bytes(), content_type)
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        if not self._host_ok():
            return
        # Other sites can't add this header without a CORS check, which this server never passes.
        if self.headers.get("X-Triage") != "1":
            self._json(403, {"error": "forbidden"})
            return
        parts = self.path.strip("/").split("/")
        if self.path == "/api/scan":
            self.server.agent.request_scan()
            self._json(202, {"ok": True})
        elif len(parts) == 4 and parts[:2] == ["api", "items"] and parts[3] in ("done", "open"):
            found = self.server.agent.store.set_status(parts[2], parts[3])
            self._json(200 if found else 404, {"ok": found})
        else:
            self._json(404, {"error": "not found"})

    def _state(self) -> dict:
        agent = self.server.agent
        last_scan = agent.store.get_meta("last_scan")
        return {
            "demo": self.server.demo,
            "account": agent.store.get_meta("account"),
            "last_scan": float(last_scan) if last_scan else None,
            "next_scan": agent.next_scan,
            "scanning": agent.scanning,
            "error": agent.error,
            "waiting": agent.waiting,
            "items": agent.store.items("open"),
        }

    def log_message(self, format, *args):
        log.debug(format, *args)
