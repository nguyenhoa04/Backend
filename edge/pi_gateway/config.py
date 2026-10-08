from __future__ import annotations

import os
import math
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    backend_base_url: str
    device_code: str
    device_key: str
    cabinet_code: str
    cabinet_id: str | None

    serial_port: str
    baud_rate: int
    serial_timeout_seconds: float
    serial_reconnect_delay_seconds: float

    http_timeout_seconds: float
    http_retry_count: int
    http_retry_delay_seconds: float

    queue_db_path: str
    queue_sync_batch_size: int
    queue_max_attempts: int | None
    queue_retry_delay_seconds: float

    hardware_status_interval_seconds: float
    weight_telemetry_interval_seconds: float
    temp_cart_push_interval_seconds: float
    session_finalize_delay_seconds: float
    heartbeat_interval_seconds: float

    stable_window_size: int
    stable_max_spread_g: float
    min_significant_delta_g: float
    max_delta_g: float
    detection_cooldown_seconds: float

    ai_fusion_enabled: bool
    ai_model_path: str | None
    ai_camera_device: int
    ai_confidence_threshold: float
    ai_stable_frames: int

    default_confidence: float
    log_level: str

    # esp32_node_1 UART compatibility defaults. Keeping defaults here makes
    # existing explicit Settings(...) construction backward compatible.
    primary_shelf_id: int = 1
    weight_stability_resample_seconds: float = 0.25
    lock_close_is_door_close: bool = False
    ai_preview_enabled: bool = False
    ai_preview_host: str = "0.0.0.0"
    ai_preview_port: int = 8765
    block_finalize_on_uncertain: bool = True
    ai_tracking_enabled: bool = False
    ai_roi_config_path: str | None = None
    ai_latest_frame_capture_enabled: bool = False
    ai_tracking_shadow_mode: bool = True
    event_ledger_db_path: str = "edge_event_ledger.db"
    shelf_config_path: str | None = None
    fusion_time_window_ms: int = 2500
    weight_settling_time_ms: int = 500
    weight_onset_timeout_ms: int = 10000
    baseline_weight_snapshot_interval_ms: int = 150
    baseline_weight_prime_timeout_ms: int = 3000
    sensor_fusion_enabled: bool = True
    background_sync_enabled: bool = False
    fusion_max_pending_evidence: int = 128
    shelf_1_camera_type: str = "usb"
    shelf_1_camera_id: int = 0
    shelf_2_camera_type: str = "picamera2"
    shelf_2_camera_source: str = "/dev/video0"
    vision_burst_frames: int = 1
    vision_baseline_frames: int = 3
    vision_final_frames: int = 3
    vision_frame_timeout_seconds: float = 1.0
    vision_shelf_ids: tuple[str, ...] = ("shelf_1", "shelf_2")
    active_shelves: tuple[str, ...] = ("shelf_1", "shelf_2")
    shelf_1_camera_source: str = "/dev/video0"
    shelf_2_camera_id: int = 0
    shelf_1_camera_width: int = 320
    shelf_1_camera_height: int = 240
    shelf_1_camera_fps: float = 30
    shelf_2_camera_width: int = 320
    shelf_2_camera_height: int = 240
    shelf_2_camera_fps: float = 30
    vision_interaction_retry_enabled: bool = True
    vision_interaction_retry_frames: int = 2
    max_interaction_bundle_items: int = 4
    door_open_warning_ms: int = 60000
    door_stuck_open_ms: int = 180000
    final_drain_timeout_ms: int = 10000
    final_weight_window_size: int = 5
    final_weight_max_spread_g: float = 6.0
    final_weight_max_slope_g_per_sec: float = 3.0
    final_weight_min_window_ms: int = 400
    final_weight_timeout_ms: int = 10000
    final_lock_timeout_ms: int = 3000
    final_ai_deadline_ms: int = 10000

    def __post_init__(self) -> None:
        if self.baseline_weight_snapshot_interval_ms <= 0 or self.baseline_weight_prime_timeout_ms <= 0:
            raise ValueError("Baseline weight snapshot interval and prime timeout must be positive")
        if (self.final_weight_window_size < 2 or self.door_open_warning_ms <= 0
                or self.door_stuck_open_ms <= self.door_open_warning_ms
                or any(not math.isfinite(value) or value <= 0 for value in (self.final_drain_timeout_ms, self.final_weight_min_window_ms,
                    self.final_weight_timeout_ms, self.final_lock_timeout_ms, self.final_ai_deadline_ms,
                    self.final_weight_max_spread_g, self.final_weight_max_slope_g_per_sec))):
            raise ValueError("Checkout windows/deadlines must be positive and stuck-open must follow warning")


def load_settings(env_path: str | None = None) -> Settings:
    if env_path:
        load_dotenv(env_path)
    else:
        default_env = Path(__file__).with_name(".env")
        if default_env.exists():
            load_dotenv(default_env)

    return Settings(
        backend_base_url=_get_str("BACKEND_BASE_URL", "http://127.0.0.1:8000"),
        device_code=_get_str("DEVICE_CODE", "PI-CAB-001"),
        device_key=_get_str("DEVICE_KEY", "change-me"),
        cabinet_code=_get_str("CABINET_CODE", "CAB-001"),
        cabinet_id=_get_optional_str("CABINET_ID"),
        serial_port=_get_str("SERIAL_PORT", "/dev/ttyS0"),
        baud_rate=_get_int("BAUD_RATE", 115200),
        serial_timeout_seconds=_get_float("SERIAL_TIMEOUT_SECONDS", 0.50),
        serial_reconnect_delay_seconds=_get_float("SERIAL_RECONNECT_DELAY_SECONDS", 2.0),
        primary_shelf_id=_get_int("PRIMARY_SHELF_ID", 1),
        weight_stability_resample_seconds=_get_float(
            "WEIGHT_STABILITY_RESAMPLE_SECONDS", 0.25
        ),
        lock_close_is_door_close=_get_bool("LOCK_CLOSE_IS_DOOR_CLOSE", False),
        http_timeout_seconds=_get_float("HTTP_TIMEOUT_SECONDS", 8.0),
        http_retry_count=_get_int("HTTP_RETRY_COUNT", 2),
        http_retry_delay_seconds=_get_float("HTTP_RETRY_DELAY_SECONDS", 1.5),
        queue_db_path=_get_str("PI_QUEUE_DB_PATH", "pi_gateway_queue.db"),
        queue_sync_batch_size=_get_int("PI_QUEUE_SYNC_BATCH_SIZE", 50),
        queue_max_attempts=_get_optional_int("PI_QUEUE_MAX_ATTEMPTS"),
        queue_retry_delay_seconds=_get_float("PI_QUEUE_RETRY_DELAY_SECONDS", 5.0),
        hardware_status_interval_seconds=_get_float("HARDWARE_STATUS_INTERVAL_SECONDS", 5.0),
        weight_telemetry_interval_seconds=_get_float("WEIGHT_TELEMETRY_INTERVAL_SECONDS", 2.0),
        temp_cart_push_interval_seconds=_get_float("TEMP_CART_PUSH_INTERVAL_SECONDS", 3.0),
        session_finalize_delay_seconds=_get_float("SESSION_FINALIZE_DELAY_SECONDS", 2.0),
        heartbeat_interval_seconds=_get_float("HEARTBEAT_INTERVAL_SECONDS", 15.0),
        stable_window_size=_get_int("STABLE_WINDOW_SIZE", 3),
        stable_max_spread_g=_get_float("STABLE_MAX_SPREAD_G", 6.0),
        min_significant_delta_g=_get_float("MIN_SIGNIFICANT_DELTA_G", 45.0),
        max_delta_g=_get_float("MAX_DELTA_G", 3000.0),
        detection_cooldown_seconds=_get_float("DETECTION_COOLDOWN_SECONDS", 0.75),
        ai_fusion_enabled=_get_bool("AI_FUSION_ENABLED", False),
        ai_model_path=_get_optional_str("EIM_MODEL_PATH") or _get_optional_str("AI_MODEL_PATH"),
        ai_camera_device=_get_int("AI_CAMERA_DEVICE", 0),
        ai_confidence_threshold=_get_float("AI_CONFIDENCE_THRESHOLD", 0.80),
        ai_stable_frames=_get_int("AI_STABLE_FRAMES", 3),
        ai_preview_enabled=_get_bool("AI_PREVIEW_ENABLED", False),
        ai_preview_host=_get_str("AI_PREVIEW_HOST", "0.0.0.0"),
        ai_preview_port=_get_int("AI_PREVIEW_PORT", 8765),
        block_finalize_on_uncertain=_get_bool(
            "BLOCK_FINALIZE_ON_UNCERTAIN", True
        ),
        ai_tracking_enabled=_get_bool("AI_TRACKING_ENABLED", True),
        ai_roi_config_path=_get_optional_str("AI_ROI_CONFIG_PATH"),
        ai_latest_frame_capture_enabled=_get_bool(
            "AI_LATEST_FRAME_CAPTURE_ENABLED", True
        ),
        ai_tracking_shadow_mode=_get_bool("AI_TRACKING_SHADOW_MODE", False),
        event_ledger_db_path=_get_str(
            "EVENT_LEDGER_DB_PATH", "edge_event_ledger.db"
        ),
        shelf_config_path=_get_optional_str("SHELF_CONFIG_PATH"),
        fusion_time_window_ms=_get_int("FUSION_TIME_WINDOW_MS", 2500),
        fusion_max_pending_evidence=_get_int("FUSION_MAX_PENDING_EVIDENCE", 128),
        weight_settling_time_ms=_get_int("WEIGHT_SETTLING_TIME_MS", 500),
        weight_onset_timeout_ms=_get_int("WEIGHT_ONSET_TIMEOUT_MS", 10000),
        baseline_weight_snapshot_interval_ms=_get_int("BASELINE_WEIGHT_SNAPSHOT_INTERVAL_MS", 150),
        baseline_weight_prime_timeout_ms=_get_int("BASELINE_WEIGHT_PRIME_TIMEOUT_MS", 3000),
        sensor_fusion_enabled=_get_bool("SENSOR_FUSION_ENABLED", True),
        background_sync_enabled=_get_bool("BACKGROUND_SYNC_ENABLED", True),
        shelf_1_camera_type=_get_str("SHELF_1_CAMERA_TYPE", "usb"),
        shelf_1_camera_id=_get_int("SHELF_1_CAMERA_ID", 0),
        shelf_1_camera_source=_get_str("SHELF_1_CAMERA_SOURCE", "/dev/video0"),
        shelf_2_camera_type=_get_str("SHELF_2_CAMERA_TYPE", "picamera2"),
        shelf_2_camera_id=_get_int("SHELF_2_CAMERA_ID", 0),
        shelf_2_camera_source=_get_str("SHELF_2_CAMERA_SOURCE", "/dev/video0"),
        shelf_1_camera_width=_get_int("SHELF_1_CAMERA_WIDTH", 320),
        shelf_1_camera_height=_get_int("SHELF_1_CAMERA_HEIGHT", 240),
        shelf_1_camera_fps=_get_float("SHELF_1_CAMERA_FPS", 30),
        shelf_2_camera_width=_get_int("SHELF_2_CAMERA_WIDTH", 320),
        shelf_2_camera_height=_get_int("SHELF_2_CAMERA_HEIGHT", 240),
        shelf_2_camera_fps=_get_float("SHELF_2_CAMERA_FPS", 30),
        vision_burst_frames=_get_int("VISION_BURST_FRAMES", 1),
        vision_baseline_frames=_get_int("VISION_BASELINE_FRAMES", 3),
        vision_final_frames=_get_int("VISION_FINAL_FRAMES", 3),
        vision_frame_timeout_seconds=_get_float("VISION_FRAME_TIMEOUT_SECONDS", 1.0),
        vision_interaction_retry_enabled=_get_bool("VISION_INTERACTION_RETRY_ENABLED", True),
        vision_interaction_retry_frames=_get_int("VISION_INTERACTION_RETRY_FRAMES", 2),
        max_interaction_bundle_items=_get_bundle_limit(),
        door_open_warning_ms=_get_int("DOOR_OPEN_WARNING_MS", 60000),
        door_stuck_open_ms=_get_int("DOOR_STUCK_OPEN_MS", 180000),
        final_drain_timeout_ms=_get_int("FINAL_DRAIN_TIMEOUT_MS", 10000),
        final_weight_window_size=_get_int("FINAL_WEIGHT_WINDOW_SIZE", 5),
        final_weight_max_spread_g=_get_float("FINAL_WEIGHT_MAX_SPREAD_G", 6.0),
        final_weight_max_slope_g_per_sec=_get_float("FINAL_WEIGHT_MAX_SLOPE_G_PER_SEC", 3.0),
        final_weight_min_window_ms=_get_int("FINAL_WEIGHT_MIN_WINDOW_MS", 400),
        final_weight_timeout_ms=_get_int("FINAL_WEIGHT_TIMEOUT_MS", 10000),
        final_lock_timeout_ms=_get_int("FINAL_LOCK_TIMEOUT_MS", 3000),
        final_ai_deadline_ms=_get_int("FINAL_AI_DEADLINE_MS", 10000),
        active_shelves=_get_active_shelves(),
        default_confidence=_get_float("DEFAULT_CONFIDENCE", 0.90),
        log_level=_get_str("LOG_LEVEL", "INFO"),
    )


def _get_active_shelves() -> tuple[str, ...]:
    shelves = tuple(
        part.strip().lower()
        for part in os.getenv("ACTIVE_SHELVES", "shelf_1,shelf_2").split(",")
    )
    if (
        not shelves
        or any(shelf not in {"shelf_1", "shelf_2"} for shelf in shelves)
        or len(set(shelves)) != len(shelves)
    ):
        raise ValueError("ACTIVE_SHELVES must contain unique shelf_1 and/or shelf_2 IDs")
    return shelves


def _get_bundle_limit() -> int:
    value = _get_int("MAX_INTERACTION_BUNDLE_ITEMS", 4)
    if not 1 <= value <= 32:
        raise ValueError("MAX_INTERACTION_BUNDLE_ITEMS must be between 1 and 32")
    return value


def _get_str(name: str, default: str) -> str:
    return os.getenv(name, default).strip()


def _get_optional_str(name: str) -> str | None:
    value = os.getenv(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def _get_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return int(raw)


def _get_optional_int(name: str) -> int | None:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return None
    return int(raw)


def _get_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return float(raw)


def _get_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}
