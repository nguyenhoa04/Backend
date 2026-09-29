"""Real-time camera inference with an Edge Impulse .eim model (e.g. drink_v2.eim).

Design for a Raspberry Pi, where one frame of the model costs hundreds of ms:
- LatestFrameCamera grabs continuously on its own thread and keeps only the newest frame,
  so inference never runs on a stale, buffered image.
- VisionService runs inference on its own thread, only while activated (session / door open),
  capped at max_fps, and skips frames it has already seen. The UART/weight loop never waits on it.
- Counts per label are smoothed with a median over the last few frames, so a single missed
  box does not look like a product being taken.
- Every stage is timed (frame age, preprocess, DSP, inference) for tuning on the device.

opencv-python-headless and edge_impulse_linux are optional: only needed when VISION_ENABLED=true.
"""

from __future__ import annotations

import logging
import statistics
import threading
import time
from collections import Counter, deque
from dataclasses import dataclass, field
from typing import Any, Protocol


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Detection:
    """One bounding box, in model-input pixel coordinates."""

    label: str
    score: float
    x: int
    y: int
    width: int
    height: int


@dataclass(frozen=True)
class VisionResult:
    frame_index: int
    captured_at: float
    detections: tuple[Detection, ...]
    counts: dict[str, int]
    timing_ms: dict[str, float] = field(default_factory=dict)
    # Capture time of the oldest frame behind the smoothed counts. Counts only describe a
    # settled shelf if this is after the moment the shelf settled.
    window_started_at: float = 0.0
    frame_width: int = 0
    frame_height: int = 0


class FrameSource(Protocol):
    def start(self) -> None: ...
    def read_latest(self) -> tuple[Any, float, int] | None: ...
    def stop(self) -> None: ...


class Classifier(Protocol):
    labels: list[str]

    def start(self) -> None: ...
    def classify(self, frame: Any) -> tuple[list[Detection], dict[str, float]]: ...
    def stop(self) -> None: ...


class LatestFrameCamera:
    """OpenCV camera that always holds only the most recent frame (RGB).

    `source` is a device index (0 = /dev/video0) or a URL such as an MJPEG/RTSP stream.
    The capture is opened on the grabber thread and reopened after repeated read failures,
    so an unplugged USB camera or a restarted stream recovers without restarting the gateway.
    """

    REOPEN_AFTER_FAILURES = 20
    REOPEN_DELAY_SECONDS = 2.0

    def __init__(self, source: int | str = 0, width: int = 640, height: int = 480) -> None:
        self._source = source
        self._width = width
        self._height = height
        self._lock = threading.Lock()
        self._frame: tuple[Any, float, int] | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.connected = False

    def start(self) -> None:
        import cv2  # noqa: F401 - fail fast if the optional dependency is missing

        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="camera", daemon=True)
        self._thread.start()

    def read_latest(self) -> tuple[Any, float, int] | None:
        with self._lock:
            return self._frame

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)

    def _open(self):
        import cv2

        capture = cv2.VideoCapture(self._source)
        if isinstance(self._source, int):
            # Ask the driver for a small frame close to the model input, and a 1-frame buffer.
            capture.set(cv2.CAP_PROP_FRAME_WIDTH, self._width)
            capture.set(cv2.CAP_PROP_FRAME_HEIGHT, self._height)
        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return capture

    def _run(self) -> None:
        import cv2

        index = 0
        capture = None
        failures = 0
        while not self._stop.is_set():
            if capture is None or not capture.isOpened():
                capture = self._open()
                if not capture.isOpened():
                    if self.connected or index == 0:
                        logger.warning("Camera %s not available, retrying", self._source)
                    self.connected = False
                    self._stop.wait(self.REOPEN_DELAY_SECONDS)
                    continue
                logger.info("Camera %s opened", self._source)
                self.connected = True
                failures = 0

            ok, frame_bgr = capture.read()
            if not ok:
                failures += 1
                if failures >= self.REOPEN_AFTER_FAILURES:
                    logger.warning("Camera %s stopped delivering frames, reopening", self._source)
                    capture.release()
                    capture = None
                    self.connected = False
                    self._stop.wait(self.REOPEN_DELAY_SECONDS)
                else:
                    time.sleep(0.05)
                continue

            failures = 0
            index += 1
            frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            with self._lock:
                self._frame = (frame_rgb, time.monotonic(), index)

        if capture is not None:
            capture.release()


class EimClassifier:
    """Runs an Edge Impulse Linux .eim model (object detection) through the official SDK.

    Fast path: when the .eim exposes a shared-memory input buffer (drink_v2.eim does), features
    are packed with numpy and copied straight into it. The SDK's own helper builds a Python list
    of width*height ints per frame first, which is ~12x slower for a 320x320 input.
    """

    def __init__(self, model_path: str) -> None:
        self._model_path = model_path
        self._runner = None
        self._width = 0
        self._height = 0
        self._resize_mode = "squash"
        self._grayscale = False
        self.labels: list[str] = []
        self.model_info: dict[str, Any] = {}

    @property
    def input_size(self) -> tuple[int, int]:
        return self._width, self._height

    @property
    def resize_mode(self) -> str:
        return self._resize_mode

    @property
    def uses_fast_path(self) -> bool:
        return getattr(self._runner, "_input_shm", None) is not None and not self._grayscale

    def start(self) -> None:
        from edge_impulse_linux.image import ImageImpulseRunner  # optional dependency

        self._runner = ImageImpulseRunner(self._model_path)
        self.model_info = self._runner.init()
        params = self.model_info.get("model_parameters", {})
        self.labels = list(params.get("labels", []))
        self._width = int(params.get("image_input_width", 0))
        self._height = int(params.get("image_input_height", 0))
        self._grayscale = params.get("image_channel_count") == 1
        mode = params.get("image_resize_mode", "not-reported")
        self._resize_mode = "squash" if mode in ("", "not-reported") else mode
        logger.info(
            "Loaded %s | %s | input %dx%d | resize=%s | shared-memory input=%s | labels=%s",
            self._model_path,
            params.get("model_type"),
            self._width,
            self._height,
            self._resize_mode,
            self.uses_fast_path,
            self.labels,
        )

    def classify(self, frame: Any) -> tuple[list[Detection], dict[str, float]]:
        assert self._runner is not None, "call start() first"
        started = time.perf_counter()
        features = self._features(frame)
        preprocess_ms = (time.perf_counter() - started) * 1000

        response = self._runner.classify(features)
        timing = response.get("timing", {})
        # Box coordinates are in the model's input space (the cropped, resized image).
        detections = [
            Detection(
                label=box["label"],
                score=float(box["value"]),
                x=int(box["x"]),
                y=int(box["y"]),
                width=int(box["width"]),
                height=int(box["height"]),
            )
            for box in response.get("result", {}).get("bounding_boxes", [])
        ]
        return detections, {
            "preprocess": preprocess_ms,
            "dsp": float(timing.get("dsp", 0.0)),
            "inference": float(timing.get("classification", 0.0)),
        }

    def _features(self, frame: Any):
        if not self.uses_fast_path:
            get_features = getattr(self._runner, "get_features_from_image_auto_studio_settings", None) or getattr(
                self._runner, "get_features_from_image"
            )
            features, _resized = get_features(frame)
            return features
        return pack_rgb_features(resize_for_model(frame, self._width, self._height, self._resize_mode))

    def stop(self) -> None:
        if self._runner is not None:
            self._runner.stop()


def resize_for_model(frame: Any, width: int, height: int, mode: str) -> Any:
    """Crop/resize exactly like edge_impulse_linux.image.get_features_from_image_with_studio_mode."""
    import cv2
    from edge_impulse_linux.image import resize_image, resize_with_letterbox

    if mode == "fit-shortest":
        rows, cols = frame.shape[:2]
        aspect_ratio = width / height
        if cols / rows > aspect_ratio:
            new_width = int(rows * aspect_ratio)
            offset = (cols - new_width) // 2
            frame = frame[:, offset : offset + new_width]
        else:
            new_height = int(cols / aspect_ratio)
            offset = (rows - new_height) // 2
            frame = frame[offset : offset + new_height, :]
        return cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
    if mode == "fit-longest":
        return resize_with_letterbox(frame, width, height)
    if mode == "squash":
        return resize_image(frame, (width, height))
    raise ValueError(f"Unsupported resize mode: {mode}")


def pack_rgb_features(image: Any) -> Any:
    """RGB uint8 image -> flat float32 array of (R << 16) | (G << 8) | B, the .eim input format."""
    import numpy as np

    pixels = image.astype(np.uint32)
    packed = (pixels[..., 0] << 16) | (pixels[..., 1] << 8) | pixels[..., 2]
    return packed.ravel().astype(np.float32)


class VisionService:
    def __init__(
        self,
        classifier: Classifier,
        source: FrameSource,
        *,
        min_score: float = 0.5,
        max_fps: float = 5.0,
        smoothing_frames: int = 3,
        stats_log_every: int = 50,
    ) -> None:
        self._classifier = classifier
        self._source = source
        self._min_score = min_score
        self._min_interval = 1.0 / max_fps if max_fps > 0 else 0.0
        self._history: deque[Counter[str]] = deque(maxlen=max(1, smoothing_frames))
        self._history_captured_at: deque[float] = deque(maxlen=max(1, smoothing_frames))
        self._stats_log_every = stats_log_every
        self._active = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._latest: VisionResult | None = None
        self._timings: deque[dict[str, float]] = deque(maxlen=200)
        self._finished_at: deque[float] = deque(maxlen=200)
        self._thread: threading.Thread | None = None
        self._frames_done = 0

    def start(self) -> None:
        self._classifier.start()
        self._source.start()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="vision", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._active.set()  # wake the worker so it can exit
        if self._thread:
            self._thread.join(timeout=2.0)
        self._source.stop()
        self._classifier.stop()

    def set_active(self, active: bool) -> None:
        if active and not self._active.is_set():
            self._history.clear()
            self._history_captured_at.clear()
            logger.info("Vision active")
        elif not active and self._active.is_set():
            logger.info("Vision idle")
        if active:
            self._active.set()
        else:
            self._active.clear()

    @property
    def is_active(self) -> bool:
        return self._active.is_set()

    def describe(self) -> dict[str, Any]:
        """Model and camera facts for status pages."""
        width, height = getattr(self._classifier, "input_size", (0, 0))
        return {
            "labels": list(getattr(self._classifier, "labels", [])),
            "input_width": width,
            "input_height": height,
            "resize_mode": getattr(self._classifier, "resize_mode", None),
            "shared_memory": bool(getattr(self._classifier, "uses_fast_path", False)),
            "camera_connected": getattr(self._source, "connected", None),
        }

    def latest(self) -> VisionResult | None:
        with self._lock:
            return self._latest

    def stats(self) -> dict[str, float]:
        """p50/p95 per stage over recent frames, plus effective FPS."""
        with self._lock:
            samples = list(self._timings)
            finished = list(self._finished_at)
        if not samples:
            return {}
        result: dict[str, float] = {"frames": float(len(samples))}
        for key in samples[0]:
            values = sorted(sample[key] for sample in samples)
            result[f"{key}_p50_ms"] = round(statistics.median(values), 1)
            result[f"{key}_p95_ms"] = round(values[min(len(values) - 1, int(len(values) * 0.95))], 1)
        elapsed = finished[-1] - finished[0] if len(finished) > 1 else 0.0
        result["fps"] = round((len(finished) - 1) / elapsed, 2) if elapsed > 0 else 0.0
        return result

    def process_once(self, last_frame_index: int = -1) -> int:
        """Classify the newest frame if it is new. Returns its index (or last_frame_index if skipped)."""
        item = self._source.read_latest()
        if item is None:
            return last_frame_index
        frame, captured_at, frame_index = item
        if frame_index == last_frame_index:
            return last_frame_index

        started = time.monotonic()
        detections, timing = self._classifier.classify(frame)
        finished = time.monotonic()

        kept = tuple(d for d in detections if d.score >= self._min_score)
        self._history.append(Counter(d.label for d in kept))
        self._history_captured_at.append(captured_at)
        counts = self._smoothed_counts()
        timing = {
            "frame_age": (started - captured_at) * 1000,
            **timing,
            "total": (finished - captured_at) * 1000,
        }
        with self._lock:
            self._latest = VisionResult(
                frame_index,
                captured_at,
                kept,
                counts,
                timing,
                window_started_at=self._history_captured_at[0],
                frame_width=int(getattr(frame, "shape", (0, 0))[1]),
                frame_height=int(getattr(frame, "shape", (0, 0))[0]),
            )
            self._timings.append(timing)
            self._finished_at.append(finished)
        self._frames_done += 1
        if self._stats_log_every and self._frames_done % self._stats_log_every == 0:
            logger.info("Vision stats | %s", self.stats())
        return frame_index

    def _smoothed_counts(self) -> dict[str, int]:
        labels = set().union(*self._history)
        counts = {}
        for label in labels:
            median = statistics.median_low([frame_counts.get(label, 0) for frame_counts in self._history])
            if median:
                counts[label] = median
        return counts

    def _run(self) -> None:
        last_index = -1
        next_allowed = 0.0
        while not self._stop.is_set():
            if not self._active.wait(timeout=0.5):
                continue
            now = time.monotonic()
            if now < next_allowed:
                time.sleep(next_allowed - now)
                continue
            try:
                new_index = self.process_once(last_index)
            except Exception:  # noqa: BLE001 - keep the worker alive; log and back off
                logger.exception("Vision inference failed")
                time.sleep(1.0)
                continue
            if new_index == last_index:
                time.sleep(0.005)  # no new frame yet
                continue
            last_index = new_index
            next_allowed = time.monotonic() + self._min_interval


def diff_counts(before: dict[str, int], after: dict[str, int]) -> dict[str, int]:
    """Items that disappeared from view (positive) or appeared (negative), by label."""
    labels = set(before) | set(after)
    return {label: before.get(label, 0) - after.get(label, 0) for label in sorted(labels) if before.get(label, 0) != after.get(label, 0)}


def box_to_frame(
    detection: Detection,
    frame_width: int,
    frame_height: int,
    model_width: int,
    model_height: int,
    resize_mode: str,
) -> tuple[int, int, int, int]:
    """Map a box from model-input pixels back to camera-frame pixels (inverse of resize_for_model)."""
    x, y, w, h = detection.x, detection.y, detection.width, detection.height
    if resize_mode == "fit-shortest":
        aspect_ratio = model_width / model_height
        if frame_width / frame_height > aspect_ratio:
            crop_w, crop_h = int(frame_height * aspect_ratio), frame_height
        else:
            crop_w, crop_h = frame_width, int(frame_width / aspect_ratio)
        offset_x, offset_y = (frame_width - crop_w) // 2, (frame_height - crop_h) // 2
        sx, sy = crop_w / model_width, crop_h / model_height
        fx, fy, fw, fh = offset_x + x * sx, offset_y + y * sy, w * sx, h * sy
    elif resize_mode == "fit-longest":
        scale = min(model_width / frame_width, model_height / frame_height)
        pad_x = (model_width - int(frame_width * scale)) // 2
        pad_y = (model_height - int(frame_height * scale)) // 2
        fx, fy, fw, fh = (x - pad_x) / scale, (y - pad_y) / scale, w / scale, h / scale
    elif resize_mode == "squash":
        sx, sy = frame_width / model_width, frame_height / model_height
        fx, fy, fw, fh = x * sx, y * sy, w * sx, h * sy
    else:
        raise ValueError(f"Unsupported resize mode: {resize_mode}")

    left, top = max(0, round(fx)), max(0, round(fy))
    right, bottom = min(frame_width, round(fx + fw)), min(frame_height, round(fy + fh))
    return left, top, max(0, right - left), max(0, bottom - top)
