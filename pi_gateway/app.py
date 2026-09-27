from __future__ import annotations

import logging
import queue
import threading
import time
from pathlib import Path

from ai_weight_fusion import AiWeightFusion
from backend_client import BackendClient
from config import load_settings
from esp32_bridge import Esp32Bridge
from product_catalog import load_default_catalog
from product_motion_tracker import MotionTrackerConfig, ProductMotionTracker
from session_controller import SessionController
from utils import setup_logging
from vision_runner import AiObservationStore, VisionRunner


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
    catalog = load_default_catalog()
    vision_runner: VisionRunner | None = None
    ai_weight_fusion: AiWeightFusion | None = None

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
            latest_frame_capture_enabled=settings.ai_latest_frame_capture_enabled,
            motion_shadow_mode=settings.ai_tracking_shadow_mode,
        )
        ai_weight_fusion = AiWeightFusion(
            catalog=catalog,
            observations=observations,
            observation_ttl_seconds=settings.ai_observation_ttl_seconds,
            max_match_quantity=settings.max_match_quantity,
            reset_motion_state=(
                motion_tracker.reset if motion_tracker is not None else None
            ),
        )
    controller = SessionController(
        settings=settings,
        bridge=bridge,
        backend=backend,
        catalog=catalog,
        ai_weight_fusion=ai_weight_fusion,
    )

    commands: queue.Queue[str] = queue.Queue()
    input_thread = threading.Thread(target=_console_input_loop, args=(commands,), daemon=True)
    input_thread.start()

    logger.info("Starting Raspberry Pi gateway")
    if vision_runner:
        vision_runner.start()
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
