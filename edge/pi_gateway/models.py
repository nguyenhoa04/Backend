from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
import time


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
    expected_shelf: str | None = None
    calibration_mean_g: float | None = None
    calibration_std_dev_g: float | None = None
    calibration_min_g: float | None = None
    calibration_max_g: float | None = None
    calibration_sample_count: int = 0


@dataclass(frozen=True)
class BoundingBox:
    x: int
    y: int
    width: int
    height: int

    @property
    def center(self) -> tuple[float, float]:
        return self.x + self.width / 2.0, self.y + self.height / 2.0

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass(frozen=True)
class Detection:
    label: str
    confidence: float
    bbox: BoundingBox
    frame_seq: int
    timestamp_monotonic: float


class EventAction(str, Enum):
    PICKUP = "PICKUP"
    RETURN = "RETURN"


class FusionStatus(str, Enum):
    CONFIRMED = "CONFIRMED"
    UNRESOLVED = "UNRESOLVED"
    # Local reconciliation audit only: never a product_interaction/cart mutation.
    NO_CHANGE = "NO_CHANGE"


class PlacementStatus(str, Enum):
    CORRECT = "CORRECT"
    WRONG_SHELF = "WRONG_SHELF"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class VisionCandidate:
    candidate_id: str
    action: EventAction
    track_id: int
    sku_id: str | None
    stable_label_confidence: float
    source_shelf: str | None
    destination_shelf: str | None
    trajectory: tuple[str, ...]
    timestamp_monotonic: float
    frame_seq: int
    label_scores: dict[str, float] = field(default_factory=dict)
    evidence: dict[str, Any] = field(default_factory=dict)
    onset_id: str | None = None


@dataclass(frozen=True)
class WeightReading:
    shelf_id: str
    weight_g: float
    timestamp_monotonic: float


@dataclass(frozen=True)
class WeightOnset:
    """A physical attempt, independent of SKU identification and cart mutation."""
    onset_id: str
    shelf_id: str
    direction: EventAction
    reference_weight_g: float
    observed_delta_g: float
    started_at_monotonic: float
    created_at_unix_ms: float = field(default_factory=lambda: time.time() * 1000)


@dataclass(frozen=True)
class WeightEvent:
    event_id: str
    shelf_id: str
    before_weight_g: float
    after_weight_g: float
    delta_weight_g: float
    timestamp_monotonic: float
    sample_count: int
    created_at_unix_ms: float = field(default_factory=lambda: time.time() * 1000)
    onset_id: str | None = None
    onset_started_at_monotonic: float | None = None
    onset_created_at_unix_ms: float | None = None

    @property
    def weight_event_id(self) -> str:
        return self.event_id

    @property
    def settled_at(self) -> float:
        return self.timestamp_monotonic

    @property
    def direction(self) -> EventAction:
        return EventAction.PICKUP if self.delta_weight_g < 0 else EventAction.RETURN


# Keep the existing public detector API while naming its settled evidence.
WeightSettled = WeightEvent


@dataclass(frozen=True)
class ShelfInventory:
    shelf_id: str
    counts: dict[str, int]
    confidences: dict[str, float]
    captured_at_monotonic: float
    frame_sequences: tuple[int, ...] = ()
    valid: bool = True
    invalid_reason: str | None = None
    frame_captured_at_monotonic: float | None = None
    # Frozen with the session baseline in the existing ledger JSON, not learned
    # from a shopping interaction. Older persisted sessions omit this field.
    weight_calibration: dict[str, dict[str, Any]] = field(default_factory=dict)
    onset_id: str | None = None
    latency_trace: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "ShelfInventory":
        return cls(
            shelf_id=str(payload["shelf_id"]),
            counts={str(key): int(value) for key, value in payload.get("counts", {}).items()},
            confidences={
                str(key): float(value)
                for key, value in payload.get("confidences", {}).items()
            },
            captured_at_monotonic=float(payload.get("captured_at_monotonic", 0.0)),
            frame_sequences=tuple(int(value) for value in payload.get("frame_sequences", ())),
            valid=bool(payload.get("valid", True)),
            invalid_reason=payload.get("invalid_reason"),
            frame_captured_at_monotonic=payload.get("frame_captured_at_monotonic"),
            weight_calibration=payload.get("weight_calibration", {}),
            onset_id=payload.get("onset_id"),
            latency_trace=payload.get("latency_trace", {}),
        )


@dataclass(frozen=True)
class FusionResult:
    event_id: str
    action: EventAction | None
    status: FusionStatus
    sku_id: str | None
    track_id: int | None
    source_shelf: str | None
    destination_shelf: str | None
    expected_shelf: str | None
    placement_status: PlacementStatus
    vision_confidence: float | None
    weight_delta_g: float | None
    expected_weight_g: float | None
    weight_match_score: float | None
    timestamp_monotonic: float
    evidence: dict[str, Any] = field(default_factory=dict)
    quantity: int = 1
    interaction_group_id: str | None = None
    onset_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["action"] = self.action.value if self.action else None
        payload["status"] = self.status.value
        payload["placement_status"] = self.placement_status.value
        return payload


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
            "sku": self.sku,
            "quantity": self.quantity,
        }

    def to_snapshot_item(self) -> dict[str, Any]:
        return {
            "sku": self.sku,
            "quantity": self.quantity,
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
