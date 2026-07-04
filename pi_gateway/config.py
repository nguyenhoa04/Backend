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
    min_noise_delta_g: float
    min_significant_delta_g: float
    max_delta_g: float
    detection_cooldown_seconds: float
    max_match_quantity: int

    direct_loadcell_cart_enabled: bool
    direct_loadcell_empty_threshold_g: float

    default_confidence: float
    log_level: str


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
        stable_window_size=_get_int("STABLE_WINDOW_SIZE", 8),
        stable_max_spread_g=_get_float("STABLE_MAX_SPREAD_G", 6.0),
        min_noise_delta_g=_get_float("MIN_NOISE_DELTA_G", 8.0),
        min_significant_delta_g=_get_float("MIN_SIGNIFICANT_DELTA_G", 45.0),
        max_delta_g=_get_float("MAX_DELTA_G", 3000.0),
        detection_cooldown_seconds=_get_float("DETECTION_COOLDOWN_SECONDS", 1.5),
        max_match_quantity=_get_int("MAX_MATCH_QUANTITY", 3),
        direct_loadcell_cart_enabled=_get_bool("DIRECT_LOADCELL_CART_ENABLED", True),
        direct_loadcell_empty_threshold_g=_get_float("DIRECT_LOADCELL_EMPTY_THRESHOLD_G", 30.0),
        default_confidence=_get_float("DEFAULT_CONFIDENCE", 0.90),
        log_level=_get_str("LOG_LEVEL", "INFO"),
    )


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
