"""Read-only JSON status page for debugging a running gateway (STATUS_HTTP_PORT, off by default).

    GET /status  ->  SessionController.snapshot(): hardware, session, cart, vision

The main loop publishes a fresh snapshot a few times per second; HTTP threads only read
the latest published dict, so they never touch live gateway state.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


logger = logging.getLogger(__name__)


class StatusPublisher:
    def __init__(self, interval_seconds: float = 0.2) -> None:
        self._interval = interval_seconds
        self._snapshot: dict[str, Any] = {}
        self._published_at = 0.0

    def maybe_publish(self, build) -> None:
        now = time.monotonic()
        if now - self._published_at < self._interval:
            return
        self._published_at = now
        # Rebinding a reference is atomic; readers see either the old or the new dict.
        self._snapshot = {**build(), "published_at": time.time()}

    def latest(self) -> dict[str, Any]:
        return self._snapshot


def start_status_server(publisher: StatusPublisher, port: int, host: str = "0.0.0.0") -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_: Any) -> None:
            pass

        def do_GET(self) -> None:  # noqa: N802
            if self.path.split("?", 1)[0] != "/status":
                self.send_error(404)
                return
            body = json.dumps(publisher.latest(), default=str).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="status-http", daemon=True).start()
    logger.info("Status page on http://%s:%d/status", host, port)
    return server
