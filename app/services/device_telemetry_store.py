from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Lock
from uuid import UUID

from app.schemas.device_telemetry import (
    EstimatedWeightPriceResponse,
    HardwareStatusTelemetryRequest,
    LatestCabinetTelemetryResponse,
    WeightTelemetryRequest,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class DemoWeightCatalogItem:
    sku: str
    name: str
    unit_price: int
    unit_weight_grams: float
    tolerance_grams: float


@dataclass
class CabinetTelemetrySnapshot:
    cabinet_id: UUID
    session_id: UUID | None = None
    device_timestamp: datetime = field(default_factory=_utc_now)
    updated_at: datetime = field(default_factory=_utc_now)
    is_online: bool = False
    door_state: str | None = None
    lock_state: str | None = None
    relay_state: str | None = None
    current_weight_g: float | None = None
    stable_weight_g: float | None = None
    baseline_weight_g: float | None = None
    is_weight_stable: bool = False


class DeviceTelemetryStore:
    def __init__(self) -> None:
        self._lock = Lock()
        self._by_cabinet_id: dict[UUID, CabinetTelemetrySnapshot] = {}
        self._catalog = [
            DemoWeightCatalogItem(
                sku="OJ-330",
                name="Orange",
                unit_price=10000,
                unit_weight_grams=350.0,
                tolerance_grams=20.0,
            ),
            DemoWeightCatalogItem(
                sku="SW-200",
                name="Sandwich",
                unit_price=35000,
                unit_weight_grams=200.0,
                tolerance_grams=15.0,
            ),
            DemoWeightCatalogItem(
                sku="WB-500",
                name="Water Bottle 500ml",
                unit_price=10000,
                unit_weight_grams=520.0,
                tolerance_grams=25.0,
            ),
            DemoWeightCatalogItem(
                sku="YG-150",
                name="Yogurt 150g",
                unit_price=15000,
                unit_weight_grams=165.0,
                tolerance_grams=12.0,
            ),
            DemoWeightCatalogItem(
                sku="CB-50",
                name="Chocolate Bar 50g",
                unit_price=20000,
                unit_weight_grams=55.0,
                tolerance_grams=8.0,
            ),
        ]

    def upsert_hardware_status(
        self,
        *,
        cabinet_id: UUID,
        payload: HardwareStatusTelemetryRequest,
    ) -> LatestCabinetTelemetryResponse:
        with self._lock:
            snapshot = self._get_or_create_snapshot(cabinet_id)
            snapshot.session_id = payload.session_id
            snapshot.device_timestamp = payload.device_timestamp or _utc_now()
            snapshot.updated_at = _utc_now()
            snapshot.is_online = payload.is_online
            snapshot.door_state = payload.door_state
            snapshot.lock_state = payload.lock_state
            snapshot.relay_state = payload.relay_state
            snapshot.current_weight_g = payload.current_weight_g
            snapshot.stable_weight_g = payload.stable_weight_g
            snapshot.baseline_weight_g = payload.baseline_weight_g
            snapshot.is_weight_stable = payload.is_weight_stable
            return self._to_response(snapshot)

    def upsert_weight(
        self,
        *,
        cabinet_id: UUID,
        payload: WeightTelemetryRequest,
    ) -> LatestCabinetTelemetryResponse:
        with self._lock:
            snapshot = self._get_or_create_snapshot(cabinet_id)
            snapshot.session_id = payload.session_id
            snapshot.device_timestamp = payload.device_timestamp or _utc_now()
            snapshot.updated_at = _utc_now()
            snapshot.current_weight_g = payload.current_weight_g
            snapshot.stable_weight_g = payload.stable_weight_g
            snapshot.baseline_weight_g = payload.baseline_weight_g
            snapshot.is_weight_stable = payload.is_weight_stable
            return self._to_response(snapshot)

    def get_latest(self, cabinet_id: UUID) -> LatestCabinetTelemetryResponse | None:
        with self._lock:
            snapshot = self._by_cabinet_id.get(cabinet_id)
            if snapshot is None:
                return None
            return self._to_response(snapshot)

    def _get_or_create_snapshot(self, cabinet_id: UUID) -> CabinetTelemetrySnapshot:
        snapshot = self._by_cabinet_id.get(cabinet_id)
        if snapshot is None:
            snapshot = CabinetTelemetrySnapshot(cabinet_id=cabinet_id)
            self._by_cabinet_id[cabinet_id] = snapshot
        return snapshot

    def _to_response(self, snapshot: CabinetTelemetrySnapshot) -> LatestCabinetTelemetryResponse:
        return LatestCabinetTelemetryResponse(
            cabinet_id=snapshot.cabinet_id,
            session_id=snapshot.session_id,
            device_timestamp=snapshot.device_timestamp,
            updated_at=snapshot.updated_at,
            is_online=snapshot.is_online,
            door_state=snapshot.door_state,
            lock_state=snapshot.lock_state,
            relay_state=snapshot.relay_state,
            current_weight_g=snapshot.current_weight_g,
            stable_weight_g=snapshot.stable_weight_g,
            baseline_weight_g=snapshot.baseline_weight_g,
            is_weight_stable=snapshot.is_weight_stable,
            estimated_item=self._estimate_item(snapshot),
        )

    def _estimate_item(self, snapshot: CabinetTelemetrySnapshot) -> EstimatedWeightPriceResponse | None:
        weight_for_estimate = snapshot.stable_weight_g if snapshot.is_weight_stable else snapshot.current_weight_g
        if weight_for_estimate is None or weight_for_estimate <= 0:
            return None

        best_match: EstimatedWeightPriceResponse | None = None
        abs_weight = abs(weight_for_estimate)

        for item in self._catalog:
            for quantity in range(1, 4):
                matched_weight_g = round(item.unit_weight_grams * quantity, 2)
                residual_g = round(abs(abs_weight - matched_weight_g), 2)
                if residual_g > item.tolerance_grams:
                    continue

                candidate = EstimatedWeightPriceResponse(
                    sku=item.sku,
                    name=item.name,
                    unit_price=item.unit_price,
                    quantity=quantity,
                    matched_weight_g=matched_weight_g,
                    residual_g=residual_g,
                )
                if best_match is None or (candidate.residual_g, candidate.quantity) < (
                    best_match.residual_g,
                    best_match.quantity,
                ):
                    best_match = candidate

        return best_match


device_telemetry_store = DeviceTelemetryStore()
