from __future__ import annotations

import logging
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from models import AiObservation
from product_motion_tracker import MotionDetection, ProductMotionTracker
from vision_preview import VisionPreviewServer


logger = logging.getLogger(__name__)


class AiObservationStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._latest: AiObservation | None = None
        self._history: deque[AiObservation] = deque(maxlen=120)

    def update(self, observation: AiObservation) -> None:
        with self._lock:
            self._latest = observation
            self._history.append(observation)

    def latest(self, max_age_seconds: float) -> AiObservation | None:
        with self._lock:
            observation = self._latest
        if observation is None:
            return None
        if time.monotonic() - observation.observed_at_monotonic > max_age_seconds:
            return None
        return observation

    def recent(self, max_age_seconds: float) -> list[AiObservation]:
        cutoff = time.monotonic() - max_age_seconds
        with self._lock:
            return [
                observation
                for observation in self._history
                if observation.observed_at_monotonic >= cutoff
            ]

    def consume(self, observation: AiObservation) -> None:
        with self._lock:
            if self._latest == observation:
                self._latest = None
            try:
                self._history.remove(observation)
            except ValueError:
                pass

    def clear(self) -> None:
        with self._lock:
            self._latest = None
            self._history.clear()


class VisionRunner:
    def __init__(
        self,
        *,
        model_path: str,
        camera_device: int,
        confidence_threshold: float,
        stable_frames: int,
        store: AiObservationStore,
        preview_enabled: bool = False,
        preview_host: str = "0.0.0.0",
        preview_port: int = 8765,
        motion_tracker: ProductMotionTracker | None = None,
        latest_frame_capture_enabled: bool = False,
        motion_shadow_mode: bool = True,
    ) -> None:
        self._model_path = str(Path(model_path).expanduser())
        self._camera_device = camera_device
        self._confidence_threshold = confidence_threshold
        self._stable_frames = max(1, stable_frames)
        self._store = store
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._candidate_label: str | None = None
        self._candidate_frames = 0
        self._motion_tracker = motion_tracker
        self._latest_frame_capture_enabled = latest_frame_capture_enabled
        self._motion_shadow_mode = motion_shadow_mode
        self._preview = (
            VisionPreviewServer(
                host=preview_host,
                port=preview_port,
                confidence_threshold=confidence_threshold,
            )
            if preview_enabled
            else None
        )

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        if self._preview:
            self._preview.start()
        self._thread = threading.Thread(
            target=self._run,
            name="edge-impulse-vision",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=5.0)
        if self._preview:
            self._preview.stop()

    def _run(self) -> None:
        try:
            from edge_impulse_linux.image import ImageImpulseRunner
        except ImportError:
            logger.exception(
                "AI fusion requires edge_impulse_linux. Install pi_gateway/requirements-ai.txt."
            )
            return

        model_path = Path(self._model_path)
        if not model_path.is_file():
            logger.error("AI model file not found: %s", model_path)
            return

        logger.info(
            "Starting Edge Impulse vision | model=%s | camera=%d",
            model_path,
            self._camera_device,
        )

        try:
            with ImageImpulseRunner(str(model_path)) as runner:
                model_info = runner.init()
                parameters = model_info.get("model_parameters", {})
                labels = parameters.get("labels", [])
                logger.info(
                    "Edge Impulse ready | labels=%s | input=%sx%s | tracking=%s | "
                    "shadow=%s | latest_frame=%s",
                    labels,
                    parameters.get("image_input_width", "unknown"),
                    parameters.get("image_input_height", "unknown"),
                    self._motion_tracker is not None,
                    self._motion_shadow_mode,
                    self._latest_frame_capture_enabled,
                )

                if self._latest_frame_capture_enabled:
                    self._run_latest_frames(runner)
                else:
                    for image in runner.get_frames(self._camera_device):
                        if self._stop_event.is_set():
                            break
                        self._process_frame(
                            runner,
                            image,
                            captured_at_monotonic=time.monotonic(),
                        )
        except Exception:
            logger.exception("Edge Impulse vision runner stopped unexpectedly")

    def _run_latest_frames(self, runner: Any) -> None:
        capture = _LatestFrameCapture(self._camera_device)
        capture.start()
        try:
            last_sequence = 0
            while not self._stop_event.is_set():
                sample = capture.latest_after(last_sequence, timeout_seconds=0.5)
                if sample is None:
                    continue
                last_sequence, captured_at, image = sample
                self._process_frame(
                    runner,
                    image,
                    captured_at_monotonic=captured_at,
                )
        finally:
            capture.stop()

    def _process_frame(
        self,
        runner: Any,
        image: Any,
        *,
        captured_at_monotonic: float,
    ) -> None:
        features, cropped_image = runner.get_features_from_image(image)
        result = runner.classify(features)
        height, width = cropped_image.shape[:2]
        self._handle_result(
            result,
            frame_size=(int(width), int(height)),
            observed_at_monotonic=captured_at_monotonic,
        )
        if self._preview:
            overlay = self._motion_tracker.overlay() if self._motion_tracker else None
            self._preview.publish(cropped_image, result, overlay=overlay)

    def _handle_result(
        self,
        result: dict[str, Any],
        *,
        frame_size: tuple[int, int] | None = None,
        observed_at_monotonic: float | None = None,
    ) -> None:
        payload = result.get("result", {})
        observed_at = (
            observed_at_monotonic
            if observed_at_monotonic is not None
            else time.monotonic()
        )

        if self._motion_tracker is not None:
            if frame_size is None:
                raise ValueError("frame_size is required when motion tracking is enabled")
            detections = [
                MotionDetection(
                    label=str(box["label"]).strip().lower(),
                    confidence=float(box["value"]),
                    bbox={
                        key: int(box.get(key, 0))
                        for key in ("x", "y", "width", "height")
                    },
                )
                for box in payload.get("bounding_boxes", []) or []
                if float(box.get("value", 0.0)) >= self._confidence_threshold
                and str(box.get("label", "")).strip()
            ]
            events = self._motion_tracker.update(
                detections,
                frame_width=frame_size[0],
                frame_height=frame_size[1],
                observed_at_monotonic=observed_at,
            )
            for event in events:
                logger.info(
                    "AI motion event | id=%s | direction=%s | track=%d | label=%s | "
                    "confidence=%.3f | confirmed=%s | reason=%s",
                    event.event_id,
                    event.direction,
                    event.track_id,
                    event.label,
                    event.confidence,
                    event.confirmed,
                    event.reason,
                )
                if self._motion_shadow_mode:
                    continue
                self._store.update(
                    AiObservation(
                        label=event.label or "__uncertain__",
                        confidence=event.confidence,
                        observed_at_monotonic=event.observed_at_monotonic,
                        consecutive_frames=1,
                        bounding_box=event.bounding_box,
                        motion_direction=event.direction,
                        motion_event_id=event.event_id,
                        track_id=event.track_id,
                        motion_confirmed=event.confirmed,
                    )
                )
            return

        candidate = self._best_bounding_box(payload.get("bounding_boxes", []))
        if candidate is None:
            candidate = self._best_classification(payload.get("classification", {}))

        if candidate is None:
            self._candidate_label = None
            self._candidate_frames = 0
            return

        label, confidence, bounding_box = candidate
        if label == self._candidate_label:
            self._candidate_frames += 1
        else:
            self._candidate_label = label
            self._candidate_frames = 1

        if self._candidate_frames < self._stable_frames:
            return

        observation = AiObservation(
            label=label,
            confidence=confidence,
            observed_at_monotonic=observed_at,
            consecutive_frames=self._candidate_frames,
            bounding_box=bounding_box,
        )
        self._store.update(observation)
        logger.debug(
            "AI stable | label=%s | confidence=%.3f | frames=%d | box=%s",
            label,
            confidence,
            self._candidate_frames,
            bounding_box,
        )

    def _best_bounding_box(
        self,
        boxes: list[dict[str, Any]],
    ) -> tuple[str, float, dict[str, int] | None] | None:
        valid = [
            box
            for box in boxes
            if float(box.get("value", 0.0)) >= self._confidence_threshold
            and str(box.get("label", "")).strip()
        ]
        if not valid:
            return None
        box = max(valid, key=lambda item: float(item["value"]))
        bounding_box = {
            key: int(box.get(key, 0))
            for key in ("x", "y", "width", "height")
        }
        return str(box["label"]).strip().lower(), float(box["value"]), bounding_box

    def _best_classification(
        self,
        scores: dict[str, Any],
    ) -> tuple[str, float, dict[str, int] | None] | None:
        if not scores:
            return None
        label, raw_score = max(scores.items(), key=lambda item: float(item[1]))
        confidence = float(raw_score)
        if confidence < self._confidence_threshold:
            return None
        return str(label).strip().lower(), confidence, None


class _LatestFrameCapture:
    """Continuously replace one frame so inference never drains a stale FIFO."""

    def __init__(self, camera_device: int) -> None:
        self._camera_device = camera_device
        self._condition = threading.Condition()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._capture: Any = None
        self._sequence = 0
        self._latest: tuple[int, float, Any] | None = None

    def start(self) -> None:
        import cv2

        self._capture = cv2.VideoCapture(self._camera_device)
        self._capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        if not self._capture.isOpened():
            self._capture.release()
            self._capture = None
            raise RuntimeError(f"Cannot open camera index {self._camera_device}")
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._capture_loop,
            name="latest-camera-frame",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        capture = self._capture
        if capture is not None:
            capture.release()
        with self._condition:
            self._condition.notify_all()
        if self._thread:
            self._thread.join(timeout=2.0)
        self._capture = None

    def latest_after(
        self,
        sequence: int,
        *,
        timeout_seconds: float,
    ) -> tuple[int, float, Any] | None:
        deadline = time.monotonic() + timeout_seconds
        with self._condition:
            while not self._stop_event.is_set():
                if self._latest is not None and self._latest[0] > sequence:
                    frame_sequence, captured_at, image = self._latest
                    return frame_sequence, captured_at, image.copy()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._condition.wait(timeout=remaining)
        return None

    def _capture_loop(self) -> None:
        while not self._stop_event.is_set():
            capture = self._capture
            if capture is None:
                return
            ok, image = capture.read()
            if not ok:
                if self._stop_event.wait(0.05):
                    return
                continue
            with self._condition:
                self._sequence += 1
                self._latest = (self._sequence, time.monotonic(), image)
                self._condition.notify_all()
