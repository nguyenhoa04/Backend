from __future__ import annotations

import os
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

    hardware_status_interval_seconds: float
    weight_telemetry_interval_seconds: float
    temp_cart_push_interval_seconds: float
    session_finalize_delay_seconds: float
    heartbeat_interval_seconds: float

    stable_window_size: int
    stable_max_spread_g: float
    min_noise_delta_g: float
    min_significant_delta_g: float
    max_delta_g: float
    detection_cooldown_seconds: float
    max_match_quantity: int

    default_confidence: float
    log_level: str

    vision_enabled: bool = False
    eim_model_path: str = "models/drink_v2.eim"
    camera_source: int | str = 0
    camera_width: int = 640
    camera_height: int = 480
    vision_min_score: float = 0.5
    vision_max_fps: float = 5.0
    vision_smoothing_frames: int = 3
    vision_linger_seconds: float = 2.0
    product_catalog_path: str | None = None
    vision_weight_check: bool = True
    vision_weight_slack_g: float = 30.0
    vision_final_wait_seconds: float = 3.0
    status_http_port: int = 0


def load_settings(env_path: str | None = None) -> Settings:
    if env_path:
        load_dotenv(env_path)
    else:
        # .env lives in edge/pi_gateway/, one level above this package.
        default_env = _PROJECT_DIR / ".env"
        if default_env.exists():
            load_dotenv(default_env)

    return Settings(
        backend_base_url=_get_str("BACKEND_BASE_URL", "http://127.0.0.1:8000"),
        device_code=_get_str("DEVICE_CODE", "PI-CAB-001"),
        device_key=_get_str("DEVICE_KEY", "change-me"),
        cabinet_code=_get_str("CABINET_CODE", "CAB-001"),
        cabinet_id=_get_optional_str("CABINET_ID"),
        serial_port=_get_str("SERIAL_PORT", "/dev/ttyUSB0"),
        baud_rate=_get_int("BAUD_RATE", 115200),
        serial_timeout_seconds=_get_float("SERIAL_TIMEOUT_SECONDS", 0.50),
        serial_reconnect_delay_seconds=_get_float("SERIAL_RECONNECT_DELAY_SECONDS", 2.0),
        http_timeout_seconds=_get_float("HTTP_TIMEOUT_SECONDS", 8.0),
        http_retry_count=_get_int("HTTP_RETRY_COUNT", 2),
        http_retry_delay_seconds=_get_float("HTTP_RETRY_DELAY_SECONDS", 1.5),
        hardware_status_interval_seconds=_get_float("HARDWARE_STATUS_INTERVAL_SECONDS", 5.0),
        weight_telemetry_interval_seconds=_get_float("WEIGHT_TELEMETRY_INTERVAL_SECONDS", 2.0),
        temp_cart_push_interval_seconds=_get_float("TEMP_CART_PUSH_INTERVAL_SECONDS", 3.0),
        session_finalize_delay_seconds=_get_float("SESSION_FINALIZE_DELAY_SECONDS", 2.0),
        heartbeat_interval_seconds=_get_float("HEARTBEAT_INTERVAL_SECONDS", 15.0),
        stable_window_size=_get_int("STABLE_WINDOW_SIZE", 8),
        stable_max_spread_g=_get_float("STABLE_MAX_SPREAD_G", 6.0),
        min_noise_delta_g=_get_float("MIN_NOISE_DELTA_G", 8.0),
        min_significant_delta_g=_get_float("MIN_SIGNIFICANT_DELTA_G", 45.0),
        max_delta_g=_get_float("MAX_DELTA_G", 3000.0),
        detection_cooldown_seconds=_get_float("DETECTION_COOLDOWN_SECONDS", 1.5),
        max_match_quantity=_get_int("MAX_MATCH_QUANTITY", 3),
        default_confidence=_get_float("DEFAULT_CONFIDENCE", 0.90),
        log_level=_get_str("LOG_LEVEL", "INFO"),
        vision_enabled=_get_bool("VISION_ENABLED", False),
        eim_model_path=_resolve_path(_get_str("EIM_MODEL_PATH", "models/drink_v2.eim")),
        camera_source=_camera_source(),
        camera_width=_get_int("CAMERA_WIDTH", 640),
        camera_height=_get_int("CAMERA_HEIGHT", 480),
        vision_min_score=_get_float("VISION_MIN_SCORE", 0.5),
        vision_max_fps=_get_float("VISION_MAX_FPS", 5.0),
        vision_smoothing_frames=_get_int("VISION_SMOOTHING_FRAMES", 3),
        vision_linger_seconds=_get_float("VISION_LINGER_SECONDS", 2.0),
        product_catalog_path=_optional_path(_get_optional_str("PRODUCT_CATALOG_PATH")),
        vision_weight_check=_get_bool("VISION_WEIGHT_CHECK", True),
        vision_weight_slack_g=_get_float("VISION_WEIGHT_SLACK_G", 30.0),
        vision_final_wait_seconds=_get_float("VISION_FINAL_WAIT_SECONDS", 3.0),
        status_http_port=_get_int("STATUS_HTTP_PORT", 0),
    )


# Relative paths in .env are resolved against edge/pi_gateway/, where .env lives.
_PROJECT_DIR = Path(__file__).resolve().parent.parent


def _resolve_path(value: str) -> str:
    path = Path(value).expanduser()
    return str(path if path.is_absolute() else _PROJECT_DIR / path)


def _camera_source() -> int | str:
    """CAMERA_SOURCE: a device index ("0") or a stream URL. CAMERA_INDEX is the older name."""
    raw = (os.getenv("CAMERA_SOURCE") or os.getenv("CAMERA_INDEX") or "0").strip()
    return int(raw) if raw.isdigit() else raw


def _optional_path(value: str | None) -> str | None:
    return _resolve_path(value) if value else None


def _get_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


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


def _get_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return float(raw)
