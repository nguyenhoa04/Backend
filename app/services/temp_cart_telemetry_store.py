from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from threading import Lock
from uuid import UUID

from app.schemas.temp_cart_telemetry import (
    TempCartTelemetryItem,
    TempCartTelemetryRequest,
    TempCartTelemetryResponse,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class TempCartSnapshot:
    session_id: UUID
    snapshot_version: str
    total_quantity: int
    updated_at: datetime = field(default_factory=_utc_now)
    items: list[TempCartTelemetryItem] = field(default_factory=list)

    @property
    def subtotal(self) -> int:
        return sum(item.unit_price * item.quantity for item in self.items)


class TempCartTelemetryStore:
    def __init__(self) -> None:
        self._lock = Lock()
        self._by_session_id: dict[UUID, TempCartSnapshot] = {}

    def upsert(self, payload: TempCartTelemetryRequest) -> TempCartTelemetryResponse:
        with self._lock:
            snapshot = TempCartSnapshot(
                session_id=payload.session_id,
                snapshot_version=payload.snapshot_version,
                total_quantity=payload.total_quantity,
                updated_at=_utc_now(),
                items=[TempCartTelemetryItem.model_validate(item.model_dump()) for item in payload.items],
            )
            self._by_session_id[payload.session_id] = snapshot
            return self._to_response(snapshot)

    def get_latest(self, session_id: UUID) -> TempCartTelemetryResponse | None:
        with self._lock:
            snapshot = self._by_session_id.get(session_id)
            if snapshot is None:
                return None
            return self._to_response(snapshot)

    def clear_session(self, session_id: UUID) -> None:
        with self._lock:
            self._by_session_id.pop(session_id, None)

    @staticmethod
    def _to_response(snapshot: TempCartSnapshot) -> TempCartTelemetryResponse:
        return TempCartTelemetryResponse(
            session_id=snapshot.session_id,
            snapshot_version=snapshot.snapshot_version,
            total_quantity=snapshot.total_quantity,
            subtotal=snapshot.subtotal,
            updated_at=snapshot.updated_at,
            items=snapshot.items,
        )


temp_cart_telemetry_store = TempCartTelemetryStore()
