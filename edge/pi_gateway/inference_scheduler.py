from __future__ import annotations

import logging
import queue
import statistics
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

from camera_pipeline import ShelfCameraManager
from models import ShelfInventory
from product_catalog import ProductCatalog
from shelf_config import ShelfConfiguration


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelDetection:
    label: str
    confidence: float


@dataclass(frozen=True)
class FrameInferenceTiming:
    preprocess_seconds: float = 0.0
    inference_seconds: float = 0.0


@dataclass
class _JobTiming:
    capture_wait_seconds: float = 0.0
    preprocess_seconds: float = 0.0
    inference_seconds: float = 0.0
    frames: int = 0


class InferenceEngine(Protocol):
    def infer(self, image: Any) -> list[ModelDetection]: ...

    def close(self) -> None: ...


class EdgeImpulseInferenceEngine:
    """One long-lived Edge Impulse runner; the .eim is loaded exactly once."""

    def __init__(self, model_path: str, confidence_threshold: float) -> None:
        try:
            from edge_impulse_linux.image import ImageImpulseRunner
        except ImportError as exc:
            raise RuntimeError(
                "Edge Impulse runtime is unavailable; install requirements-ai.txt"
            ) from exc
        resolved = Path(model_path).expanduser()
        if not resolved.is_file():
            raise RuntimeError(f"Edge Impulse model file not found: {resolved}")
        self._threshold = confidence_threshold
        self.last_timing = FrameInferenceTiming()
        self._context = ImageImpulseRunner(str(resolved))
        self._runner = self._context.__enter__()
        model_info = self._runner.init()
        parameters = model_info.get("model_parameters", {})
        self._resize_mode = parameters.get("image_resize_mode")
        self._input_width = parameters.get("image_input_width")
        self._input_height = parameters.get("image_input_height")
        if self._resize_mode == "fit-longest":
            try:
                self._input_width = int(self._input_width)
                self._input_height = int(self._input_height)
                if self._input_width <= 0 or self._input_height <= 0:
                    raise ValueError("Model input dimensions must be positive")
            except (TypeError, ValueError) as exc:
                self.close()
                raise RuntimeError("fit-longest requires valid model input width and height") from exc
        logger.info(
            "Persistent Edge Impulse worker ready | model=%s labels=%s",
            resolved,
            parameters.get("labels", []),
        )

    def _preprocess_image(self, image: Any) -> Any:
        if self._resize_mode != "fit-longest":
            # Preserve the SDK's resize behavior for other modes. RGB views
            # from USB capture can have negative strides; only copy if needed.
            if hasattr(image, "flags") and not image.flags.c_contiguous:
                import numpy as np
                return np.ascontiguousarray(image)
            return image

        import cv2
        import numpy as np

        height, width = image.shape[:2]
        if (width, height) == (self._input_width, self._input_height):
            return np.ascontiguousarray(image)
        scale = min(self._input_width / width, self._input_height / height)
        resized_width = max(1, min(self._input_width, round(width * scale)))
        resized_height = max(1, min(self._input_height, round(height * scale)))
        resized = (
            image if (width, height) == (resized_width, resized_height)
            else cv2.resize(image, (resized_width, resized_height))
        )
        # The input is already RGB. Keep its channels and dtype unchanged;
        # supplying the exact model size prevents the SDK's center crop.
        padded = np.zeros((self._input_height, self._input_width, 3), dtype=image.dtype)
        top = (self._input_height - resized_height) // 2
        left = (self._input_width - resized_width) // 2
        padded[top:top + resized_height, left:left + resized_width] = resized
        return padded

    def infer(self, image: Any) -> list[ModelDetection]:
        self.last_timing = FrameInferenceTiming()
        started = time.perf_counter()
        try:
            features, _ = self._runner.get_features_from_image(self._preprocess_image(image))
        finally:
            # Includes SDK feature packing, separately from model execution.
            preprocess_seconds = time.perf_counter() - started
            self.last_timing = FrameInferenceTiming(preprocess_seconds=preprocess_seconds)
        started = time.perf_counter()
        try:
            result = self._runner.classify(features).get("result", {})
        finally:
            self.last_timing = FrameInferenceTiming(
                preprocess_seconds=preprocess_seconds,
                inference_seconds=time.perf_counter() - started,
            )
        boxes = result.get("bounding_boxes", []) or []
        if boxes:
            return [
                ModelDetection(
                    label=str(box.get("label", "")).strip().lower(),
                    confidence=float(box.get("value", 0.0)),
                )
                for box in boxes
                if str(box.get("label", "")).strip()
                and float(box.get("value", 0.0)) >= self._threshold
            ]
        scores = result.get("classification", {}) or {}
        if not scores:
            return []
        label, confidence = max(scores.items(), key=lambda item: float(item[1]))
        if float(confidence) < self._threshold:
            return []
        return [ModelDetection(str(label).strip().lower(), float(confidence))]

    def close(self) -> None:
        self._context.__exit__(None, None, None)


@dataclass(frozen=True)
class InferenceJob:
    shelf_id: str
    purpose: str
    frame_count: int
    requested_at_monotonic: float


class InferenceWorker:
    """Serializes both shelf cameras through one persistent model instance."""

    def __init__(
        self,
        *,
        cameras: ShelfCameraManager,
        catalog: ProductCatalog,
        shelves: ShelfConfiguration,
        engine_factory: Callable[[], InferenceEngine],
        frame_timeout_seconds: float = 1.0,
    ) -> None:
        self._cameras = cameras
        self._catalog = catalog
        self._shelves = shelves
        self._engine_factory = engine_factory
        self._frame_timeout_seconds = frame_timeout_seconds
        self._jobs: queue.Queue[tuple[InferenceJob | None, Future[ShelfInventory] | None]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._ready = threading.Event()
        self._startup_error: BaseException | None = None
        self._engine: InferenceEngine | None = None
        self.processed_shelves: list[str] = []

    def start(self, *, timeout_seconds: float = 10.0) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._ready.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="edge-impulse-inference-worker",
            daemon=True,
        )
        self._thread.start()
        if not self._ready.wait(timeout_seconds):
            raise RuntimeError("Timed out starting persistent inference worker")
        if self._startup_error is not None:
            raise RuntimeError("Failed to start persistent inference worker") from self._startup_error

    def stop(self) -> None:
        self._stop_event.set()
        self._jobs.put((None, None))
        if self._thread:
            self._thread.join(timeout=5.0)

    def submit(self, shelf_id: str, *, purpose: str, frame_count: int) -> Future[ShelfInventory]:
        future: Future[ShelfInventory] = Future()
        if shelf_id not in self._cameras.shelf_ids:
            future.set_exception(KeyError(f"No camera configured for {shelf_id}"))
            return future
        job = InferenceJob(
            shelf_id=shelf_id,
            purpose=purpose,
            frame_count=max(1, frame_count),
            requested_at_monotonic=time.monotonic(),
        )
        self._jobs.put((job, future))
        return future

    def _run(self) -> None:
        try:
            self._engine = self._engine_factory()
        except BaseException as exc:
            self._startup_error = exc
            self._ready.set()
            logger.exception("Persistent inference worker failed during model load")
            return
        self._ready.set()
        try:
            while not self._stop_event.is_set():
                job, future = self._jobs.get()
                if job is None or future is None:
                    break
                if not future.set_running_or_notify_cancel():
                    continue
                try:
                    future.set_result(self._execute(job))
                except BaseException as exc:
                    future.set_exception(exc)
                    logger.exception(
                        "Inference job failed | shelf=%s purpose=%s",
                        job.shelf_id,
                        job.purpose,
                    )
        finally:
            if self._engine is not None:
                self._engine.close()
                self._engine = None

    def _execute(self, job: InferenceJob) -> ShelfInventory:
        timing = _JobTiming()
        queue_wait = max(0.0, time.monotonic() - job.requested_at_monotonic)
        try:
            return self._collect_inventory(job, timing)
        finally:
            logger.info(
                "INFERENCE_TIMING shelf=%s purpose=%s capture_wait_ms=%.2f "
                "preprocess_ms=%.2f inference_ms=%.2f total_ms=%.2f frames=%s "
                "queue_wait_ms=%.2f requested_frames=%s",
                job.shelf_id, job.purpose, timing.capture_wait_seconds * 1000,
                timing.preprocess_seconds * 1000, timing.inference_seconds * 1000,
                (time.monotonic() - job.requested_at_monotonic) * 1000,
                timing.frames, queue_wait * 1000, job.frame_count,
            )

    def _collect_inventory(self, job: InferenceJob, timing: _JobTiming) -> ShelfInventory:
        assert self._engine is not None
        frame_counts: list[Counter[str]] = []
        confidences: dict[str, list[float]] = defaultdict(list)
        sequences: list[int] = []
        unknown_labels: set[str] = set()
        last_sequence = self._cameras.latest_sequence(job.shelf_id)
        frame_captured_at = None
        required_frames = job.frame_count
        while len(frame_counts) < required_frames:
            started = time.perf_counter()
            try:
                frame = self._cameras.latest_after(
                    job.shelf_id,
                    last_sequence,
                    timeout_seconds=self._frame_timeout_seconds,
                )
            finally:
                timing.capture_wait_seconds += time.perf_counter() - started
            if frame is None:
                break
            last_sequence = frame.frame_seq
            frame_captured_at = frame.capture_timestamp_monotonic
            sequences.append(frame.frame_seq)
            started = time.perf_counter()
            try:
                detections = self._engine.infer(frame.image)
            finally:
                elapsed = time.perf_counter() - started
                frame_timing = getattr(self._engine, "last_timing", None)
                if isinstance(frame_timing, FrameInferenceTiming):
                    timing.preprocess_seconds += frame_timing.preprocess_seconds
                    timing.inference_seconds += frame_timing.inference_seconds
                else:
                    # Alternate/test engines without detailed timings report
                    # their entire infer call as inference time.
                    timing.inference_seconds += elapsed
                timing.frames += 1
            counts: Counter[str] = Counter()
            for detection in detections:
                product = self._catalog.resolve_product(detection.label)
                if product is None:
                    unknown_labels.add(detection.label)
                    continue
                counts[product.sku] += 1
                confidences[product.sku].append(detection.confidence)
            frame_counts.append(counts)

            # A two-frame adaptive retry has no majority if an unrelated SKU
            # flickers. Take ONE fresh tie-breaker on the same persistent worker,
            # only for this event, instead of rejecting otherwise stable evidence.
            # Baseline/final voting and the ordinary one-frame fast path retain
            # their configured frame counts. Never loop until a desired SKU wins.
            if (job.purpose == "interaction_retry" and job.frame_count == 2
                    and len(frame_counts) == 2 and not unknown_labels):
                tied = sorted(sku for sku in set(frame_counts[0]) | set(frame_counts[1])
                              if frame_counts[0].get(sku, 0) != frame_counts[1].get(sku, 0))
                if tied:
                    required_frames = 3
                    logger.info("INTERACTION_VOTE_TIEBREAK shelf=%s unstable_skus=%s frames=2->3 counts=%s",
                                job.shelf_id, tied, [dict(counts) for counts in frame_counts])

        if len(frame_counts) < required_frames:
            return ShelfInventory(
                shelf_id=job.shelf_id,
                counts={},
                confidences={},
                captured_at_monotonic=time.monotonic(),
                frame_sequences=tuple(sequences),
                valid=False,
                invalid_reason="insufficient_fresh_frames",
            )
        if unknown_labels:
            return ShelfInventory(
                shelf_id=job.shelf_id,
                counts={},
                confidences={},
                captured_at_monotonic=time.monotonic(),
                frame_sequences=tuple(sequences),
                valid=False,
                invalid_reason=f"unknown_labels:{','.join(sorted(unknown_labels))}",
            )

        skus = set(self._shelves.expected_skus(job.shelf_id))
        skus.update(sku for counts in frame_counts for sku in counts)
        voted: dict[str, int] = {}
        unstable: list[str] = []
        required_votes = len(frame_counts) // 2 + 1
        for sku in sorted(skus):
            values = [counts.get(sku, 0) for counts in frame_counts]
            count_votes = Counter(values)
            selected_count, votes = max(
                count_votes.items(), key=lambda item: (item[1], -item[0])
            )
            if votes < required_votes:
                unstable.append(sku)
            voted[sku] = selected_count

        valid = not unstable
        logger.info("INVENTORY_VOTE_RESULT shelf=%s purpose=%s frames=%s "
                    "counts=%s voted=%s valid=%s unstable_skus=%s",
                    job.shelf_id, job.purpose, sequences,
                    [dict(counts) for counts in frame_counts], voted, valid, unstable)
        self.processed_shelves.append(job.shelf_id)
        return ShelfInventory(
            shelf_id=job.shelf_id,
            counts=voted,
            frame_captured_at_monotonic=frame_captured_at,
            confidences={
                sku: round(statistics.fmean(values), 4)
                for sku, values in confidences.items()
                if values
            },
            captured_at_monotonic=time.monotonic(),
            frame_sequences=tuple(sequences),
            valid=valid,
            invalid_reason=(f"unstable_counts:{','.join(unstable)}" if unstable else None),
        )
