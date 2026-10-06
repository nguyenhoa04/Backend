from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import replace
from pathlib import Path

from backend_client import BackendClient
from backend_event_sync import BackendEventSync
from camera_pipeline import Picamera2FrameSource, ShelfCameraManager, UsbCameraFrameSource
from config import load_settings
from edge_event_processor import EdgeEventProcessor
from esp32_bridge import Esp32Bridge
from event_ledger import EventLedger
from final_reconciliation import FinalInventoryReconciler
from inference_scheduler import EdgeImpulseInferenceEngine, InferenceWorker
from product_catalog import load_default_catalog
from sensor_fusion import SensorFusionConfig, SensorFusionEngine
from session_controller import SessionController
from shelf_config import ShelfConfiguration, load_default_shelf_configuration
from shelf_vision import ShelfVisionCoordinator
from temp_cart import TempCartReducer
from utils import setup_logging
from vision_runner import VisionCandidateStore
from weight_event_detector import WeightEventDetector, WeightEventDetectorConfig


logger = logging.getLogger(__name__)


def build_camera_manager(settings) -> ShelfCameraManager:
    sources = {}
    for shelf_id in settings.active_shelves:
        if shelf_id not in {"shelf_1", "shelf_2"}:
            raise ValueError(f"No camera mapping for active shelf: {shelf_id}")
        camera_type = getattr(settings, f"{shelf_id}_camera_type").strip().lower()
        if camera_type in {"picamera2", "pi", "csi"}:
            sources[shelf_id] = Picamera2FrameSource(
                getattr(settings, f"{shelf_id}_camera_id"), shelf_id=shelf_id,
                **({"fps": getattr(settings, f"{shelf_id}_camera_fps")} if getattr(settings, f"{shelf_id}_camera_fps") != 30 else {}),
            )
        elif camera_type in {"usb", "opencv", "v4l2"}:
            sources[shelf_id] = UsbCameraFrameSource(
                getattr(settings, f"{shelf_id}_camera_source"), shelf_id=shelf_id,
                width=getattr(settings, f"{shelf_id}_camera_width"),
                height=getattr(settings, f"{shelf_id}_camera_height"),
                fps=getattr(settings, f"{shelf_id}_camera_fps"),
            )
        else:
            raise RuntimeError(f"{shelf_id.upper()}_CAMERA_TYPE must be picamera2 or usb")
    return ShelfCameraManager(sources)


def main() -> None:
    settings = load_settings()
    setup_logging(settings.log_level)
    if settings.sensor_fusion_enabled and not settings.background_sync_enabled:
        logger.info("Sensor fusion uses asynchronous backend HTTP; enabling background sync")
        settings = replace(settings, background_sync_enabled=True)

    bridge = Esp32Bridge(
        port=settings.serial_port,
        baud_rate=settings.baud_rate,
        timeout_seconds=settings.serial_timeout_seconds,
        reconnect_delay_seconds=settings.serial_reconnect_delay_seconds,
    )
    backend = BackendClient(settings)
    shelf_configuration = (
        ShelfConfiguration.from_json_file(settings.shelf_config_path)
        if settings.shelf_config_path
        else load_default_shelf_configuration()
    )
    catalog = load_default_catalog(shelf_configuration)
    if not set(settings.active_shelves).issubset(shelf_configuration.shelves):
        raise ValueError("ACTIVE_SHELVES contains a shelf missing from SHELF_CONFIG_PATH")
    logger.info("Active shelves: %s", ",".join(settings.active_shelves))
    vision_candidates = VisionCandidateStore()
    edge_processor: EdgeEventProcessor | None = None
    weight_event_detector: WeightEventDetector | None = None
    ledger: EventLedger | None = None
    camera_manager: ShelfCameraManager | None = None
    inference_worker: InferenceWorker | None = None
    shelf_vision: ShelfVisionCoordinator | None = None
    final_reconciler: FinalInventoryReconciler | None = None

    if settings.sensor_fusion_enabled:
        ledger = EventLedger(settings.event_ledger_db_path)
        shared_store = Path(settings.event_ledger_db_path).resolve() == Path(settings.queue_db_path).resolve()
        logger.info("DURABLE_COMMIT_MODE mode=%s", "transactional_outbox" if shared_store else "ledger_then_queue_recovery")
        fusion = SensorFusionEngine(
            catalog=catalog,
            shelves=shelf_configuration,
            config=SensorFusionConfig(
                fusion_time_window_ms=settings.fusion_time_window_ms,
                min_vision_confidence=settings.ai_confidence_threshold,
                max_pending_evidence=settings.fusion_max_pending_evidence,
                max_interaction_bundle_items=settings.max_interaction_bundle_items,
            ),
        )
        edge_processor = EdgeEventProcessor(
            fusion=fusion,
            ledger=ledger,
            reducer=TempCartReducer(catalog),
            on_confirmed=lambda session_id, result: backend.send_product_event(
                session_id=session_id,
                result=result,
            ),
            atomic_outbox_writer=backend.persist_product_outbox if shared_store else None,
            wake_outbox=backend.wake_outbox,
        )
        edge_processor.recover_pending_delivery()
        weight_event_detector = WeightEventDetector(
            WeightEventDetectorConfig(
                stable_window_size=settings.stable_window_size,
                stable_max_spread_g=settings.stable_max_spread_g,
                settling_time_ms=settings.weight_settling_time_ms,
                minimum_delta_g=settings.min_significant_delta_g,
                maximum_delta_g=settings.max_delta_g,
                cooldown_ms=int(settings.detection_cooldown_seconds * 1000),
                onset_timeout_ms=settings.weight_onset_timeout_ms,
            )
        )

    if settings.ai_fusion_enabled:
        if not settings.ai_model_path:
            raise RuntimeError("AI_FUSION_ENABLED=true requires EIM_MODEL_PATH")
        model_path = Path(settings.ai_model_path).expanduser()
        if not model_path.is_file():
            raise RuntimeError(f"AI model file not found: {model_path}")

        if ledger is None or edge_processor is None:
            raise RuntimeError("Two-shelf vision requires SENSOR_FUSION_ENABLED=true")
        camera_manager = build_camera_manager(settings)
        inference_worker = InferenceWorker(
            cameras=camera_manager,
            catalog=catalog,
            shelves=shelf_configuration,
            engine_factory=lambda: EdgeImpulseInferenceEngine(
                str(model_path), settings.ai_confidence_threshold
            ),
            frame_timeout_seconds=settings.vision_frame_timeout_seconds,
            min_vision_confidence=settings.ai_confidence_threshold,
        )
        shelf_vision = ShelfVisionCoordinator(
            worker=inference_worker,
            ledger=ledger,
            shelves=shelf_configuration,
            burst_frames=settings.vision_burst_frames,
            baseline_frames=settings.vision_baseline_frames,
            final_frames=settings.vision_final_frames,
            active_shelves=settings.active_shelves,
            fusion=fusion,
            retry_enabled=settings.vision_interaction_retry_enabled,
            retry_frames=settings.vision_interaction_retry_frames,
            # Failed/occluded evidence gets a fresh capture after the hand can
            # clear. Normal single-frame interactions are never delayed.
            retry_delay_seconds=max(.5, min(1.0, settings.weight_settling_time_ms / 1000)),
            weight_noise_tolerance_g=settings.stable_max_spread_g,
            cart_quantity_provider=lambda sku: edge_processor.cart.quantity_of(sku),
            inventory_provider=lambda: backend.request_shelf_inventory({
                shelf: shelf_configuration.expected_skus(shelf)
                for shelf in settings.active_shelves
            }),
        )
        final_reconciler = FinalInventoryReconciler(
            catalog, shelf_configuration, max_bundle_items=settings.max_interaction_bundle_items,
            min_vision_confidence=settings.ai_confidence_threshold,
            fusion_time_window_ms=settings.fusion_time_window_ms,
            weight_noise_tolerance_g=settings.stable_max_spread_g,
        )
    backend_sync = BackendEventSync(backend)
    controller = SessionController(
        settings=settings,
        bridge=bridge,
        backend=backend,
        catalog=catalog,
        edge_event_processor=edge_processor,
        weight_event_detector=weight_event_detector,
        vision_candidate_store=vision_candidates,
        shelf_vision=shelf_vision,
        final_reconciler=final_reconciler,
        wake_backend_sync=backend_sync.wake,
    )

    commands: queue.Queue[str] = queue.Queue()
    input_thread = threading.Thread(target=_console_input_loop, args=(commands,), daemon=True)
    input_thread.start()

    logger.info("Starting Raspberry Pi gateway")
    try:
        if camera_manager and inference_worker:
            camera_manager.start()
            inference_worker.start()
        if settings.background_sync_enabled:
            backend_sync.start()
        logger.info("Type 'qr <token>' to create a session, 'status', 'unlock', 'finalize', or 'quit'")
        controller.bootstrap()
        running = True
        while running:
            running = _drain_commands(commands, controller)
            controller.poll_once()
            time.sleep(0.05)
    except KeyboardInterrupt:
        logger.info("Gateway stopped by user")
    finally:
        if inference_worker:
            inference_worker.stop()
        if camera_manager:
            camera_manager.stop()
        if settings.background_sync_enabled:
            backend_sync.stop()
        bridge.close()
        backend.close()


def _console_input_loop(commands: queue.Queue[str]) -> None:
    while True:
        try:
            command = input("> ").strip()
        except EOFError:
            break
        commands.put(command)


def _drain_commands(commands: queue.Queue[str], controller: SessionController) -> bool:
    keep_running = True
    while True:
        try:
            command = commands.get_nowait()
        except queue.Empty:
            break

        if not command:
            continue

        if command in {"quit", "exit"}:
            keep_running = False
            continue

        if command == "status":
            controller.request_status()
            continue

        if command == "unlock":
            controller.request_unlock()
            continue

        if command == "finalize":
            controller.force_finalize()
            continue

        if command.startswith("qr "):
            token = command[3:].strip()
            if token:
                controller.start_session_from_qr(token)
            continue

        logger.warning("Unknown command: %s", command)

    return keep_running


if __name__ == "__main__":
    main()
