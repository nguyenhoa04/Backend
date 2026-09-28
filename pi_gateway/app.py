from __future__ import annotations

import logging
import queue
import threading
import time
from pathlib import Path

from backend_client import BackendClient
from backend_event_sync import BackendEventSync
from config import load_settings
from edge_event_processor import EdgeEventProcessor
from esp32_bridge import Esp32Bridge
from event_ledger import EventLedger
from product_catalog import load_default_catalog
from product_motion_tracker import MotionTrackerConfig, ProductMotionTracker
from sensor_fusion import SensorFusionConfig, SensorFusionEngine
from session_controller import SessionController
from shelf_config import ShelfConfiguration, load_default_shelf_configuration
from temp_cart import TempCartReducer
from utils import setup_logging
from vision_runner import AiObservationStore, VisionCandidateStore, VisionRunner
from weight_event_detector import WeightEventDetector, WeightEventDetectorConfig


logger = logging.getLogger(__name__)


def main() -> None:
    settings = load_settings()
    setup_logging(settings.log_level)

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
    vision_runner: VisionRunner | None = None
    vision_candidates = VisionCandidateStore()
    edge_processor: EdgeEventProcessor | None = None
    weight_event_detector: WeightEventDetector | None = None

    if settings.sensor_fusion_enabled:
        ledger = EventLedger(settings.event_ledger_db_path)
        fusion = SensorFusionEngine(
            catalog=catalog,
            shelves=shelf_configuration,
            config=SensorFusionConfig(
                fusion_time_window_ms=settings.fusion_time_window_ms,
                min_vision_confidence=settings.ai_confidence_threshold,
                max_pending_evidence=settings.fusion_max_pending_evidence,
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
        )
        weight_event_detector = WeightEventDetector(
            WeightEventDetectorConfig(
                stable_window_size=settings.stable_window_size,
                stable_max_spread_g=settings.stable_max_spread_g,
                settling_time_ms=settings.weight_settling_time_ms,
                minimum_delta_g=settings.min_significant_delta_g,
                maximum_delta_g=settings.max_delta_g,
                cooldown_ms=int(settings.detection_cooldown_seconds * 1000),
            )
        )

    if settings.ai_fusion_enabled:
        if not settings.ai_model_path:
            raise RuntimeError("AI_FUSION_ENABLED=true requires AI_MODEL_PATH")
        model_path = Path(settings.ai_model_path).expanduser()
        if not model_path.is_file():
            raise RuntimeError(f"AI model file not found: {model_path}")

        observations = AiObservationStore()
        motion_tracker: ProductMotionTracker | None = None
        if settings.ai_tracking_enabled:
            if not settings.ai_roi_config_path:
                raise RuntimeError(
                    "AI_TRACKING_ENABLED=true requires AI_ROI_CONFIG_PATH"
                )
            roi_path = Path(settings.ai_roi_config_path).expanduser()
            if not roi_path.is_file():
                raise RuntimeError(f"AI ROI config file not found: {roi_path}")
            motion_tracker = ProductMotionTracker(
                MotionTrackerConfig.from_json_file(str(roi_path))
            )
        vision_runner = VisionRunner(
            model_path=str(model_path),
            camera_device=settings.ai_camera_device,
            confidence_threshold=settings.ai_confidence_threshold,
            stable_frames=settings.ai_stable_frames,
            store=observations,
            preview_enabled=settings.ai_preview_enabled,
            preview_host=settings.ai_preview_host,
            preview_port=settings.ai_preview_port,
            motion_tracker=motion_tracker,
            candidate_store=vision_candidates,
            latest_frame_capture_enabled=settings.ai_latest_frame_capture_enabled,
            motion_shadow_mode=settings.ai_tracking_shadow_mode,
        )
    controller = SessionController(
        settings=settings,
        bridge=bridge,
        backend=backend,
        catalog=catalog,
        edge_event_processor=edge_processor,
        weight_event_detector=weight_event_detector,
        vision_candidate_store=vision_candidates,
    )
    backend_sync = BackendEventSync(backend)

    commands: queue.Queue[str] = queue.Queue()
    input_thread = threading.Thread(target=_console_input_loop, args=(commands,), daemon=True)
    input_thread.start()

    logger.info("Starting Raspberry Pi gateway")
    if vision_runner:
        vision_runner.start()
    if settings.background_sync_enabled:
        backend_sync.start()
    logger.info("Type 'qr <token>' to create a session, 'status', 'unlock', 'finalize', or 'quit'")
    controller.bootstrap()

    try:
        running = True
        while running:
            running = _drain_commands(commands, controller)
            controller.poll_once()
            time.sleep(0.05)
    except KeyboardInterrupt:
        logger.info("Gateway stopped by user")
    finally:
        if vision_runner:
            vision_runner.stop()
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
