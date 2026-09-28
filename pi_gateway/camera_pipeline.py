from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Any


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CapturedFrame:
    frame_seq: int
    capture_timestamp_monotonic: float
    image: Any


class LatestFrameBuffer:
    """Thread-safe single-slot buffer; publishing a frame replaces the prior one."""

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._latest: CapturedFrame | None = None
        self._closed = False

    def publish(self, frame: CapturedFrame) -> None:
        with self._condition:
            if self._closed:
                return
            self._latest = frame
            self._condition.notify_all()

    def latest_after(
        self,
        frame_seq: int,
        *,
        timeout_seconds: float,
        copy_image: bool = False,
    ) -> CapturedFrame | None:
        deadline = time.monotonic() + timeout_seconds
        with self._condition:
            while not self._closed:
                if self._latest is not None and self._latest.frame_seq > frame_seq:
                    frame = self._latest
                    image = frame.image.copy() if copy_image else frame.image
                    return CapturedFrame(
                        frame_seq=frame.frame_seq,
                        capture_timestamp_monotonic=frame.capture_timestamp_monotonic,
                        image=image,
                    )
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._condition.wait(timeout=remaining)
        return None

    def close(self) -> None:
        with self._condition:
            self._closed = True
            self._condition.notify_all()


class FrameGrabber:
    """Continuously captures C270 frames into a LatestFrameBuffer."""

    def __init__(self, camera_device: int, buffer: LatestFrameBuffer) -> None:
        self._camera_device = camera_device
        self._buffer = buffer
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._capture: Any = None
        self._sequence = 0
        self._captured_count = 0
        self._started_at = 0.0

    @property
    def capture_fps(self) -> float:
        elapsed = time.monotonic() - self._started_at
        return self._captured_count / elapsed if elapsed > 0 else 0.0

    def start(self) -> None:
        import cv2

        if self._thread and self._thread.is_alive():
            return
        capture = cv2.VideoCapture(self._camera_device)
        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        if not capture.isOpened():
            capture.release()
            raise RuntimeError(f"Cannot open camera index {self._camera_device}")
        self._capture = capture
        self._stop_event.clear()
        self._started_at = time.monotonic()
        self._thread = threading.Thread(
            target=self._capture_loop,
            name="camera-frame-grabber",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        capture = self._capture
        if capture is not None:
            capture.release()
        self._buffer.close()
        if self._thread:
            self._thread.join(timeout=2.0)
        self._capture = None

    def _capture_loop(self) -> None:
        while not self._stop_event.is_set():
            capture = self._capture
            if capture is None:
                return
            ok, image = capture.read()
            captured_at = time.monotonic()
            if not ok:
                if self._stop_event.wait(0.05):
                    return
                continue
            self._sequence += 1
            self._captured_count += 1
            self._buffer.publish(
                CapturedFrame(
                    frame_seq=self._sequence,
                    capture_timestamp_monotonic=captured_at,
                    image=image,
                )
            )
