from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class ProductCatalogItem:
    sku: str
    name: str
    unit_price: int
    unit_weight_grams: float
    tolerance_grams: float
    ai_class: str | None = None
    product_id: str | None = None


@dataclass(frozen=True)
class AiObservation:
    label: str
    confidence: float
    observed_at_monotonic: float
    consecutive_frames: int
    bounding_box: dict[str, int] | None = None
    motion_direction: str | None = None
    motion_event_id: str | None = None
    track_id: int | None = None
    motion_confirmed: bool = True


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
        return {
            "product_id": self.product_id,
            "sku": self.sku,
            "name": self.name,
            "quantity": self.quantity,
            "unit_price": self.unit_price,
            "unit_weight_grams": self.unit_weight_grams,
        }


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

    def to_hardware_status_payload(self) -> dict[str, Any]:
        return {
            "session_id": self.active_session_id,
            "device_timestamp": self.last_seen_at.isoformat() if self.last_seen_at else utc_now().isoformat(),
            "is_online": self.is_online,
            "door_state": self.door_state,
            "lock_state": self.lock_state,
            "relay_state": self.relay_state,
            "current_weight_g": self.current_weight_g,
            "stable_weight_g": self.stable_weight_g,
            "baseline_weight_g": self.baseline_weight_g,
            "is_weight_stable": self.is_weight_stable,
            "sync_state": self.sync_state,
            "sync_message": self.sync_message,
        }

    def to_weight_payload(self) -> dict[str, Any]:
        return {
            "session_id": self.active_session_id,
            "device_timestamp": self.last_seen_at.isoformat() if self.last_seen_at else utc_now().isoformat(),
            "current_weight_g": self.current_weight_g,
            "stable_weight_g": self.stable_weight_g,
            "baseline_weight_g": self.baseline_weight_g,
            "is_weight_stable": self.is_weight_stable,
        }


@dataclass
class SessionContext:
    session_id: str
    session_code: str
    cabinet_id: str
    cabinet_code: str
    qr_token: str | None
    status: str
    started_at: datetime = field(default_factory=utc_now)
    door_opened_at: datetime | None = None
    door_closed_at: datetime | None = None
    last_activity_at: datetime = field(default_factory=utc_now)
    finalize_started: bool = False
    finalize_attempts: int = 0
    next_finalize_attempt_at: float = 0.0
    cart_ready_sent: bool = False

    @property
    def is_active(self) -> bool:
        return not self.finalize_started

    def touch(self) -> None:
        self.last_activity_at = utc_now()


@dataclass
class SyncStatus:
    state: str = "idle"
    message: str | None = None
    updated_at: datetime = field(default_factory=utc_now)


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

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
