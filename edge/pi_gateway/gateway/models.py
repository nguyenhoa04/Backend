from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from .utils import utc_now


class DeviceEventType:
    """Event types accepted by the backend's POST /device-events."""

    UNLOCK_SENT = "unlock_sent"
    UNLOCK_FAILED = "unlock_failed"
    DOOR_OPENED = "door_opened"
    DOOR_CLOSED = "door_closed"
    CART_READY = "cart_ready"
    DEVICE_ONLINE = "device_online"
    DEVICE_OFFLINE = "device_offline"


class Direction:
    PICKUP = "pickup"
    PUT_BACK = "put_back"
    UNCERTAIN = "uncertain"


class Confidence:
    HIGH = "high"
    LOW = "low"
    UNCERTAIN = "uncertain"


@dataclass(frozen=True)
class ProductCatalogItem:
    sku: str
    name: str
    unit_price: int
    unit_weight_grams: float
    tolerance_grams: float
    product_id: str | None = None
    vision_label: str | None = None  # label from the camera model (e.g. drink_v2.eim) for this product


@dataclass
class TempCartItem:
    sku: str
    name: str
    unit_price: int
    unit_weight_grams: float
    quantity: int = 0
    product_id: str | None = None

    @property
    def subtotal(self) -> int:
        return self.unit_price * self.quantity

    def to_finalize_item(self) -> dict[str, Any]:
        return {
            "product_id": self.product_id,
            "sku": self.sku,
            "name": self.name,
            "quantity": self.quantity,
            "unit_price": self.unit_price,
        }

    def to_snapshot_item(self) -> dict[str, Any]:
        return {**self.to_finalize_item(), "unit_weight_grams": self.unit_weight_grams}


@dataclass
class HardwareStatus:
    cabinet_code: str
    device_code: str
    cabinet_id: str | None = None
    is_online: bool = False
    last_seen_at: datetime | None = None
    door_state: str = "unknown"
    lock_state: str = "unknown"
    relay_state: str = "unknown"
    current_weight_g: float | None = None
    stable_weight_g: float | None = None
    baseline_weight_g: float | None = None
    is_weight_stable: bool = False
    latest_event: str | None = None
    latest_event_at: datetime | None = None
    sync_state: str = "idle"
    sync_message: str | None = None
    active_session_id: str | None = None

    def touch(self) -> None:
        self.last_seen_at = utc_now()

    def mark_event(self, event_name: str) -> None:
        self.latest_event = event_name
        self.latest_event_at = utc_now()

    def to_weight_payload(self) -> dict[str, Any]:
        return {
            "session_id": self.active_session_id,
            "device_timestamp": (self.last_seen_at or utc_now()).isoformat(),
            "current_weight_g": self.current_weight_g,
            "stable_weight_g": self.stable_weight_g,
            "baseline_weight_g": self.baseline_weight_g,
            "is_weight_stable": self.is_weight_stable,
        }

    def to_hardware_status_payload(self) -> dict[str, Any]:
        return {
            **self.to_weight_payload(),
            "is_online": self.is_online,
            "door_state": self.door_state,
            "lock_state": self.lock_state,
            "relay_state": self.relay_state,
            "sync_state": self.sync_state,
            "sync_message": self.sync_message,
        }


@dataclass
class SessionContext:
    session_id: str
    session_code: str
    cabinet_id: str
    cabinet_code: str
    qr_token: str
    status: str
    started_at: datetime = field(default_factory=utc_now)
    door_opened_at: datetime | None = None
    door_closed_at: datetime | None = None
    last_activity_at: datetime = field(default_factory=utc_now)
    finalize_started: bool = False
    finalize_attempts: int = 0
    next_finalize_attempt_at: float = 0.0
    cart_ready_sent: bool = False

    def touch(self) -> None:
        self.last_activity_at = utc_now()

    def mark_finalize_started(self) -> None:
        self.finalize_started = True
        self.finalize_attempts += 1

    def schedule_finalize_retry(self, next_attempt_at: float) -> None:
        self.finalize_started = False
        self.next_finalize_attempt_at = next_attempt_at


@dataclass
class UartMessage:
    kind: str
    raw: str
    value: float | None = None
    text: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass
class WeightDetection:
    direction: str
    confidence: str
    delta_g: float
    matched_weight_g: float | None
    residual_g: float | None
    reason: str
    sku: str | None = None
    product_name: str | None = None
    product_id: str | None = None
    unit_price: int | None = None
    quantity: int = 0
    applied: bool = False

    @property
    def is_actionable(self) -> bool:
        return self.confidence != Confidence.UNCERTAIN and self.sku is not None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
