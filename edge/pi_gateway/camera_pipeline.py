from __future__ import annotations

import logging
import math
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CapturedFrame:
    frame_seq: int
    capture_timestamp_monotonic: float
    image: Any


class LatestFrameBuffer:
    """Single-slot buffer. Producers transfer ownership and never mutate published images.

    NumPy images are read-only after publication. Consumers needing a writable
    image must request a copy; replacing the slot keeps older readers' images alive.
    """

    def __init__(self) -> None:
        self._condition = threading.Condition()
        self._latest: CapturedFrame | None = None
        self._closed = False

    def publish(self, frame: CapturedFrame) -> None:
        with self._condition:
            if self._closed:
                return
            if hasattr(frame.image, "setflags"):
                frame.image.setflags(write=False)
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

    @property
    def latest_sequence(self) -> int:
        with self._condition:
            return self._latest.frame_seq if self._latest is not None else 0


class FrameSource(ABC):
    """Background camera capture contract backed by a latest-frame buffer."""

    def __init__(self, shelf_id: str, buffer: LatestFrameBuffer | None = None) -> None:
        self.shelf_id = shelf_id
        self.buffer = buffer or LatestFrameBuffer()

    @abstractmethod
    def start(self) -> None: ...

    @abstractmethod
    def stop(self) -> None: ...


class UsbCameraFrameSource(FrameSource):
    """Continuously captures a USB/V4L2 camera without retaining old frames."""

    def __init__(
        self,
        camera_source: int | str,
        buffer: LatestFrameBuffer | None = None,
        *,
        shelf_id: str = "shelf_2",
        convert_to_rgb: bool = True,
        width: int = 320,
        height: int = 240,
        fps: float = 30,
    ) -> None:
        super().__init__(shelf_id, buffer)
        if width <= 0 or height <= 0 or not math.isfinite(fps) or fps <= 0:
            raise ValueError("USB camera width, height and FPS must be positive")
        self._camera_device = camera_source
        self._convert_to_rgb = convert_to_rgb
        self._width, self._height, self._fps = width, height, fps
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
        capture = cv2.VideoCapture(self._camera_device, cv2.CAP_V4L2)
        if not capture.isOpened():
            capture.release()
            raise RuntimeError(f"Cannot open camera index {self._camera_device}")
        requested = (
            (cv2.CAP_PROP_FRAME_WIDTH, self._width),
            (cv2.CAP_PROP_FRAME_HEIGHT, self._height),
            (cv2.CAP_PROP_FPS, self._fps),
            (cv2.CAP_PROP_BUFFERSIZE, 1),
        )
        rejected = [prop for prop, value in requested if not capture.set(prop, value)]
        actual = tuple(capture.get(prop) for prop, _ in requested[:3])
        logger.info(
            "CAMERA_CONFIG shelf=%s requested=%sx%s@%g actual=%gx%g@%g",
            self.shelf_id, self._width, self._height, self._fps, *actual,
        )
        # Some V4L2 drivers cannot report buffer depth; the set result still
        # reveals whether the one-frame buffer request was supported.
        mode_mismatch = any(
            not math.isfinite(value) or abs(value - expected) > 0.5
            for value, (_, expected) in zip(actual, requested)
        )
        if rejected or mode_mismatch:
            logger.warning(
                "CAMERA_CONFIG_NOT_ACCEPTED shelf=%s requested=%sx%s@%g "
                "actual=%gx%g@%g rejected_properties=%s (including buffer size if rejected)",
                self.shelf_id, self._width, self._height, self._fps, *actual, rejected,
            )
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
        self.buffer.close()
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
            # Edge Impulse image runners expect RGB arrays.
            rgb_image = image[:, :, ::-1] if self._convert_to_rgb else image
            self.buffer.publish(
                CapturedFrame(
                    frame_seq=self._sequence,
                    capture_timestamp_monotonic=captured_at,
                    image=rgb_image,
                )
            )


class Picamera2FrameSource(FrameSource):
    """Continuously captures Raspberry Pi Camera V2 frames via Picamera2."""

    def __init__(
        self,
        camera_id: int = 0,
        buffer: LatestFrameBuffer | None = None,
        *,
        shelf_id: str = "shelf_1",
    ) -> None:
        super().__init__(shelf_id, buffer)
        self._camera_id = camera_id
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._camera: Any = None
        self._sequence = 0

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        try:
            from picamera2 import Picamera2
        except ImportError as exc:
            raise RuntimeError("Picamera2 is required for the shelf_1 CSI camera") from exc
        camera = Picamera2(self._camera_id)
        camera.configure(camera.create_video_configuration(main={"format": "RGB888"}))
        camera.start()
        self._camera = camera
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._capture_loop,
            name=f"{self.shelf_id}-picamera2-capture",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=2.0)
        camera = self._camera
        if camera is not None:
            camera.stop()
            camera.close()
        self._camera = None
        self.buffer.close()

    def _capture_loop(self) -> None:
        while not self._stop_event.is_set():
            camera = self._camera
            if camera is None:
                return
            image = camera.capture_array("main")
            self._sequence += 1
            self.buffer.publish(
                CapturedFrame(
                    frame_seq=self._sequence,
                    capture_timestamp_monotonic=time.monotonic(),
                    image=image,
                )
            )


class ShelfCameraManager:
    def __init__(self, sources: dict[str, FrameSource]) -> None:
        self._sources = dict(sources)

    @property
    def shelf_ids(self) -> tuple[str, ...]:
        return tuple(self._sources)

    def start(self) -> None:
        started: list[FrameSource] = []
        try:
            for source in self._sources.values():
                source.start()
                started.append(source)
        except Exception:
            for source in reversed(started):
                source.stop()
            raise

    def stop(self) -> None:
        for source in self._sources.values():
            source.stop()

    def latest_after(
        self,
        shelf_id: str,
        frame_seq: int,
        *,
        timeout_seconds: float,
    ) -> CapturedFrame | None:
        source = self._sources.get(shelf_id)
        if source is None:
            return None
        return source.buffer.latest_after(
            frame_seq,
            timeout_seconds=timeout_seconds,
            copy_image=False,
        )

    def latest_sequence(self, shelf_id: str) -> int:
        source = self._sources.get(shelf_id)
        return source.buffer.latest_sequence if source is not None else 0


# Backward-compatible name used by the legacy VisionRunner and its tests.
class FrameGrabber(UsbCameraFrameSource):
    def __init__(self, camera_device: int, buffer: LatestFrameBuffer) -> None:
        super().__init__(
            camera_device,
            buffer,
            shelf_id="legacy_camera",
            convert_to_rgb=False,
        )
