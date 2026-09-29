"""Cabinet simulator: a fake ESP32 on a pseudo-terminal, the real pi_gateway attached to it,
a camera relay from the browser's webcam, and a web UI to drive all of it plus the customer
side of the backend.

    browser webcam ──JPEG──> this server ──MJPEG──> gateway camera (CAMERA_SOURCE) ─> drink_v2.eim
    browser UI ──HTTP──> this server ──pty (UART)──> python -m gateway ──HTTP──> backend
                             ├── gateway status page (STATUS_HTTP_PORT): cart, detections, session
                             └── HTTP (customer calls) ──────────────────────────> backend

Stdlib only, plus httpx, the gateway package, and (for the camera placeholder) OpenCV.
"""

from __future__ import annotations

import json
import os
import pty
import random
import subprocess
import sys
import threading
import time
import tty
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx

GATEWAY_DIR = Path(os.getenv("GATEWAY_DIR", "/app/pi_gateway"))
sys.path.insert(0, str(GATEWAY_DIR))
from gateway.product_catalog import load_catalog  # noqa: E402

STATIC_DIR = Path(__file__).resolve().parent / "static"
BACKEND_API = os.getenv("BACKEND_BASE_URL", "http://backend:8000").rstrip("/") + "/api/v1"
CABINET_CODE = os.getenv("CABINET_CODE", "CAB-DEMO-001")
DEMO_EMAIL = os.getenv("DEMO_USER_EMAIL", "demo.user@example.com")
DEMO_PASSWORD = os.getenv("DEMO_USER_PASSWORD", "StrongPass123")
PORT = int(os.getenv("SIM_PORT", "8080"))
BACKEND_PUBLIC_URL = os.getenv("BACKEND_PUBLIC_URL", "http://localhost:8000")
GATEWAY_STATUS_PORT = int(os.getenv("STATUS_HTTP_PORT", "8090"))
CATALOG_PATH = os.getenv("PRODUCT_CATALOG_PATH") or ""

SAMPLE_HZ = float(os.getenv("SIM_SAMPLE_HZ", "10"))
SHELF_TARE_G = 1200.0  # empty shelf + tray on the load cell
LOCK_RELOCK_SECONDS = 5.0  # the ESP32 re-locks this long after UNLOCK, like the real latch
INITIAL_STOCK = 4
# Orders only exist once the gateway has finalized the cart; asking earlier is a guaranteed 404.
ORDER_STATUSES = {"pending_checkout", "completed"}


def _resolve_catalog_path(value: str) -> str | None:
    if not value:
        return None
    path = Path(value)
    return str(path if path.is_absolute() else GATEWAY_DIR / path)


CATALOG = load_catalog(_resolve_catalog_path(CATALOG_PATH))


class LogBus:
    """Ring buffer of log lines; SSE clients read by sequence number."""

    def __init__(self, maxlen: int = 3000) -> None:
        self._lines: deque[dict[str, Any]] = deque(maxlen=maxlen)
        self._seq = 0
        self._cond = threading.Condition()

    def publish(self, source: str, text: str) -> None:
        with self._cond:
            self._seq += 1
            self._lines.append({"seq": self._seq, "ts": time.time(), "source": source, "text": text})
            self._cond.notify_all()
        print(f"[{source}] {text}", flush=True)

    def since(self, seq: int, timeout: float) -> list[dict[str, Any]]:
        with self._cond:
            if self._seq <= seq:
                self._cond.wait(timeout)
            return [line for line in self._lines if line["seq"] > seq]


class GatewayStatus:
    """Polls the gateway's read-only status page (cart, session, detections)."""

    def __init__(self, port: int) -> None:
        self._url = f"http://127.0.0.1:{port}/status"
        self._http = httpx.Client(timeout=1.0)
        self.latest: dict[str, Any] | None = None

    def start(self) -> None:
        threading.Thread(target=self._loop, name="gateway-status", daemon=True).start()

    def _loop(self) -> None:
        while True:
            try:
                response = self._http.get(self._url)
                self.latest = response.json() if response.is_success else None
            except (httpx.HTTPError, ValueError):
                self.latest = None
            time.sleep(0.25)

    def camera_counts(self) -> dict[str, int] | None:
        vision = (self.latest or {}).get("vision") or {}
        latest = vision.get("latest")
        return dict(latest["counts"]) if latest else None


class CameraRelay:
    """Takes JPEG frames from the browser's webcam and serves them as an MJPEG stream,
    which the gateway opens like any IP camera. Until the webcam starts, a placeholder
    frame keeps the stream alive so the gateway's camera opens immediately."""

    KEEPALIVE_SECONDS = 1.0

    def __init__(self, bus: LogBus) -> None:
        self._bus = bus
        self._cond = threading.Condition()
        self._jpeg: bytes | None = None
        self._seq = 0
        self._received: deque[float] = deque(maxlen=30)
        self.live = False
        self._placeholder = self._make_placeholder()

    def push(self, jpeg: bytes) -> None:
        with self._cond:
            if not self.live:
                self._bus.publish("camera", "browser camera connected")
            self.live = True
            self._jpeg = jpeg
            self._seq += 1
            self._received.append(time.monotonic())
            self._cond.notify_all()

    def stop(self) -> None:
        with self._cond:
            if self.live:
                self._bus.publish("camera", "browser camera stopped")
            self.live = False
            self._jpeg = None
            self._seq += 1
            self._cond.notify_all()

    def fps(self) -> float:
        stamps = list(self._received)
        if len(stamps) < 2 or time.monotonic() - stamps[-1] > 2.0:
            return 0.0
        return round((len(stamps) - 1) / (stamps[-1] - stamps[0]), 1)

    def frames(self):
        """Yield JPEG frames as they arrive; repeat the last one as a keepalive."""
        seq = -1
        while True:
            with self._cond:
                if self._seq == seq:
                    self._cond.wait(self.KEEPALIVE_SECONDS)
                seq = self._seq
                jpeg = self._jpeg if self.live else self._placeholder
            if jpeg:
                yield jpeg

    @staticmethod
    def _make_placeholder() -> bytes | None:
        try:
            import cv2
            import numpy as np
        except ImportError:
            return None
        image = np.full((480, 640, 3), 32, dtype=np.uint8)
        cv2.putText(image, "No camera - start it in the simulator UI", (40, 250), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (200, 200, 200), 2)
        ok, encoded = cv2.imencode(".jpg", image)
        return encoded.tobytes() if ok else None


class FakeEsp32:
    """Speaks the pi_gateway UART protocol (see gateway/uart_parser.py) over a pty."""

    def __init__(self, bus: LogBus, status: GatewayStatus) -> None:
        self._bus = bus
        self._status = status
        self._lock = threading.Lock()
        self._master_fd, slave_fd = pty.openpty()
        # Raw mode: no echo of gateway commands back to it, no CR/LF translation.
        tty.setraw(slave_fd)
        # Keep the slave open so the device survives gateway restarts.
        self._slave_fd = slave_fd
        self.port = os.ttyname(slave_fd)

        self.products = CATALOG.products()
        self.stock = {p.sku: INITIAL_STOCK for p in self.products}
        self.door = "closed"
        self.lock = "locked"
        self.noise_g = 1.0
        self.streaming = True
        # "manual": Take/Return buttons move stock. "camera": the scale follows what the camera sees,
        # so camera-only testing is not blocked by the gateway's weight check.
        self.weight_mode = "manual"
        self._relock_at: float | None = None
        self.tx_count = 0
        self.last_rx: str | None = None

    def start(self) -> None:
        threading.Thread(target=self._read_loop, daemon=True).start()
        threading.Thread(target=self._weight_loop, daemon=True).start()
        self._send("READY")

    # --- state the UI changes -------------------------------------------------------------

    def shelf(self) -> dict[str, int]:
        if self.weight_mode == "camera":
            counts = self._status.camera_counts() or {}
            return {p.sku: counts.get(p.vision_label, 0) if p.vision_label else 0 for p in self.products}
        return dict(self.stock)

    def weight_g(self) -> float:
        shelf = self.shelf()
        return SHELF_TARE_G + sum(p.unit_weight_grams * shelf[p.sku] for p in self.products)

    def set_door(self, state: str) -> str | None:
        with self._lock:
            if state == "open" and self.lock != "unlocked":
                return "Door is locked. Scan a QR (or send UNLOCK) first."
            if self.door == state:
                return None
            self.door = state
            if state == "open":
                self._relock_at = None  # latch stays released while the door is open
            else:
                self.lock = "locked"
        self._send(f"DOOR:{state}")
        if state == "closed":
            self._send("LOCK:locked")
        return None

    def move_items(self, sku: str, delta: int) -> str | None:
        with self._lock:
            if self.weight_mode == "camera":
                return "The scale follows the camera. Switch the load cell to manual to use Take/Return."
            if sku not in self.stock:
                return f"Unknown SKU {sku}"
            if self.door != "open":
                return "Open the door before taking or returning products."
            new = self.stock[sku] + delta
            if new < 0:
                return "Shelf is empty."
            self.stock[sku] = new
        self._bus.publish("esp32", f"shelf {sku} {'+' if delta > 0 else ''}{delta} -> {new} left")
        return None

    def restock(self) -> None:
        with self._lock:
            self.stock = {p.sku: INITIAL_STOCK for p in self.products}
        self._bus.publish("esp32", "shelf restocked")

    def set_weight_mode(self, mode: str) -> str | None:
        if mode not in {"manual", "camera"}:
            return f"Unknown load cell mode {mode}"
        if mode != self.weight_mode and (self._status.latest or {}).get("session"):
            # The gateway measures "weight removed" from the reading at session start; switching
            # the scale's source mid-session would look like kilograms appearing or vanishing.
            return "Switch the load cell mode before scanning a QR, not during a session."
        self.weight_mode = mode
        self._bus.publish("esp32", f"load cell follows {'the camera' if mode == 'camera' else 'the shelf buttons'}")
        return None

    def send_raw(self, line: str) -> None:
        self._send(line)

    def snapshot(self) -> dict[str, Any]:
        shelf = self.shelf()
        return {
            "port": self.port,
            "door": self.door,
            "lock": self.lock,
            "weight_g": round(self.weight_g(), 1),
            "noise_g": self.noise_g,
            "streaming": self.streaming,
            "weight_mode": self.weight_mode,
            "tx_count": self.tx_count,
            "last_rx": self.last_rx,
            "products": [
                {
                    "sku": p.sku,
                    "name": p.name,
                    "vision_label": p.vision_label,
                    "unit_price": p.unit_price,
                    "unit_weight_g": p.unit_weight_grams,
                    "stock": shelf[p.sku],
                }
                for p in self.products
            ],
        }

    # --- UART ------------------------------------------------------------------------------

    def _send(self, line: str, *, quiet: bool = False) -> None:
        try:
            os.write(self._master_fd, (line + "\n").encode())
        except OSError as exc:
            self._bus.publish("esp32", f"UART write failed: {exc}")
            return
        self.tx_count += 1
        if not quiet:
            self._bus.publish("uart>", line)

    def _read_loop(self) -> None:
        buffer = b""
        while True:
            try:
                chunk = os.read(self._master_fd, 1024)
            except OSError:
                time.sleep(0.2)
                continue
            buffer += chunk
            while b"\n" in buffer:
                raw, buffer = buffer.split(b"\n", 1)
                line = raw.decode(errors="replace").strip()
                if line:
                    self._handle_command(line)

    def _handle_command(self, command: str) -> None:
        self.last_rx = command
        self._bus.publish("uart<", command)
        name = command.upper()
        if name == "UNLOCK":
            with self._lock:
                self.lock = "unlocked"
                self._relock_at = time.monotonic() + LOCK_RELOCK_SECONDS
            self._send("LOCK:opened")
        elif name == "STATUS":
            self._send(f"STATUS:door={self.door};lock={self.lock};weight={self.weight_g():.1f}")
        elif name == "PING":
            self._send("READY")
        else:
            self._send(f"ERROR:unknown command {command}")

    def _weight_loop(self) -> None:
        period = 1.0 / SAMPLE_HZ
        while True:
            started = time.monotonic()
            self._maybe_relock()
            if self.streaming:
                noisy = self.weight_g() + random.uniform(-self.noise_g, self.noise_g)
                self._send(f"WEIGHT:{noisy:.1f}", quiet=True)
            time.sleep(max(0.0, period - (time.monotonic() - started)))

    def _maybe_relock(self) -> None:
        with self._lock:
            due = self._relock_at is not None and time.monotonic() >= self._relock_at and self.door == "closed"
            if due:
                self._relock_at = None
                self.lock = "locked"
        if due:
            self._send("LOCK:locked")


class GatewayProcess:
    """Runs the unmodified pi_gateway with SERIAL_PORT pointed at the fake ESP32."""

    def __init__(self, bus: LogBus, serial_port: str) -> None:
        self._bus = bus
        self._serial_port = serial_port
        self._proc: subprocess.Popen[str] | None = None
        self._lock = threading.Lock()
        self.started_at: float | None = None
        # Cart source: the camera (VISION_ENABLED) or the load cell. Starts from the compose setting.
        self.vision_enabled = os.getenv("VISION_ENABLED", "false").lower() in {"1", "true", "yes", "on"}

    def start(self) -> None:
        with self._lock:
            if self.running:
                return
            env = {
                **os.environ,
                "SERIAL_PORT": self._serial_port,
                "VISION_ENABLED": "true" if self.vision_enabled else "false",
                "STATUS_HTTP_PORT": str(GATEWAY_STATUS_PORT),
                # The browser webcam, relayed by this server as an MJPEG stream.
                "CAMERA_SOURCE": os.getenv("CAMERA_SOURCE", f"http://127.0.0.1:{PORT}/api/camera/stream.mjpg"),
            }
            self._proc = subprocess.Popen(
                [sys.executable, "-u", "-m", "gateway"],
                cwd=GATEWAY_DIR,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            self.started_at = time.time()
            proc = self._proc
        self._bus.publish("sim", f"gateway started (pid {proc.pid}, serial {self._serial_port})")
        threading.Thread(target=self._pump_output, args=(proc,), daemon=True).start()

    def stop(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            self._bus.publish("sim", "gateway stopped")

    def restart(self) -> None:
        self.stop()
        self.start()

    def set_cart_source(self, source: str, in_session: bool) -> str | None:
        if source not in {"camera", "weight"}:
            return f"Unknown cart source {source}"
        wanted = source == "camera"
        if wanted == self.vision_enabled:
            return None
        if in_session:
            return "Change the cart source before scanning a QR, not during a session."
        self.vision_enabled = wanted
        self._bus.publish("sim", f"cart source -> {'camera (drink_v2.eim)' if wanted else 'load cell'}; restarting gateway")
        self.restart()
        return None

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def command(self, text: str) -> str | None:
        proc = self._proc
        if not proc or proc.poll() is not None or not proc.stdin:
            return "Gateway is not running."
        try:
            proc.stdin.write(text.strip() + "\n")
            proc.stdin.flush()
        except (BrokenPipeError, ValueError):
            return "Gateway stdin is closed."
        self._bus.publish("console", text.strip())
        return None

    def _pump_output(self, proc: subprocess.Popen[str]) -> None:
        assert proc.stdout
        for line in proc.stdout:
            # Strip the interactive "> " prompts the console thread prints.
            line = line.rstrip("\n").lstrip("> ").rstrip()
            if line:
                self._bus.publish("gateway", line)
        self._bus.publish("sim", f"gateway exited with code {proc.wait()}")


class CustomerClient:
    """The phone app's side of the flow, done server-side so the browser needs no CORS."""

    def __init__(self) -> None:
        self._http = httpx.Client(base_url=BACKEND_API, timeout=10.0)
        self.user: dict[str, Any] | None = None

    def login(self) -> dict[str, Any]:
        response = self._http.post("/users/login", json={"email": DEMO_EMAIL, "password": DEMO_PASSWORD})
        data = _json_or_raise(response)
        self.user = data
        return data

    def _user_id(self) -> str:
        if not self.user:
            self.login()
        assert self.user
        return str(self.user["id"])

    def _headers(self) -> dict[str, str]:
        return {"X-User-Id": self._user_id()}

    def overview(self) -> dict[str, Any]:
        user_id = self._user_id()
        wallet = self._http.get(f"/wallets/users/{user_id}", headers=self._headers())
        sessions = self._http.get("/sessions", params={"limit": 50}, headers=self._headers())
        session = None
        if sessions.is_success:
            mine = [s for s in sessions.json().get("items", []) if str(s.get("user_id")) == user_id]
            session = mine[0] if mine else None
        order = None
        if session and session.get("status") in ORDER_STATUSES:
            response = self._http.get(f"/orders/by-session/{session['id']}", headers=self._headers())
            order = response.json() if response.is_success else None
        return {
            "user": self.user,
            "wallet": wallet.json() if wallet.is_success else None,
            "session": session,
            "order": order,
        }

    def generate_qr(self) -> dict[str, Any]:
        # The backend revokes any earlier unused token, so this always returns a usable QR.
        response = self._http.post(
            "/qr-access/generate",
            json={"user_id": self._user_id(), "cabinet_code": CABINET_CODE},
            headers=self._headers(),
        )
        return _json_or_raise(response)

    def pay(self, order_id: str) -> dict[str, Any]:
        response = self._http.post(
            f"/payments/orders/{order_id}/pay",
            json={"description": "Paid from cabinet simulator"},
            headers={**self._headers(), "Idempotency-Key": f"sim-pay-{order_id}"},
        )
        return _json_or_raise(response)

    def release_session(self, session: dict[str, Any] | None) -> dict[str, Any]:
        """Cancel an orphaned session (the backend thinks it is active, the gateway lost it).

        The gateway also does this by itself when it starts; this button covers the rest.
        """
        if not session:
            raise BackendError(409, "No active session to release.")
        response = self._http.post(
            f"/sessions/{session['id']}/cancel",
            json={"reason": "released_from_simulator"},
            headers={"X-Device-Code": os.getenv("DEVICE_CODE", ""), "X-Device-Key": os.getenv("DEVICE_KEY", "")},
        )
        return _json_or_raise(response)

    def topup(self, amount: float) -> dict[str, Any]:
        response = self._http.post(
            f"/wallets/users/{self._user_id()}/topup",
            json={"amount": amount, "description": "Simulator top-up"},
            headers=self._headers(),
        )
        return _json_or_raise(response)


class BackendError(Exception):
    def __init__(self, status: int, body: Any) -> None:
        super().__init__(f"backend returned {status}")
        self.status = status
        self.body = body


def _json_or_raise(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        body = response.text
    if not response.is_success:
        raise BackendError(response.status_code, body)
    return body


bus = LogBus()
status = GatewayStatus(GATEWAY_STATUS_PORT)
camera = CameraRelay(bus)
esp32 = FakeEsp32(bus, status)
gateway = GatewayProcess(bus, esp32.port)
customer = CustomerClient()

MAX_FRAME_BYTES = 2_000_000


class Handler(BaseHTTPRequestHandler):
    server_version = "CabinetSim/2.0"

    def log_message(self, *_: Any) -> None:  # keep container logs for the gateway
        pass

    # --- routing ---------------------------------------------------------------------------

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path in {"/", "/index.html"}:
            return self._file(STATIC_DIR / "index.html", "text/html; charset=utf-8")
        if path == "/api/state":
            return self._json(
                {
                    "esp32": esp32.snapshot(),
                    "gateway": {
                        "running": gateway.running,
                        "started_at": gateway.started_at,
                        "status": status.latest,
                    },
                    "camera": {"live": camera.live, "fps_in": camera.fps()},
                    "config": {
                        "cabinet_code": CABINET_CODE,
                        "demo_email": DEMO_EMAIL,
                        "backend_docs_url": f"{BACKEND_PUBLIC_URL}/docs",
                        "vision_enabled": gateway.vision_enabled,
                        "catalog": CATALOG_PATH or "built-in demo catalog",
                    },
                }
            )
        if path == "/api/customer":
            return self._backend_call(customer.overview)
        if path == "/api/logs":
            return self._sse()
        if path == "/api/camera/stream.mjpg":
            return self._mjpeg()
        self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/api/camera/frame":
            return self._camera_frame()

        body = self._body()
        routes = {
            "/api/esp32/door": lambda: esp32.set_door(body.get("state", "")),
            "/api/esp32/items": lambda: esp32.move_items(body.get("sku", ""), int(body.get("delta", 0))),
            "/api/esp32/restock": esp32.restock,
            "/api/esp32/raw": lambda: esp32.send_raw(str(body.get("line", "")).strip()),
            "/api/esp32/noise": lambda: setattr(esp32, "noise_g", max(0.0, float(body.get("noise_g", 1.0)))),
            "/api/esp32/streaming": lambda: setattr(esp32, "streaming", bool(body.get("on", True))),
            "/api/esp32/weight-mode": lambda: esp32.set_weight_mode(str(body.get("mode", ""))),
            "/api/camera/stop": camera.stop,
            "/api/gateway/command": lambda: gateway.command(str(body.get("command", ""))),
            "/api/gateway/restart": gateway.restart,
            "/api/gateway/cart-source": lambda: gateway.set_cart_source(
                str(body.get("source", "")), bool((status.latest or {}).get("session"))
            ),
        }
        if path in routes:
            error = routes[path]()
            return self._json({"ok": not error, "error": error}, 409 if error else 200)

        if path == "/api/customer/login":
            return self._backend_call(customer.login)
        if path == "/api/customer/qr":
            return self._backend_call(customer.generate_qr)
        if path == "/api/customer/scan":
            # Generate a QR for the demo user and hand it to the gateway, as if scanned at the cabinet.
            def scan() -> dict[str, Any]:
                qr = customer.generate_qr()
                error = gateway.command(f"qr {qr['token']}")
                return {"qr": qr, "error": error}

            return self._backend_call(scan)
        if path == "/api/customer/release":
            return self._backend_call(lambda: customer.release_session(customer.overview()["session"]))
        if path == "/api/customer/pay":
            return self._backend_call(lambda: customer.pay(str(body.get("order_id", ""))))
        if path == "/api/customer/topup":
            return self._backend_call(lambda: customer.topup(float(body.get("amount", 100000))))
        self._json({"error": "not found"}, 404)

    # --- camera ----------------------------------------------------------------------------

    def _camera_frame(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        if not 0 < length <= MAX_FRAME_BYTES:
            return self._json({"error": "expected a JPEG body up to 2 MB"}, 400)
        camera.push(self.rfile.read(length))
        self._json({"ok": True})

    def _mjpeg(self) -> None:
        boundary = "frame"
        self.send_response(200)
        self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={boundary}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            for jpeg in camera.frames():
                self.wfile.write(
                    f"--{boundary}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpeg)}\r\n\r\n".encode()
                )
                self.wfile.write(jpeg)
                self.wfile.write(b"\r\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            return

    # --- helpers ---------------------------------------------------------------------------

    def _backend_call(self, fn: Any) -> None:
        try:
            self._json(fn())
        except BackendError as exc:
            self._json({"error": f"Backend returned {exc.status}", "detail": exc.body}, 502)
        except httpx.HTTPError as exc:
            self._json({"error": f"Backend unreachable: {exc}"}, 502)

    def _body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length))
        except ValueError:
            return {}

    def _json(self, payload: Any, status_code: int = 200) -> None:
        data = json.dumps(payload, default=str).encode()
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _file(self, path: Path, content_type: str) -> None:
        data = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _sse(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        seq = int(self.headers.get("Last-Event-ID") or 0)
        try:
            while True:
                lines = bus.since(seq, timeout=15)
                if not lines:
                    self.wfile.write(b": keepalive\n\n")
                for line in lines:
                    seq = line["seq"]
                    self.wfile.write(f"id: {seq}\ndata: {json.dumps(line)}\n\n".encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            return


def main() -> None:
    bus.publish("sim", f"fake ESP32 on {esp32.port}; backend {BACKEND_API}; catalog {CATALOG_PATH or 'built-in'}")
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    server.daemon_threads = True
    # The gateway's camera connects to this server's MJPEG stream, so serve before starting it.
    threading.Thread(target=server.serve_forever, name="http", daemon=True).start()
    bus.publish("sim", f"UI listening on port {PORT}")
    esp32.start()
    status.start()
    gateway.start()
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        gateway.stop()
        server.shutdown()


if __name__ == "__main__":
    main()
