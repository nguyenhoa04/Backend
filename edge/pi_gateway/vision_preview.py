from __future__ import annotations

import json
import logging
import threading
import time
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


logger = logging.getLogger(__name__)


_DASHBOARD_HTML = """<!doctype html>
<html lang="vi">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>AI Detection Preview</title>
  <style>
    :root { color-scheme: dark; font-family: system-ui, sans-serif; }
    body { margin: 0; background: #0b1020; color: #edf2ff; }
    main { width: min(1050px, 94vw); margin: 24px auto; }
    h1 { margin: 0 0 6px; font-size: clamp(24px, 4vw, 38px); }
    .hint { color: #aeb9d4; margin: 0 0 18px; }
    .grid { display: grid; grid-template-columns: minmax(0, 2fr) minmax(240px, 1fr); gap: 18px; }
    .panel { background: #141b30; border: 1px solid #26314f; border-radius: 16px; padding: 14px; }
    img { display: block; width: 100%; min-height: 240px; object-fit: contain; background: #050812; border-radius: 10px; }
    .value { font-size: 28px; font-weight: 750; overflow-wrap: anywhere; }
    .label { color: #9ba8c8; margin-top: 18px; }
    .ok { color: #40e096; } .low { color: #ffb84d; }
    #boxes { margin: 8px 0 0; padding-left: 20px; color: #cad3ea; }
    @media (max-width: 760px) { .grid { grid-template-columns: 1fr; } }
  </style>
</head>
<body><main>
  <h1>AI Detection Preview</h1>
  <p class="hint">Video trực tiếp từ camera mà Edge Impulse đang sử dụng.</p>
  <section class="grid">
    <div class="panel"><img src="/stream.mjpg" alt="Luồng camera AI"></div>
    <div class="panel">
      <div class="label">Nhãn tốt nhất</div><div id="label" class="value">Đang chờ...</div>
      <div class="label">Confidence</div><div id="confidence" class="value">-</div>
      <div class="label">Ngưỡng chấp nhận</div><div id="threshold" class="value">-</div>
      <div class="label">Cập nhật</div><div id="updated">-</div>
      <div class="label">Bounding boxes</div><ul id="boxes"><li>Chưa có detection</li></ul>
    </div>
  </section>
</main>
<script>
async function refresh() {
  try {
    const r = await fetch('/status.json', {cache: 'no-store'});
    const s = await r.json();
    const label = document.getElementById('label');
    label.textContent = s.label || 'Không phát hiện';
    label.className = 'value ' + (s.accepted ? 'ok' : 'low');
    document.getElementById('confidence').textContent = s.confidence == null ? '-' : (s.confidence * 100).toFixed(1) + '%';
    document.getElementById('threshold').textContent = (s.threshold * 100).toFixed(1) + '%';
    document.getElementById('updated').textContent = s.updated_at || 'Đang chờ frame đầu tiên';
    const boxes = document.getElementById('boxes');
    boxes.replaceChildren(...(s.boxes.length ? s.boxes : [{label: 'Chưa có detection', value: null}]).map(b => {
      const li = document.createElement('li');
      li.textContent = b.value == null ? b.label : `${b.label}: ${(b.value * 100).toFixed(1)}%`;
      return li;
    }));
  } catch (_) {}
}
refresh(); setInterval(refresh, 350);
</script></body></html>"""


class _PreviewHttpServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class VisionPreviewServer:
    def __init__(self, *, host: str, port: int, confidence_threshold: float) -> None:
        self._host = host
        self._port = port
        self._confidence_threshold = confidence_threshold
        self._condition = threading.Condition()
        self._sequence = 0
        self._jpeg: bytes | None = None
        self._status: dict[str, Any] = {
            "label": None,
            "confidence": None,
            "accepted": False,
            "threshold": confidence_threshold,
            "updated_at": None,
            "boxes": [],
        }
        self._server: _PreviewHttpServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        if self._server is not None:
            return int(self._server.server_address[1])
        return self._port

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        try:
            self._server = _PreviewHttpServer(
                (self._host, self._port), self._make_handler()
            )
        except OSError:
            logger.exception(
                "Cannot start AI preview on %s:%d", self._host, self._port
            )
            return
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="ai-preview-http",
            daemon=True,
        )
        self._thread.start()
        logger.info(
            "AI preview ready | open http://<PI_IP>:%d in a browser", self.port
        )

    def stop(self) -> None:
        server = self._server
        if server is None:
            return
        server.shutdown()
        server.server_close()
        with self._condition:
            self._condition.notify_all()
        if self._thread:
            self._thread.join(timeout=2.0)
        self._server = None
        self._thread = None

    def publish(
        self,
        image: Any,
        result: dict[str, Any],
        *,
        overlay: dict[str, Any] | None = None,
    ) -> None:
        try:
            import cv2
            import numpy as np

            frame = np.asarray(image)
            if frame.ndim != 3 or frame.shape[2] not in (3, 4):
                logger.warning("Skipping AI preview frame with shape=%s", frame.shape)
                return
            if frame.dtype != np.uint8:
                frame = np.clip(frame, 0, 255).astype(np.uint8)
            if frame.shape[2] == 4:
                display = cv2.cvtColor(frame, cv2.COLOR_RGBA2BGR)
            else:
                display = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)

            status = self._status_from_result(result)
            if overlay:
                height, width = display.shape[:2]
                for key, color in (
                    ("visible_roi", (255, 170, 40)),
                    ("gate_roi", (0, 215, 255)),
                ):
                    raw_points = overlay.get(key) or []
                    if len(raw_points) >= 3:
                        points = np.asarray(
                            [
                                [int(x * width), int(y * height)]
                                for x, y in raw_points
                            ],
                            dtype=np.int32,
                        )
                        cv2.polylines(display, [points], True, color, 2)
                        cv2.putText(
                            display,
                            "ROI" if key == "visible_roi" else "GATE",
                            tuple(points[0]),
                            cv2.FONT_HERSHEY_SIMPLEX,
                            0.55,
                            color,
                            2,
                            cv2.LINE_AA,
                        )
                for track in overlay.get("tracks", []):
                    box = track["bbox"]
                    x, y = int(box["x"]), int(box["y"])
                    text = (
                        f"T{track['track_id']} {track.get('label') or '?'} "
                        f"{track.get('zone', '?')}"
                    )
                    cv2.putText(
                        display,
                        text,
                        (max(0, x), max(18, y + int(box["height"]) + 18)),
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.48,
                        (255, 255, 255),
                        2,
                        cv2.LINE_AA,
                    )
            for box in status["boxes"]:
                x, y = int(box["x"]), int(box["y"])
                width, height = int(box["width"]), int(box["height"])
                accepted = float(box["value"]) >= self._confidence_threshold
                color = (80, 220, 110) if accepted else (0, 170, 255)
                cv2.rectangle(display, (x, y), (x + width, y + height), color, 2)
                text = f"{box['label']} {float(box['value']) * 100:.1f}%"
                cv2.putText(
                    display,
                    text,
                    (max(0, x), max(18, y - 7)),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    color,
                    2,
                    cv2.LINE_AA,
                )
            if not status["boxes"] and status["label"]:
                color = (80, 220, 110) if status["accepted"] else (0, 170, 255)
                cv2.putText(
                    display,
                    f"{status['label']} {float(status['confidence']) * 100:.1f}%",
                    (10, 28),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.7,
                    color,
                    2,
                    cv2.LINE_AA,
                )

            encoded, jpeg = cv2.imencode(
                ".jpg", display, [int(cv2.IMWRITE_JPEG_QUALITY), 82]
            )
            if not encoded:
                return
            with self._condition:
                self._jpeg = jpeg.tobytes()
                self._status = status
                self._sequence += 1
                self._condition.notify_all()
        except Exception:
            logger.exception("Failed to publish AI preview frame")

    def status(self) -> dict[str, Any]:
        with self._condition:
            return deepcopy(self._status)

    def _status_from_result(self, result: dict[str, Any]) -> dict[str, Any]:
        payload = result.get("result", {})
        boxes = []
        for raw in payload.get("bounding_boxes", []) or []:
            label = str(raw.get("label", "")).strip().lower()
            if not label:
                continue
            boxes.append(
                {
                    "label": label,
                    "value": float(raw.get("value", 0.0)),
                    "x": int(raw.get("x", 0)),
                    "y": int(raw.get("y", 0)),
                    "width": int(raw.get("width", 0)),
                    "height": int(raw.get("height", 0)),
                }
            )
        best: dict[str, Any] | None = max(
            boxes, key=lambda item: item["value"], default=None
        )
        if best is None:
            scores = payload.get("classification", {}) or {}
            if scores:
                label, value = max(scores.items(), key=lambda item: float(item[1]))
                best = {"label": str(label).strip().lower(), "value": float(value)}
        confidence = None if best is None else float(best["value"])
        return {
            "label": None if best is None else best["label"],
            "confidence": confidence,
            "accepted": confidence is not None
            and confidence >= self._confidence_threshold,
            "threshold": self._confidence_threshold,
            "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "boxes": sorted(boxes, key=lambda item: item["value"], reverse=True),
        }

    def _wait_for_jpeg(self, previous_sequence: int) -> tuple[int, bytes | None]:
        with self._condition:
            self._condition.wait_for(
                lambda: self._sequence != previous_sequence, timeout=5.0
            )
            return self._sequence, self._jpeg

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        preview = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:  # noqa: N802
                path = self.path.split("?", 1)[0]
                if path == "/":
                    body = _DASHBOARD_HTML.encode("utf-8")
                    self._send_headers("text/html; charset=utf-8", len(body))
                    self.wfile.write(body)
                elif path == "/status.json":
                    body = json.dumps(preview.status()).encode("utf-8")
                    self._send_headers("application/json", len(body))
                    self.wfile.write(body)
                elif path == "/stream.mjpg":
                    self._stream()
                elif path == "/health":
                    body = b'{"status":"healthy"}'
                    self._send_headers("application/json", len(body))
                    self.wfile.write(body)
                else:
                    self.send_error(404)

            def _send_headers(self, content_type: str, length: int) -> None:
                self.send_response(200)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(length))
                self.send_header("Cache-Control", "no-store, no-cache")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()

            def _stream(self) -> None:
                self.send_response(200)
                self.send_header(
                    "Content-Type", "multipart/x-mixed-replace; boundary=frame"
                )
                self.send_header("Cache-Control", "no-store, no-cache")
                self.end_headers()
                sequence = -1
                try:
                    while preview._server is not None:
                        sequence, jpeg = preview._wait_for_jpeg(sequence)
                        if jpeg is None:
                            continue
                        self.wfile.write(b"--frame\r\n")
                        self.wfile.write(b"Content-Type: image/jpeg\r\n")
                        self.wfile.write(
                            f"Content-Length: {len(jpeg)}\r\n\r\n".encode("ascii")
                        )
                        self.wfile.write(jpeg)
                        self.wfile.write(b"\r\n")
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return

            def log_message(self, _format: str, *args: Any) -> None:
                return

        return Handler
